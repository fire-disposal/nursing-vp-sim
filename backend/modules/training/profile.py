"""病例训练场景声明；患者执行统一由 Pi 完成。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from modules.training.activities import (
    ActivityAvailability,
    activity_availability,
    is_activity_enabled,
    resolve_activity_flags,
)
from modules.training.features import resolve_builtin_features
from modules.training.scoring.rubric_loader import get_base_rubric


@dataclass(frozen=True)
class WorkflowDefinition:
    id: str
    label: str
    description: str
    activities: tuple[str, ...]
    entry_modes: tuple[str, ...]
    scoring_profile: str
    ui: dict[str, str]
    rubric: dict
    builtin_features: tuple[str, ...] = ("inquiry_progress",)
    runtime_ready: bool = True

    def is_enabled(
        self, case_data: Mapping[str, Any] | None, activity_id: str, *, overrides: Mapping[str, Any] | None = None
    ) -> bool:
        return is_activity_enabled(case_data, activity_id, allowed=self.activities, overrides=overrides)

    def availability(
        self,
        case_data: Mapping[str, Any] | None,
        activity_id: str,
        *,
        overrides: Mapping[str, Any] | None = None,
        session_active: bool = True,
    ) -> ActivityAvailability:
        return activity_availability(
            case_data, activity_id, allowed=self.activities, overrides=overrides, session_active=session_active
        )

    def resolve_features(
        self, case_data: Mapping[str, Any] | None, *, overrides: Mapping[str, Any] | None = None
    ) -> dict[str, bool]:
        if not self.runtime_ready:
            return {}
        builtins = resolve_builtin_features(overrides)
        return {
            **{key: builtins[key] for key in self.builtin_features},
            **resolve_activity_flags(case_data, allowed=self.activities, overrides=overrides),
        }

    def build_prompt_snapshot(self, case_data: Mapping[str, Any] | None = None) -> dict:
        from modules.training.patient_context import build_patient_context

        context = build_patient_context(
            case_snapshot=dict(case_data or {}), runtime_state={}, history=[], student_input=""
        )
        return {
            "schema_version": 2,
            "segments": {"system": context.system_prompt, "dynamic": ""},
            "thinking_level": context.thinking_level,
        }

    def build_rubric_snapshot(
        self, case_data: Mapping[str, Any] | None, *, overrides: Mapping[str, Any] | None = None
    ) -> dict:
        if self.scoring_profile == "clinical_reasoning.base":
            from modules.training.clinical_reasoning.rubric import build_clinical_rubric

            return build_clinical_rubric(case_data or {})
        from modules.training.scoring.rubric import build_final_rubric

        return build_final_rubric(self.rubric, self.resolve_features(case_data, overrides=overrides))


HISTORY_TAKING = WorkflowDefinition(
    id="history_taking",
    label="病史采集",
    description="护患对话与床旁检查",
    activities=("physical_exam",),
    entry_modes=("自由练习", "作业", "考核"),
    scoring_profile="history_taking.base",
    ui={"workspace": "patient_interaction", "primary_surface": "conversation"},
    rubric=get_base_rubric(),
)

CLINICAL_REASONING = WorkflowDefinition(
    id="clinical_reasoning",
    label="证据驱动训练",
    description="在对话中发现线索、获取证据和执行行动",
    activities=("clinical_judgment",),
    entry_modes=("自由练习", "作业", "考核"),
    scoring_profile="clinical_reasoning.base",
    ui={"workspace": "clinical_reasoning", "primary_surface": "conversation"},
    rubric={},
    builtin_features=(),
)
