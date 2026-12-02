"""只读访问已有情绪数据，供历史回放与 TTS 使用。"""

from sqlalchemy.orm import Session

from models import TrainingSessionEmotionState

from .models import EmotionState, EmotionVector


class EmotionRepository:
    def get(self, record_id: int, db: Session) -> EmotionState | None:
        """读取当前 4D 状态。不存在返回 None。"""
        row = db.query(TrainingSessionEmotionState).filter(TrainingSessionEmotionState.record_id == record_id).first()
        if row is None:
            return None
        return EmotionState(
            vector=EmotionVector(
                trust=float(row.trust),
                anxiety=float(row.anxiety),
                irritation=float(row.irritation),
                cooperation=float(row.cooperation),
            ),
            version=row.version,
            last_turn_id=row.last_turn_id,
            updated_at=row.updated_at,
        )
