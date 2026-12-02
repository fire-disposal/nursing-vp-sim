import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "@/api/api-types.gen";
import { sendTrainingMessage } from "@/api/chat";
import { postToolCommand } from "@/api/training";
import { getApiErrorMessage } from "@/utils/error";
import type { ConversationAction } from "./types";

type RecordDetail = components["schemas"]["TrainingRecordDetail"];

export interface ConversationOutboxEntry {
	id: number;
	persistedId: number | null;
	role: "student" | "patient";
	content: string;
	sending: boolean;
}

export interface ConversationSendError {
	message: string;
	content: string;
	requestId: string;
	/** 未知结果复用原 key；已保存的失败回合必须新建一轮。 */
	retryMode: "unknown" | "failed" | "rejected";
	code?: string;
}

export const SAFETY_BLOCKED_CODE = "chat.safety_blocked";

interface ActionError {
	message: string;
	action: ConversationAction;
	idemKey: string;
}

function responseOf(error: unknown): { status?: number; detail?: Record<string, unknown> } | null {
	if (!error || typeof error !== "object" || !("response" in error)) return null;
	const response = error.response;
	if (!response || typeof response !== "object") return null;
	const data = "data" in response && response.data && typeof response.data === "object" ? response.data : null;
	const detail = data && "detail" in data && data.detail && typeof data.detail === "object" ? data.detail as Record<string, unknown> : undefined;
	return { status: "status" in response && typeof response.status === "number" ? response.status : undefined, detail };
}

/** 只保存本端在途状态。场景、资料、可用操作都由 record.conversation 提供。 */
export function useTrainingConversation(recordId: string, record: RecordDetail | null, onRecordChanged: () => Promise<void>) {
	const disposed = useRef(false);
	const busy = useRef(false);
	const sequence = useRef(-1);
	const failedLocalId = useRef<number | null>(null);
	const [outbox, setOutbox] = useState<ConversationOutboxEntry[]>([]);
	const [sending, setSending] = useState(false);
	const [sendError, setSendError] = useState<ConversationSendError | null>(null);
	const [pendingAction, setPendingAction] = useState<ConversationAction | null>(null);
	const [actionError, setActionError] = useState<ActionError | null>(null);
	const [refreshing, setRefreshing] = useState(false);
	const [refreshError, setRefreshError] = useState<string | null>(null);

	useEffect(() => {
		disposed.current = false;
		return () => { disposed.current = true; };
	}, []);
	useEffect(() => {
		const ids = new Set(record?.messages.map((message) => message.id));
		setOutbox((current) => current.filter((entry) => entry.persistedId === null || !ids.has(entry.persistedId)));
	}, [record?.messages]);

	const reload = useCallback(async () => {
		setRefreshing(true);
		setRefreshError(null);
		try {
			await onRecordChanged();
		} catch (error) {
			if (!disposed.current) setRefreshError(getApiErrorMessage(error, "最新资料未能加载，请重试"));
		} finally {
			if (!disposed.current) setRefreshing(false);
		}
	}, [onRecordChanged]);

	const dispatchSend = useCallback(async (content: string, requestId: string, localId: number | null) => {
		if (busy.current) return;
		busy.current = true;
		setSending(true);
		setSendError(null);
		const studentId = localId ?? sequence.current--;
		setOutbox((current) => localId === null
			? [...current, { id: studentId, persistedId: null, role: "student", content, sending: true }]
			: current.map((entry) => entry.id === studentId ? { ...entry, sending: true } : entry));
		try {
			const reply = await sendTrainingMessage(recordId, content, requestId);
			if (disposed.current) return;
			const studentMessageId = reply.operation?.student_message_id;
			const patientMessageId = reply.operation?.patient_message_id;
			const patientId = sequence.current--;
			setOutbox((current) => [
				...current.map((entry) => entry.id === studentId ? {
					...entry, sending: false, persistedId: typeof studentMessageId === "number" ? studentMessageId : null,
				} : entry),
				{ id: patientId, persistedId: typeof patientMessageId === "number" ? patientMessageId : null, role: "patient", content: reply.content, sending: false },
			]);
			await reload();
		} catch (error) {
			if (disposed.current) return;
			const response = responseOf(error);
			const failed = response?.detail?.status === "failed" ? response.detail : null;
			const pending = response?.detail?.status === "pending";
			const status = response?.status ?? 0;
			// 网关 5xx / 超时不能证明服务端没有保存，继续使用原请求键。
			const rejected = status >= 400 && status < 500 && status !== 408 && status !== 499 && !pending;
			const savedId = typeof response?.detail?.student_message_id === "number" ? response.detail.student_message_id : null;
			setOutbox((current) => current.map((entry) => entry.id === studentId ? { ...entry, sending: false, persistedId: savedId ?? entry.persistedId } : entry));
			failedLocalId.current = failed ? null : studentId;
			setSendError({
				content, requestId,
				message: getApiErrorMessage(error, failed ? "患者回复生成失败，请重试" : "消息请求未完成，请重试"),
				retryMode: failed ? "failed" : rejected ? "rejected" : "unknown",
				code: typeof response?.detail?.code === "string" ? response.detail.code : undefined,
			});
		} finally {
			busy.current = false;
			if (!disposed.current) setSending(false);
		}
	}, [recordId, reload]);

	const send = useCallback(async (content: string) => {
		const text = content.trim();
		if (!text || sendError?.retryMode === "unknown") return;
		if (sendError?.retryMode === "rejected" && failedLocalId.current !== null) {
			const rejectedId = failedLocalId.current;
			setOutbox((current) => current.filter((entry) => entry.id !== rejectedId));
		}
		await dispatchSend(text, crypto.randomUUID(), null);
	}, [dispatchSend, sendError]);
	const retrySend = useCallback(async () => {
		if (!sendError) return;
		await dispatchSend(sendError.content,
			sendError.retryMode === "unknown" ? sendError.requestId : crypto.randomUUID(),
			sendError.retryMode === "failed" ? null : failedLocalId.current);
	}, [dispatchSend, sendError]);

	const submit = useCallback(async (action: ConversationAction, idemKey: string) => {
		if (busy.current) return;
		busy.current = true;
		setPendingAction(action);
		setActionError(null);
		let revision = record?.conversation?.revision ?? null;
		try {
			for (let attempt = 0; attempt < 2; attempt += 1) {
				try {
					const result = await postToolCommand(recordId, { cmd: action.command, params: action.params, idem_key: idemKey, revision });
					if (!result.ok) throw new Error(result.error || "服务端拒绝了这次操作");
					if (!disposed.current) await reload();
					return;
				} catch (error) {
					const response = responseOf(error);
					const current = response?.detail?.current_revision;
					if (attempt === 0 && response?.status === 409 && typeof current === "number") {
						revision = current;
						continue;
					}
					throw error;
				}
			}
		} catch (error) {
			if (!disposed.current) setActionError({ action, idemKey, message: getApiErrorMessage(error, "操作结果未确认，请重试") });
		} finally {
			busy.current = false;
			if (!disposed.current) setPendingAction(null);
		}
	}, [record?.conversation?.revision, recordId, reload]);

	return {
		outbox, sending, sendError, send, retrySend,
		pendingAction, actionError, refreshing, refreshError, reload,
		runAction: (action: ConversationAction) => submit(action, crypto.randomUUID()),
		retryAction: () => actionError ? submit(actionError.action, actionError.idemKey) : Promise.resolve(),
		dismissActionError: () => setActionError(null),
	};
}
