"""历史四维情绪快照；不再更新或分类新患者的情绪。"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class EmotionVector:
    trust: float
    anxiety: float
    irritation: float
    cooperation: float

    @classmethod
    def from_dict(cls, data: dict) -> "EmotionVector":
        return cls(
            trust=float(data.get("trust", 0.5)),
            anxiety=float(data.get("anxiety", 0.5)),
            irritation=float(data.get("irritation", 0.5)),
            cooperation=float(data.get("cooperation", 0.5)),
        )


@dataclass(frozen=True, slots=True)
class EmotionState:
    vector: EmotionVector
    version: int
    last_turn_id: str | None = None
    updated_at: datetime | None = None
