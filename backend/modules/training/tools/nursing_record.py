"""历史护理记录的只读查询与评分字段；训练写入入口已退役。"""

from models import NursingRecord

FIELD_KEYS: tuple[str, ...] = ("subjective", "objective", "assessment", "plan", "evaluation")


def get_nursing_record(db, record_id: int) -> NursingRecord | None:
    """一条训练至多一份护理评估（``nursing_records.record_id`` 唯一）。"""
    return db.query(NursingRecord).filter(NursingRecord.record_id == record_id).first()
