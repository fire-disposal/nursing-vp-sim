"""会话读视图：两种训练共用呈现，只有操作与病例事实各有来源。"""

from models import TrainingRecord
from modules.training.clinical_reasoning.state import public_state_for
from modules.training.tools.physical_exam_rules import available_operations
from modules.training.workflows import record_activity_available
from schemas.training.records import (
    ConversationAction,
    ConversationEventItem,
    ConversationEvidence,
    ConversationScenario,
    ConversationState,
)


def result_label(result: dict) -> str:
    label = str(result.get("label") or "检查结果")
    value = "" if result.get("value") is None else str(result["value"])
    unit = str(result.get("unit") or "")
    return f"{label}：{value}{unit}" if value else label


def conversation_for(
    record: TrainingRecord,
    case_data: dict,
    events: list[ConversationEventItem],
    *,
    hide_case_info: bool = False,
) -> ConversationState:
    if record.workflow_id == "clinical_reasoning":
        public = public_state_for(case_data, record.runtime_state, revision=record.revision)
        scenario = ConversationScenario(**public["scenario"])
        if hide_case_info:
            scenario.title = "训练现场"
            scenario.summary = ""
        actions = [
            ConversationAction(
                id=f"observe:{item['finding_id']}",
                label=item["label"],
                kind="observe",
                command="clinical_judgment.observe",
                params={"finding_id": item["finding_id"]},
            )
            for item in public["available_findings"]
        ]
        actions.extend(
            ConversationAction(
                id=f"act:{item['id']}",
                label=item["label"],
                kind="act",
                command="clinical_judgment.act",
                params={"objective_id": item["id"]},
            )
            for item in public["objectives"]["must_act"]
            if item["available"] and not item["completed"]
        )
        return ConversationState(
            scenario=scenario,
            evidence=[
                ConversationEvidence(**{key: value for key, value in item.items() if value is not None})
                for item in public["evidence"]
            ],
            actions=actions if record_activity_available(record, "clinical_judgment") else [],
            revision=record.revision,
        )

    scenario_data = case_data.get("scenario") or {}
    scenario = ConversationScenario(
        title="训练现场" if hide_case_info else str(scenario_data.get("title") or "与患者交流"),
        setting=str(scenario_data.get("setting") or ""),
        summary="" if hide_case_info else str(scenario_data.get("summary") or case_data.get("chief_complaint") or ""),
        learner_brief=str(scenario_data.get("learner_brief") or "了解患者此刻的情况，选择你认为需要的评估。"),
    )
    recorded = {event.target_id for event in events if event.kind == "observe"}
    # 无动作行的旧资料只能作为已知信息；不为它补写时间或伪造操作事件。
    evidence = [
        ConversationEvidence(
            finding_id=f"legacy-exam:{index}",
            label=result_label(item),
            source="observation",
        )
        for index, item in enumerate((record.runtime_state or {}).get("exam_results", []))
        if isinstance(item, dict) and str(item.get("type") or "") not in recorded
    ]
    return ConversationState(
        scenario=scenario,
        evidence=evidence,
        actions=[
            ConversationAction(
                id=f"exam:{item['id']}",
                label=item["label"],
                kind="observe",
                command="physical_exam.measure",
                params={"op_type": item["id"]},
            )
            for item in available_operations(case_data)
            if record_activity_available(record, "physical_exam")
        ],
        revision=record.revision,
    )
