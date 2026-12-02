"""会话期间的病例身份隐藏；结束后允许复盘揭示。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.statuses import TrainingMode, TrainingStatus, normalize_training_mode

if TYPE_CHECKING:
    from models import TrainingRecord


#: 训练中隐藏病例身份时对外的占位文案；搜索框按同一套文案匹配（见下方 search 过滤）
BLIND_BOX_PLACEHOLDER = "盲盒训练"
HIDDEN_CASE_PLACEHOLDER = "隐藏病例练习"


def hidden_case_placeholder(record: TrainingRecord) -> str | None:
    """训练期间隐藏病例身份的占位文案；未隐藏或已结束返回 None。

    触发源二选一：自主盲盒（mode=blind_box，随机病例）或作业隐藏开关
    （behavior.hide_case_info，教师指定病例）。结束后揭示以便复盘。
    """
    behavior = (record.practice_snapshot or {}).get("behavior", {}) or {}
    mode = normalize_training_mode(behavior.get("mode"))
    if mode == TrainingMode.BLIND_BOX.value:
        placeholder = BLIND_BOX_PLACEHOLDER
    elif bool(behavior.get("hide_case_info")):
        placeholder = HIDDEN_CASE_PLACEHOLDER
    else:
        return None
    return placeholder if record.status == TrainingStatus.IN_PROGRESS else None
