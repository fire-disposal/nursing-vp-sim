"""事务 B 的实际 PostgreSQL 状态/所有权边界，无模型请求。"""

from copy import copy
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from core.exceptions import ValidationError
from models import Case, Message, TrainingAction, TrainingRecord
from modules.training.turns import TurnCommitConflict, begin_turn, complete_turn, fail_turn
from tests.conftest import ensure_school, make_user


@pytest.fixture
def record(pg_session):
    user = make_user(pg_session, school=ensure_school(pg_session))
    case = Case(name="回合提交", case_data={})
    pg_session.add(case)
    pg_session.flush()
    record = TrainingRecord(user_id=user.id, case_id=case.id, workflow_id="clinical_reasoning", status="in_progress")
    pg_session.add(record)
    pg_session.commit()
    return record


def test_ended_session_rejects_late_reply_and_new_student_message(pg_session, record):
    claim = begin_turn(pg_session, record=record, request_id="ended", content="你好")
    record.status = "completed"
    pg_session.commit()
    attach_evidence = Mock()
    with pytest.raises(TurnCommitConflict) as error:
        complete_turn(pg_session, claim=claim, patient_content="迟到的回复", before_commit=attach_evidence)
    assert error.value.code == "chat.session_ended"
    pg_session.rollback()
    assert fail_turn(pg_session, claim=claim, error_code=error.value.code, error_message=error.value.message)
    attach_evidence.assert_not_called()
    with pytest.raises(ValidationError):
        begin_turn(pg_session, record=record, request_id="after-end", content="新的学生发言")
    pg_session.rollback()
    assert pg_session.query(Message).filter_by(record_id=record.id).count() == 1
    assert pg_session.get(TrainingAction, claim.turn_id).result["status"] == "failed"


def test_completed_turn_cannot_be_overwritten_by_late_worker(pg_session, record):
    claim = begin_turn(pg_session, record=record, request_id="completed", content="你好")
    late_claim = copy(claim)
    patient = complete_turn(pg_session, claim=claim, patient_content="已提交的回复")
    patient_id = patient.id
    with pytest.raises(TurnCommitConflict) as error:
        complete_turn(pg_session, claim=late_claim, patient_content="重复回复")
    assert error.value.code == "chat.turn_superseded"
    pg_session.rollback()
    assert not fail_turn(pg_session, claim=late_claim, error_code="cancelled", error_message="迟到取消")
    stored = pg_session.get(TrainingAction, claim.turn_id).result
    assert stored["status"] == "completed"
    assert stored["patient_message_id"] == patient_id
    assert pg_session.query(Message).filter_by(record_id=record.id, role="patient").count() == 1


def test_reclaimed_pending_turn_revokes_previous_generation(pg_session, record):
    old_claim = begin_turn(pg_session, record=record, request_id="resume", content="你好")
    action = pg_session.get(TrainingAction, old_claim.turn_id)
    old_claim.started_at = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    action.result = {**action.result, "started_at": old_claim.started_at}
    pg_session.commit()
    current = begin_turn(pg_session, record=record, request_id="resume", content="你好")
    assert current.resumed
    assert current.started_at != old_claim.started_at
    assert current.student_message_id == old_claim.student_message_id
    with pytest.raises(TurnCommitConflict):
        complete_turn(pg_session, claim=old_claim, patient_content="旧进程回复")
    pg_session.rollback()
    assert not fail_turn(pg_session, claim=old_claim, error_code="cancelled", error_message="旧进程取消")
    complete_turn(pg_session, claim=current, patient_content="新进程回复")
    assert [
        message.content for message in pg_session.query(Message).filter_by(record_id=record.id).order_by(Message.id)
    ] == [
        "你好",
        "新进程回复",
    ]
