"""Activity 协约 —— 服务端唯一的 Activity 登记表。

取代「数据即能力」：能力不再由病例字段的存在反推（``case_data.tools.*`` → 布尔表），
病例改为显式声明 ``activities.<id>.config``，可用性由服务端解析
（Workflow 白名单 ∩ 病例声明 ∩ 作业覆盖 ∩ 会话状态），
HTTP 工具面 / 会话 manifest / 病例能力投影全部消费同一份解析结果。

禁止：Activity 不声明状态迁移、完成判定、总评分、组织权限；
不自建前端能力开关（可用性一律来自服务端 manifest）；不直接拼 system prompt。
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from modules.training.clinical_reasoning.tools import ClinicalJudgmentHandler
from modules.training.tools.base import ToolHandler
from modules.training.tools.physical_exam import PhysicalExamHandler

# ── 病例声明命名空间 ──────────────────────────────────────────────────────
#: 病例里的声明容器：``{"activities": {"<activity_id>": {"config": <配置>}}}``
CASE_ACTIVITIES_FIELD = "activities"
#: 声明信封里的配置键（每个 activity 自带形状，由 Handler / 规则模块消费）
ACTIVITY_CONFIG_KEY = "config"

# ── availability 取值 ─────────────────────────────────────────────────────

STATE_AVAILABLE = "available"
STATE_UNAVAILABLE = "unavailable"

REASON_NOT_CONFIGURED = "case_not_configured"
REASON_DISABLED = "disabled_by_override"
REASON_WORKFLOW_DENIED = "workflow_not_allowed"
REASON_SESSION_ENDED = "session_not_active"


# ── 请求 / 结果 schema（强类型；形状由 ACTIVITY_BINDINGS 声明）──────────────


class _ActivityModel(BaseModel):
    """Activity 请求/结果模型的共同配置：未知键原样透传。

    Activity 的 params/result 是协议载荷，校验只负责结构，不负责裁剪。
    """

    model_config = ConfigDict(extra="allow")


class PhysicalExamInput(_ActivityModel):
    """床旁检查命令入参（command=measure）。"""

    op_type: str = ""


class PhysicalExamOutput(_ActivityModel):
    op_type: str
    result: dict[str, Any] = {}
    all_results: list[dict[str, Any]] = []


class ClinicalJudgmentInput(_ActivityModel):
    """临床判断命令入参（load / observe / act）。"""

    finding_id: str = ""
    objective_id: str = ""


class ClinicalJudgmentOutput(_ActivityModel):
    state: dict[str, Any] = {}


# ── 契约 ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Availability:
    """可用性规则 —— 声明式，由 :func:`activity_availability` 统一求值。

    ``requires_case_config`` 是当前唯一的病例侧开关（病例声明即可用）；
    会话状态与作业覆盖由解析器统一叠加。
    """

    #: 病例必须声明 ``activities.<id>.config``（唯一开关来源）
    requires_case_config: bool = True


@dataclass(frozen=True)
class ActivityDefinition:
    """一个受控可执行能力。"""

    id: str
    label: str
    inputs_schema: type[BaseModel]
    outputs_schema: type[BaseModel]
    availability: Availability
    handler: ToolHandler
    evidence_kind: str | None = None
    description: str = ""
    ui_placement: str = "side_panel"
    ui_order: int = 0

    @property
    def commands(self) -> frozenset[str]:
        """命令白名单 —— 与 handler 的 actions 同一份声明，不另立第二个列表。"""
        return frozenset(self.handler.actions)


# ── 唯一登记表 ────────────────────────────────────────────────────────────
#: 允许存在的 Activity id（新增能力 = 先在这里登记，再谈病例配置）
ACTIVITY_IDS: tuple[str, ...] = ("clinical_judgment", "physical_exam")

ACTIVITY_BINDINGS: dict[str, ActivityDefinition] = {
    binding.id: binding
    for binding in (
        ActivityDefinition(
            id="clinical_judgment",
            label="证据与判断",
            description="证据获取与行动记录",
            inputs_schema=ClinicalJudgmentInput,
            outputs_schema=ClinicalJudgmentOutput,
            availability=Availability(requires_case_config=False),
            handler=ClinicalJudgmentHandler(),
            evidence_kind="clinical_evidence",
            ui_order=10,
        ),
        ActivityDefinition(
            id="physical_exam",
            label="床旁检查",
            description="生命体征测量与视触叩听，配置来自病例声明",
            inputs_schema=PhysicalExamInput,
            outputs_schema=PhysicalExamOutput,
            availability=Availability(),
            handler=PhysicalExamHandler(),
            evidence_kind="exam_results",
            ui_order=20,
        ),
    )
}


# ── 病例声明解析 ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ActivityAvailability:
    state: str
    reason_code: str | None = None

    @property
    def available(self) -> bool:
        return self.state == STATE_AVAILABLE


def _declarations(case_data: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if not isinstance(case_data, Mapping):
        return {}
    raw = case_data.get(CASE_ACTIVITIES_FIELD)
    return raw if isinstance(raw, Mapping) else {}


def declared_activity_ids(case_data: Mapping[str, Any] | None) -> tuple[str, ...]:
    """病例声明的 Activity id（按病例文件里的顺序）。"""
    return tuple(str(k) for k in _declarations(case_data))


def activity_config(case_data: Mapping[str, Any] | None, activity_id: str) -> Any:
    """``activities.<id>.config`` 的原始配置值；未声明返回 ``None``。

    配置形状由各 Activity 自己定义（physical_exam = 查体锚点），
    这里只做「声明 → 配置」的定位，不做业务解释。
    """
    declaration = _declarations(case_data).get(activity_id)
    if not isinstance(declaration, Mapping):
        return None
    return declaration.get(ACTIVITY_CONFIG_KEY)


def _overrides(overrides: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return overrides if isinstance(overrides, Mapping) else {}


def is_activity_enabled(
    case_data: Mapping[str, Any] | None,
    activity_id: str,
    *,
    allowed: Collection[str] | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> bool:
    """病例是否为该 Activity 提供了可用配置（作业覆盖只能关、不能凭空开）。"""
    return activity_availability(case_data, activity_id, allowed=allowed, overrides=overrides).available


def activity_availability(
    case_data: Mapping[str, Any] | None,
    activity_id: str,
    *,
    allowed: Collection[str] | None = None,
    overrides: Mapping[str, Any] | None = None,
    session_active: bool = True,
) -> ActivityAvailability:
    """解析单个 Activity 的可用性（服务端唯一判定入口）。"""
    if activity_id not in ACTIVITY_BINDINGS:
        return ActivityAvailability(STATE_UNAVAILABLE, REASON_NOT_CONFIGURED)
    if allowed is not None and activity_id not in allowed:
        return ActivityAvailability(STATE_UNAVAILABLE, REASON_WORKFLOW_DENIED)
    if _overrides(overrides).get(activity_id) is False:
        return ActivityAvailability(STATE_UNAVAILABLE, REASON_DISABLED)
    definition = ACTIVITY_BINDINGS[activity_id]
    if definition.availability.requires_case_config and activity_config(case_data, activity_id) is None:
        return ActivityAvailability(STATE_UNAVAILABLE, REASON_NOT_CONFIGURED)
    if not session_active:
        return ActivityAvailability(STATE_UNAVAILABLE, REASON_SESSION_ENDED)
    return ActivityAvailability(STATE_AVAILABLE, None)


def resolve_activity_flags(
    case_data: Mapping[str, Any] | None,
    *,
    allowed: Collection[str] | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> dict[str, bool]:
    """全部已登记 Activity 的开关投影（病例能力表 / rubric 维度开关共用）。

    键集合恒等于 :data:`ACTIVITY_IDS` —— 前端与评分都能拿到稳定的完整集合，
    不会因为病例少声明一个 activity 就出现「键不存在」的二值语义漂移。
    """
    return {
        activity_id: is_activity_enabled(case_data, activity_id, allowed=allowed, overrides=overrides)
        for activity_id in ACTIVITY_IDS
    }


@dataclass(frozen=True)
class ResolvedActivity:
    """manifest 投影用的 Activity 解析结果。"""

    definition: ActivityDefinition
    availability: ActivityAvailability
    config: Any = field(default=None)


def resolve_activities(
    case_data: Mapping[str, Any] | None,
    *,
    allowed: Collection[str] | None = None,
    overrides: Mapping[str, Any] | None = None,
    session_active: bool = True,
) -> tuple[ResolvedActivity, ...]:
    """按 Workflow 白名单解析病例的 Activity 集合（顺序 = 面板顺序）。"""
    ids = ACTIVITY_IDS if allowed is None else [i for i in ACTIVITY_IDS if i in set(allowed)]
    return tuple(
        ResolvedActivity(
            definition=ACTIVITY_BINDINGS[activity_id],
            availability=activity_availability(
                case_data,
                activity_id,
                allowed=allowed,
                overrides=overrides,
                session_active=session_active,
            ),
            config=activity_config(case_data, activity_id),
        )
        for activity_id in ids
    )
