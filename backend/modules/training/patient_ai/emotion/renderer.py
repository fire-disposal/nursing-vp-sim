"""历史情绪状态的只读展示与 TTS 标签。"""

from .models import EmotionVector


def resolve_dominant_state(vector: EmotionVector) -> str:
    """根据四维状态解析主导情绪标签。

    用于前端展示和 SSE 事件。
    """
    t, a, i, c = vector.trust, vector.anxiety, vector.irritation, vector.cooperation

    if t >= 0.7 and i <= 0.25 and a <= 0.4:
        return "open_trusting"
    if t >= 0.7 and a >= 0.6:
        return "trusting_anxious"
    if i >= 0.7:
        return "irritated"
    if a >= 0.7 and t >= 0.5:
        return "anxious_cooperative"
    if a >= 0.7:
        return "anxious_guarded"
    if t <= 0.3 and c <= 0.3:
        return "withdrawn"
    if t <= 0.3:
        return "defensive"
    if i <= 0.2 and a <= 0.3 and t >= 0.5:
        return "relaxed"

    return "neutral"


def serialize_emotion_vector(vector) -> dict:
    """情绪向量统一序列化（前端契约）：0-100 四维 + dominant_state 标签。

    会话 init / 主动追问惩罚 / SSE emotion_change 三处共用，消除
    0-1 与 0-100 混用导致的"指示条无变动"类刻度错位。
    """
    return {
        "trust": round(vector.trust * 100),
        "anxiety": round(vector.anxiety * 100),
        "irritation": round(vector.irritation * 100),
        "cooperation": round(vector.cooperation * 100),
        "dominant_state": resolve_dominant_state(vector),
    }
