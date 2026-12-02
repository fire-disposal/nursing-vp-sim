import type { CaseJsonValue } from "./CaseEditorState";
import { getDefaultCaseJson } from "./CaseEditorState";
import {
	METADATA_KEYS,
	withClinicalReasoningTemplate,
} from "./clinicalReasoningTemplate";

export type CaseWorkflowId = "history_taking" | "clinical_reasoning";

export interface CaseWorkflow {
	id: CaseWorkflowId;
	label: string;
	description: string;
}

/** 已有工作区的病例模板；未实现的方向不出现在作者入口。 */
export const CASE_WORKFLOWS: readonly CaseWorkflow[] = [
	{
		id: "history_taking",
		label: "病史采集",
		description: "护患对话、床旁检查、护理记录与评分反馈",
	},
	{
		id: "clinical_reasoning",
		label: "证据驱动训练",
		description: "场景、证据、行动、沟通与确定性锚点",
	},
];

export function isCaseWorkflowId(value: string): value is CaseWorkflowId {
	return value === "history_taking" || value === "clinical_reasoning";
}

export function workflowOf(workflow: string | undefined): CaseWorkflow {
	return CASE_WORKFLOWS.find((item) => item.id === (workflow || "history_taking")) ?? CASE_WORKFLOWS[0];
}

/** 切换训练类型时替换内容模板，仅保留公共元数据，避免残留另一类型的字段。 */
export function withWorkflowTemplate(
	current: Record<string, CaseJsonValue>,
	workflow: CaseWorkflowId,
): Record<string, CaseJsonValue> {
	if (workflow === "clinical_reasoning") return withClinicalReasoningTemplate(current);
	const next = getDefaultCaseJson();
	for (const key of METADATA_KEYS) next[key] = current[key];
	return next;
}
