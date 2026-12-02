"""结束训练的共同事务边界；没有评分标准时完成并保留回放。"""

from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.datetime_utils import ensure_utc
from core.statuses import ScoringStatus, TrainingStatus
from models import Case, Message, TrainingRecord
from modules.training.clinical_reasoning.scoring import NO_CLINICAL_RUBRIC_MESSAGE, clinical_scoring_available
from modules.training.scoring.lifecycle import acquire_scoring

from .state import patch_runtime_state

NO_STUDENT_MESSAGES_REASON = "no_student_messages"
NO_STUDENT_MESSAGES_MESSAGE = "本次训练没有有效问诊内容，未生成评分"
PATIENT_WALKOUT_KEY = "patient_walkout"
TERMINAL_STATE_KEY = "terminal"
END_ORIGIN_USER = "user_end"
END_ORIGIN_TIMEOUT = "timeout"


def student_message_count(db: Session, record_id: int) -> int:
    return (
        db.query(func.count(Message.id))
        .filter(
            Message.record_id == record_id,
            Message.role == "student",
        )
        .scalar()
        or 0
    )


def set_overdue_if_needed(record: TrainingRecord, db: Session) -> None:
    """Mark assignment-linked records overdue when they end after the assignment deadline."""
    if not record.assignment_id or record.is_overdue:
        return
    from models import Assignment

    assignment = db.query(Assignment).filter(Assignment.id == record.assignment_id).first()
    if assignment and record.end_time and ensure_utc(record.end_time) > ensure_utc(assignment.end_time):
        record.is_overdue = True


def is_patient_walkout_ended(record: TrainingRecord) -> bool:
    """患者是否已中止访谈（不可再继续对话）。"""
    return PATIENT_WALKOUT_KEY in (record.runtime_state or {})


def terminal_reason(record: TrainingRecord) -> str | None:
    """本次训练的终端原因（``user_end`` / ``timeout`` / ``patient_walkout``），无则 None。"""
    info = (record.runtime_state or {}).get(TERMINAL_STATE_KEY)
    if isinstance(info, dict):
        reason = info.get("reason")
        return str(reason) if reason else None
    return None


def mark_discarded(db: Session, record: TrainingRecord, *, ended_at: datetime | None = None) -> None:
    record.status = TrainingStatus.DISCARDED
    record.end_time = ended_at or record.end_time or datetime.now(UTC)
    record.scoring_status = None
    record.scoring_error = NO_STUDENT_MESSAGES_REASON
    set_overdue_if_needed(record, db)


def mark_terminal_reason(db: Session, record: TrainingRecord, *, reason: str, at: datetime) -> None:
    patch_runtime_state(db, record.id, {TERMINAL_STATE_KEY: {"reason": reason, "at": at.isoformat()}})


def finalize_training(
    db: Session, record_id: int, *, ended_at: datetime | None = None, origin: str = END_ORIGIN_USER
) -> tuple[bool, str | None, dict | None]:
    """调用方提交事务；第三个返回值非 None 时才需要排队评分。"""
    record = db.query(TrainingRecord).filter(TrainingRecord.id == record_id).with_for_update().first()
    if not record or record.status != TrainingStatus.IN_PROGRESS:
        return False, None, None
    if record.scoring_status in (ScoringStatus.PENDING, ScoringStatus.PROCESSING):
        return False, None, None
    ended = ended_at or datetime.now(UTC)
    if record.workflow_id == "history_taking" and student_message_count(db, record_id) == 0:
        mark_discarded(db, record, ended_at=ended)
        mark_terminal_reason(db, record, reason=origin, at=ended)
        return True, TrainingStatus.DISCARDED, None

    case = db.query(Case).filter(Case.id == record.case_id).first()
    case_data = record.case_snapshot or (case.case_data if case else {})
    score_available = record.workflow_id != "clinical_reasoning" or clinical_scoring_available(record)
    if score_available:
        if not acquire_scoring(record_id, db):
            return False, None, None
        db.refresh(record)
    else:
        record.scoring_status = None
        record.scoring_error = NO_CLINICAL_RUBRIC_MESSAGE
    record.status = TrainingStatus.COMPLETED
    record.end_time = ended
    set_overdue_if_needed(record, db)
    mark_terminal_reason(db, record, reason=origin, at=ended)
    return True, TrainingStatus.COMPLETED, case_data if score_available else None
