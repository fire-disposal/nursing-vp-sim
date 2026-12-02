import type { components } from "@/api/api-types.gen";
import type { Conversation, ConversationEvidence, ConversationEvent } from "./types";
import type { ConversationOutboxEntry } from "./useTrainingConversation";

type Message = components["schemas"]["MessageItem"];

interface EntryBase {
	key: string;
	createdAt: string | null;
	evidence: ConversationEvidence[];
}

export type ConversationEntry = EntryBase & (
	| { kind: "message"; messageId: number | null; role: string; content: string; sending: boolean }
	| { kind: "observe" | "act"; targetId: string; label: string }
);

/** 只按服务端时间回放；本端尚未同步的消息按发送顺序追加，绝不按文本去重。 */
export function buildConversationFlow(
	messages: readonly Message[],
	events: readonly ConversationEvent[],
	outbox: readonly ConversationOutboxEntry[],
	state: Conversation,
) {
	const evidence = state.evidence ?? [];
	const persistedIds = new Set(messages.map((message) => message.id));
	const initialEvidence = evidence.filter((item) => item.source === "initial");
	const assigned = new Set(initialEvidence.map((item) => item.finding_id));
	const evidenceForMessage = (id: number | null, role: string) => {
		const items = role === "patient" && id !== null
			? evidence.filter((item) => item.message_id === id && !assigned.has(item.finding_id))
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
		const eventEvidence = event.kind === "observe"
			? evidence.filter((item) => item.finding_id === event.target_id && !assigned.has(item.finding_id))
			: [];
		for (const item of eventEvidence) assigned.add(item.finding_id);
		persisted.push({
			key: `action:${event.id}`, kind: event.kind, targetId: event.target_id,
			label: event.label, createdAt: event.created_at, evidence: eventEvidence,
		});
	}
	const hasTime = (entry: ConversationEntry) => entry.createdAt !== null && Number.isFinite(Date.parse(entry.createdAt));
	// API 时间保留微秒；Date.parse 只保留毫秒，不能拿跨表 ID 打破真实时间顺序。
	const fraction = (value: string) => (value.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0");
	const timed = persisted.filter(hasTime).sort((a, b) =>
		Date.parse(a.createdAt!) - Date.parse(b.createdAt!) || fraction(a.createdAt!).localeCompare(fraction(b.createdAt!)),
	);
	return {
		entries: [...timed, ...local],
		initialEvidence,
		unplacedEvidence: evidence.filter((item) => !assigned.has(item.finding_id)),
		unplacedEntries: persisted.filter((entry) => !hasTime(entry)),
	};
}
