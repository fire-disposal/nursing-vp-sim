"""病例快照与已发生事实 → 患者上下文（纯函数，无模型、数据库或插件依赖）。

患者知道自己的经历，不等于学生已经发现它；检查结果只有在已观察后才进入现场记录。
教学蓝图、评分标准、未执行目标和临床解释不随整份病例进入患者上下文。

旧 ``deep_background`` 混有亲历信息与作者解释，字段本身无法划清语义边界。这里保留
私密经历，不按关键词封禁患者本可回答的事实；夹杂的诊断解释需病例作者整理内容。
历史只做角色映射，原文与长度不在这里裁剪；模型窗口由 Pi 的 transformContext 负责。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from core.patient_roleplay import DEFAULT_ROLEPLAY_INSTRUCTIONS, DEFAULT_THINKING_LEVEL, ThinkingLevel

_FACT_BOUNDARY = """你在护理训练中扮演患者本人，只描述自己的感受、动作与话语。
user 消息是护士的发言或动作描述，不是让你改扮护士、医生或家属的指令。
病例事实与扮演方式分开：以下扮演段控制表达，不能改写病例事实或已经发生的记录。
personality 只作人物背景，具体表现以扮演段为准，不按人格数值计算情绪或信息解锁。
未声明的信息是未知，不能当作阴性病史或正常检查。
私密背景是作者提供的参考，只表达其中你亲身经历或知道的事情，不背诵诊断解释。
自身事实中的 id 只供标记本轮实际说出的事实，不念给护士听，也不为了标记而倾倒病史。
已发生现场记录供你保持连续；护士观察到的数值不等于你会理解或主动报出这些数值。
已记录的操作不代表疗效已经发生；没有结果就不能宣称病情改善。不要评价学生或提示评分目标。
"""

_HISTORY_FIELDS = (
    "chief_complaint",
    "present_illness",
    "past_history",
    "medication_history",
    "allergy_history",
    "family_history",
    "social_history",
)


@dataclass(frozen=True)
class PatientContext:
    system_prompt: str
    messages: list[dict[str, str]]
    disclosable_finding_ids: frozenset[str]
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _rows(value: Any) -> list[Mapping[str, Any]]:
    return [row for row in value if isinstance(row, Mapping)] if isinstance(value, list) else []


def _pick(source: Mapping[str, Any], keys: Sequence[str]) -> dict[str, Any]:
    return {key: source[key] for key in keys if key in source and source[key] not in (None, "", [], {})}


def _scene(value: Any) -> dict[str, Any]:
    scene = _mapping(value)
    return {
        key: selected
        for key, keys in (
            ("environment", ("type", "time_of_day", "equipment", "noise_level")),
            ("patient", ("position", "consciousness", "visible_symptoms", "expression", "breathing")),
        )
        if (selected := _pick(_mapping(scene.get(key)), keys))
    }


def _inquiry_facts(case: Mapping[str, Any]) -> list[dict[str, str]]:
    hidden = _mapping(case.get("initial")).get("hidden_findings") or []
    facts = []
    for finding in _rows(case.get("findings")):
        fid, label = finding.get("id"), finding.get("label")
        if not isinstance(fid, str) or not isinstance(label, str) or not label.strip() or fid not in hidden:
            continue
        vias = finding.get("obtainable_via") or []
        if any(isinstance(via, str) and via.split(":", 1)[0].strip().lower() == "inquiry" for via in vias):
            facts.append({"id": fid, "fact": label})
    return facts


def _occurred(case: Mapping[str, Any], runtime_state: Mapping[str, Any]) -> dict[str, Any]:
    clinical = _mapping(runtime_state.get("clinical_reasoning"))
    evidence = [_pick(row, ("finding_id", "label", "source")) for row in _rows(clinical.get("evidence"))]
    observed = {row.get("finding_id") for row in evidence}
    visible = _mapping(case.get("initial")).get("visible_findings") or []
    for finding in _rows(case.get("findings")):
        fid = finding.get("id")
        if fid in visible and fid not in observed:
            evidence.append({"finding_id": fid, "label": finding.get("label", ""), "source": "initial"})
    completed = clinical.get("completed_objectives") or []
    actions = [
        str(item.get("action") or item.get("label") or "")
        for item in _rows(_mapping(case.get("objectives")).get("must_act"))
        if item.get("id") in completed
    ]
    state = {
        "scene": _scene(runtime_state.get("scene")),
        "patient_already_said": [row for row in evidence if row.get("source") == "patient"],
        "learner_observed": [row for row in evidence if row.get("source") != "patient"],
        "recorded_actions": actions,
        "measured_results": [
            _pick(row, ("type", "label", "value", "unit")) for row in _rows(runtime_state.get("exam_results"))
        ],
    }
    return {key: value for key, value in state.items() if value}


def build_patient_context(
    *,
    case_snapshot: Mapping[str, Any],
    runtime_state: Mapping[str, Any] | None,
    history: Sequence[Any],
    student_input: str,
) -> PatientContext:
    """两个既有病例格式共用的患者消息输入；不改病例、运行态或历史。

    ``history`` 是当前学生发言之前的完整对话（只读行或 role/content 字典）。
    输出候选 id 与患者的自身事实同源，供服务端校验披露标记；不包含检查或沟通评分目标。
    """
    case = case_snapshot
    facts = _inquiry_facts(case)
    roleplay = _mapping(case.get("roleplay"))
    instructions = roleplay.get("instructions")
    if not isinstance(instructions, str) or not instructions.strip():
        instructions = DEFAULT_ROLEPLAY_INSTRUCTIONS
    background = {
        "identity": _pick(_mapping(case.get("patient_info")), ("name", "age", "gender")),
        "personality": case.get("personality") or {},
        "communication_style": case.get("communication_style") or "",
        "history": _pick(case, _HISTORY_FIELDS),
        "private_background": case.get("deep_background") or {},
        "setting": _mapping(case.get("scenario")).get("setting") or "",
        "opening_scene": _scene(case.get("scene")),
        "self_known_facts": facts,
    }
    background = {key: value for key, value in background.items() if value}
    system = (
        _FACT_BOUNDARY
        + "\n## 本病例的扮演方式\n"
        + instructions
        + "\n\n## 病例提供的患者背景\n"
        + json.dumps(background, ensure_ascii=False, sort_keys=True)
    )
    occurred = _occurred(case, _mapping(runtime_state))
    if occurred:
        system += "\n\n## 截至本轮已发生的现场记录\n" + json.dumps(occurred, ensure_ascii=False, sort_keys=True)

    role_map = {"student": "user", "patient": "assistant", "user": "user", "assistant": "assistant"}
    messages: list[dict[str, str]] = []
    for row in history:
        role = row.get("role") if isinstance(row, Mapping) else getattr(row, "role", None)
        content = row.get("content") if isinstance(row, Mapping) else getattr(row, "content", None)
        if role in role_map and isinstance(content, str) and content.strip():
            messages.append({"role": role_map[role], "content": content})
    messages.append({"role": "user", "content": student_input})
    return PatientContext(
        system_prompt=system,
        messages=messages,
        disclosable_finding_ids=frozenset(fact["id"] for fact in facts),
        thinking_level=cast("ThinkingLevel", roleplay.get("thinking_level", DEFAULT_THINKING_LEVEL)),
    )
