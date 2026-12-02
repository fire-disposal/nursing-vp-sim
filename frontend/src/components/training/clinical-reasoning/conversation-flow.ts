import type { components } from "@/api/api-types.gen";
import type { ClinicalEvidence, ClinicalJudgmentState } from "@/api/clinical-reasoning";
import type { ClinicalOutboxEntry } from "./useClinicalReasoning";

type Message = components["schemas"]["MessageItem"];
export type ClinicalEvent = components["schemas"]["ClinicalEventItem"];

interface EntryBase {
	key: string;
	createdAt: string | null;
	evidence: ClinicalEvidence[];
}

export type ConversationEntry = EntryBase & (
	| { kind: "message"; messageId: number | null; role: string; content: string; sending: boolean }
	| { kind: "observe" | "act"; targetId: string; label: string }
);

/** 只按服务端时间回放；本端尚未同步的消息按发送顺序追加，绝不按文本去重。 */
export function buildConversationFlow(
	messages: readonly Message[],
	events: readonly ClinicalEvent[],
	outbox: readonly ClinicalOutboxEntry[],
	state: ClinicalJudgmentState,
) {
	const persistedIds = new Set(messages.map((message) => message.id));
	const initialEvidence = state.evidence.filter((item) => item.source === "initial");
	const assigned = new Set(initialEvidence.map((item) => item.finding_id));
	const evidenceForMessage = (id: number | null, role: string) => {
		const items = role === "patient" && id !== null
			? state.evidence.filter((item) => item.message_id === id && !assigned.has(item.finding_id))
			: [];
		for (const item of items) assigned.add(item.finding_id);
		return items;
	};
	const persisted: ConversationEntry[] = messages.map((message) => ({
		key: `message:${message.id}`, kind: "message", messageId: message.id,
		role: message.role, content: message.content, sending: false,
		createdAt: message.created_at, evidence: evidenceForMessage(message.id, message.role),
	}));
	const local: ConversationEntry[] = outbox
		.filter((message) => message.persistedId === null || !persistedIds.has(message.persistedId))
		.map((message) => ({
			key: `local:${message.id}`, kind: "message", messageId: message.persistedId,
			role: message.role, content: message.content, sending: message.sending,
			createdAt: null, evidence: evidenceForMessage(message.persistedId, message.role),
		}));
	for (const event of events) {
		const evidence = event.kind === "observe"
			? state.evidence.filter((item) => item.finding_id === event.target_id && !assigned.has(item.finding_id))
			: [];
		for (const item of evidence) assigned.add(item.finding_id);
		persisted.push({
			key: `action:${event.id}`, kind: event.kind, targetId: event.target_id,
			label: event.label, createdAt: event.created_at, evidence,
		});
	}
	const hasTime = (entry: ConversationEntry) => entry.createdAt !== null && Number.isFinite(Date.parse(entry.createdAt));
	// API 时间保留微秒；Date.parse 只保留毫秒，不能拿跨表 ID 打破真实时间顺序。
	const fraction = (value: string) => (value.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0");
	const timed = persisted.filter(hasTime).sort((a, b) =>
		Date.parse(a.createdAt!) - Date.parse(b.createdAt!) || fraction(a.createdAt!).localeCompare(fraction(b.createdAt!)),
	);
	const recordedActions = new Set(events.filter((event) => event.kind === "act").map((event) => event.target_id));
	return {
		entries: [...timed, ...local],
		initialEvidence,
		unplacedEvidence: state.evidence.filter((item) => !assigned.has(item.finding_id)),
		unplacedEntries: persisted.filter((entry) => !hasTime(entry)),
		unplacedActions: state.objectives.must_act.filter((item) => item.completed && !recordedActions.has(item.id)),
	};
}
