"""历史情绪快照的只读接口。"""

from .models import EmotionState, EmotionVector
from .renderer import resolve_dominant_state, serialize_emotion_vector
from .repository import EmotionRepository

__all__ = ["EmotionRepository", "EmotionState", "EmotionVector", "resolve_dominant_state", "serialize_emotion_vector"]
