"""会话流只回放已经完成的动作与已公开的观察结果。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from core.database import get_db
from core.security import get_current_user
from main import app
from models import Case, TrainingAction, TrainingRecord
from tests.conftest import ensure_school, make_user


@pytest.fixture
def training(pg_session):
    school = ensure_school(pg_session)
    user = make_user(pg_session, school=school)
    snapshot = {
        "workflow": "clinical_reasoning",
        "patient_info": {"name": "测试患者", "age": 30, "gender": "男"},
        "findings": [{"id": "hidden", "label": "尚未发现的病例答案"}],
        "objectives": {
            "must_act": [{"id": "handover", "label": "完成交接"}],
            "must_communicate": [{"id": "private-cue", "label": "未完成的沟通目标"}],
        },
    }
    case = Case(name="会话回放", case_data=snapshot, difficulty=2)
    pg_session.add(case)
    pg_session.flush()
    record = TrainingRecord(
        user_id=user.id,
        case_id=case.id,
        workflow_id="clinical_reasoning",
        case_snapshot=snapshot,
        runtime_state={},
        status="in_progress",
    )
    pg_session.add(record)
    pg_session.flush()
    return record, user


@pytest.fixture
def client(pg_session, training):
    _, user = training
    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = lambda: pg_session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides = before


def _action(db, record, *, params, result=None, kind="clinical_judgment", at=0):
    row = TrainingAction(
        record_id=record.id,
        request_id=uuid4().hex,
        kind=kind,
        input=params,
        result=result or {},
        created_at=datetime(2026, 12, 2, tzinfo=UTC) + timedelta(seconds=at),
    )
    db.add(row)
    db.flush()
    return row


def test_detail_replays_only_public_successful_actions_in_time_order(pg_session, training, client):
    record, _ = training
    action = _action(pg_session, record, params={"objective_id": "handover"}, at=20)
    observation = _action(
        pg_session,
        record,
        params={"finding_id": "pulse"},
        result={
            "data": {
                "state": {"evidence": [{"finding_id": "pulse", "label": "已测得的脉搏"}]},
                "private": "不应透传的内部结果",
            },
        },
        at=10,
    )
    tied = _action(pg_session, record, params={"objective_id": "handover"}, at=10)
    _action(pg_session, record, params={"finding_id": "pulse"}, kind="clinical_judgment_pending", at=11)
    _action(pg_session, record, params={"finding_id": "pulse"}, kind="clinical_judgment:error", at=12)
    _action(pg_session, record, params={}, at=13)  # 旧 load 行没有目标。
    _action(pg_session, record, params={"finding_id": "hidden"}, at=14)
    _action(pg_session, record, params={"objective_id": "private-cue"}, at=15)
    _action(pg_session, record, params={"finding_id": "pulse", "objective_id": "handover"}, at=16)

    response = client.get(f"/api/training/records/{record.id}")

    assert response.status_code == 200, response.text
    events = response.json()["conversation_events"]
    assert [event["id"] for event in events] == [observation.id, tied.id, action.id]
    assert [event["kind"] for event in events] == ["observe", "act", "act"]
    assert [event["label"] for event in events] == ["已测得的脉搏", "完成交接", "完成交接"]
    assert events[0]["target_id"] == "pulse"
    assert datetime.fromisoformat(events[0]["created_at"]) == observation.created_at
    assert all(set(event) == {"id", "kind", "target_id", "label", "created_at"} for event in events)


def test_observation_prefers_saved_result_then_current_observed_evidence(pg_session, training, client):
    record, _ = training
    record.runtime_state = {
        "clinical_reasoning": {"evidence": [{"finding_id": "pulse", "label": "当前已观察结果"}]},
    }
    _action(
        pg_session,
        record,
        params={"finding_id": "pulse"},
        result={"data": {"state": {"evidence": [{"finding_id": "pulse", "label": "当次已保存结果"}]}}},
        at=1,
    )
    _action(pg_session, record, params={"finding_id": "pulse"}, at=2)

    response = client.get(f"/api/training/records/{record.id}")

    assert response.status_code == 200, response.text
    assert [event["label"] for event in response.json()["conversation_events"]] == ["当次已保存结果", "当前已观察结果"]


def test_history_taking_does_not_gain_conversation_events(pg_session, training, client):
    record, _ = training
    record.workflow_id = "history_taking"
    _action(pg_session, record, params={"objective_id": "handover"})

    response = client.get(f"/api/training/records/{record.id}")

    assert response.status_code == 200, response.text
    assert response.json()["conversation_events"] == []


def test_other_student_cannot_read_event_history(pg_session, training, client):
    record, user = training
    _action(pg_session, record, params={"objective_id": "handover"})
    outsider = make_user(pg_session, school_id=user.school_id)
    app.dependency_overrides[get_current_user] = lambda: outsider

    response = client.get(f"/api/training/records/{record.id}")

    assert response.status_code == 403
    assert "conversation_events" not in response.json()


def test_history_actions_and_replay_share_declared_exam_results(pg_session, training, client):
    record, _ = training
    record.workflow_id = "history_taking"
    record.case_snapshot = {
        "patient_info": {"name": "患者", "age": 20, "gender": "女"},
        "chief_complaint": "咳嗽",
        "activities": {"physical_exam": {"enabled": True, "config": {"vital_signs": {"temperature": "38.4"}}}},
    }
    _action(
        pg_session,
        record,
        kind="physical_exam",
        params={"op_type": "temp"},
        result={
            "data": {"result": {"type": "temp", "label": "体温", "value": "38.4", "unit": "°C"}},
        },
    )
    response = client.get(f"/api/training/records/{record.id}")
    assert response.status_code == 200, response.text
    detail = response.json()
    assert [item["label"] for item in detail["conversation_events"]] == ["体温：38.4°C"]
    assert detail["conversation"]["actions"] == [
        {
            "id": "exam:temp",
            "label": "体温",
            "kind": "observe",
            "command": "physical_exam.measure",
            "params": {"op_type": "temp"},
        },
    ]
    assert "38.4" not in str(detail["conversation"]["actions"])
