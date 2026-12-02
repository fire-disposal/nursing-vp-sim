"""Training schemas — re-exported from sub-modules for backward compatibility."""

from schemas.training.notification import TrainingNotificationItem
from schemas.training.records import (
    MessageItem,
    PatientPublicInfo,
    ScoreItem,
    ScoreReviewItem,
    TrainingRecordBrief,
    TrainingRecordDetail,
    TrainingRecordSummary,
)
from schemas.training.scoring import ScoringStatusResponse, ScoringTriggerResponse
from schemas.training.session import (
    ChatMessageRequest,
    ChatMessageResponse,
    StartPracticeRequest,
    TrainingStartRequest,
    TrainingStartResponse,
)

__all__ = [
    "ChatMessageRequest",
    "ChatMessageResponse",
    "MessageItem",
    "PatientPublicInfo",
    "ScoreItem",
    "ScoreReviewItem",
    "ScoringStatusResponse",
    "ScoringTriggerResponse",
    "StartPracticeRequest",
    "TrainingNotificationItem",
    "TrainingRecordBrief",
    "TrainingRecordDetail",
    "TrainingRecordSummary",
    "TrainingStartRequest",
    "TrainingStartResponse",
]
