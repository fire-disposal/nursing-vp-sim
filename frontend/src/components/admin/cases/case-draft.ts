import type { components } from "@/api/api-types.gen";

type CaseDetail = components["schemas"]["CaseDetail"];
export type RoleplayPreset = components["schemas"]["CaseRoleplay"];
export type ThinkingLevel = NonNullable<RoleplayPreset["thinking_level"]>;
type ObjectData = Record<string, unknown>;
export type FindingAccess = "initial" | "inquiry" | "exam";
export interface DraftFinding { id: string; label: string; note: string; kind: string; access: FindingAccess; entry: string }
export interface DraftAction { id: string; label: string; action: string; requires: string[] }
export interface CaseDraft {
	name: string;
	description: string;
	difficulty: string;
	timeLimit: number;
	workflow: "history_taking" | "clinical_reasoning";
	patientName: string;
	patientAge: number;
	patientGender: string;
	chiefComplaint: string;
	openingLine: string;
	setting: string;
	summary: string;
	learnerBrief: string;
	presentIllness: string;
	pastHistory: string;
	medicationHistory: string;
	allergyHistory: string;
	familyHistory: string;
	socialHistory: string;
	communicationStyle: string;
	background: string;
	personality: string;
	instructions: string;
	thinkingLevel: ThinkingLevel;
	findings: DraftFinding[];
	actions: DraftAction[];
}

export function objectData(value: unknown): ObjectData {
	return value && typeof value === "object" && !Array.isArray(value) ? value as ObjectData : {};
}
const text = (value: unknown) => typeof value === "string" ? value : "";
export const describeBackground = (value: unknown): string => typeof value === "string" ? value : Object.entries(objectData(value)).map(([key, item]) => `${key}：${String(item ?? "")}`).join("\n");
const strings = (value: unknown) => Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
const objects = (value: unknown) => Array.isArray(value) ? value.map(objectData) : [];

export function draftFrom(detail: CaseDetail | null, preset: RoleplayPreset): CaseDraft {
	const data = objectData(detail?.case_data);
	const patient = objectData(data.patient_info);
	const scenario = objectData(data.scenario);
	const roleplay = objectData(data.roleplay);
	const visible = new Set(strings(objectData(data.initial).visible_findings));
	return {
		name: detail?.name ?? "", description: detail?.description ?? "", difficulty: String(detail?.difficulty ?? 1), timeLimit: detail?.time_limit_minutes ?? 30,
		workflow: detail && data.workflow !== "clinical_reasoning" ? "history_taking" : "clinical_reasoning",
		patientName: text(patient.name), patientAge: typeof patient.age === "number" ? patient.age : 0, patientGender: text(patient.gender),
		chiefComplaint: text(data.chief_complaint), openingLine: text(data.opening_line),
		setting: text(scenario.setting), summary: text(scenario.summary), learnerBrief: text(scenario.learner_brief),
		presentIllness: text(data.present_illness), pastHistory: text(data.past_history), medicationHistory: text(data.medication_history),
		allergyHistory: text(data.allergy_history), familyHistory: text(data.family_history), socialHistory: text(data.social_history), communicationStyle: text(data.communication_style),
		background: describeBackground(data.deep_background), personality: describeBackground(data.personality),
		instructions: typeof roleplay.instructions === "string" ? roleplay.instructions : preset.instructions ?? "",
		thinkingLevel: (roleplay.thinking_level ?? preset.thinking_level ?? "off") as ThinkingLevel,
		findings: objects(data.findings).map((finding) => {
			const via = strings(finding.obtainable_via)[0] ?? "";
			return { id: text(finding.id), label: text(finding.label), note: text(finding.note), kind: text(finding.kind) || "observation",
				access: visible.has(text(finding.id)) ? "initial" : via.startsWith("inquiry") ? "inquiry" : "exam",
				entry: via.split(":").slice(1).join(":") };
		}),
		actions: objects(objectData(data.objectives).must_act).map((action) => ({ id: text(action.id), label: text(action.label), action: text(action.action), requires: strings(action.requires_findings) })),
	};
}

/** 只改表单实际编辑的字段；旧病例其余内容原样保留。 */
export function caseDataFrom(draft: CaseDraft, original: unknown): ObjectData {
	const base = objectData(original);
	const data: ObjectData = {
		...base, name: draft.name.trim(), description: draft.description, difficulty: Number(draft.difficulty), time_limit: draft.timeLimit,
		workflow: draft.workflow,
		patient_info: draft.patientName.trim() ? { ...objectData(base.patient_info), name: draft.patientName.trim(), age: draft.patientAge, gender: draft.patientGender } : null,
		chief_complaint: draft.chiefComplaint, opening_line: draft.openingLine,
		present_illness: draft.presentIllness, past_history: draft.pastHistory, medication_history: draft.medicationHistory,
		allergy_history: draft.allergyHistory, family_history: draft.familyHistory, social_history: draft.socialHistory,
		communication_style: draft.communicationStyle,
		deep_background: draft.background === describeBackground(base.deep_background) ? base.deep_background ?? "" : draft.background,
		personality: draft.personality === describeBackground(base.personality) ? base.personality ?? "" : draft.personality,
		roleplay: { ...objectData(base.roleplay), instructions: draft.instructions, thinking_level: draft.thinkingLevel },
	};
	if (draft.workflow === "clinical_reasoning") {
		const existingFindings = new Map(objects(base.findings).map((item) => [text(item.id), item]));
		const existingActions = new Map(objects(objectData(base.objectives).must_act).map((item) => [text(item.id), item]));
		data.scenario = { ...objectData(base.scenario), title: draft.name.trim(), setting: draft.setting, summary: draft.summary, learner_brief: draft.learnerBrief };
		data.findings = draft.findings.map((item) => ({
			...existingFindings.get(item.id), id: item.id, label: item.label, note: item.note, kind: item.kind,
			obtainable_via: unchangedAccess(item, existingFindings.get(item.id), base.initial)
				? existingFindings.get(item.id)?.obtainable_via ?? []
				: item.access === "initial" ? [] : [`${item.access === "exam" && item.kind === "lab" ? "lab" : item.access}:${item.entry.trim()}`],
		}));
		data.initial = { visible_findings: draft.findings.filter((item) => item.access === "initial").map((item) => item.id),
			hidden_findings: draft.findings.filter((item) => item.access !== "initial").map((item) => item.id) };
		data.objectives = { ...objectData(base.objectives), must_act: draft.actions.map((item) => ({
			...existingActions.get(item.id), id: item.id, label: item.label, action: item.action || item.label, requires_findings: item.requires,
		})) };
	}
	return data;
}

function unchangedAccess(item: DraftFinding, original: ObjectData | undefined, initial: unknown): boolean {
	if (!original) return false;
	const via = strings(original.obtainable_via)[0] ?? "";
	const access = strings(objectData(initial).visible_findings).includes(item.id) ? "initial" : via.startsWith("inquiry") ? "inquiry" : "exam";
	return item.access === access && item.entry === via.split(":").slice(1).join(":");
}
