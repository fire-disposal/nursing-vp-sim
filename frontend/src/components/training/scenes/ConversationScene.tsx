import { Box, Button, Group, Text } from "@mantine/core";
import { IconArrowLeft, IconClock } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { queryKeys } from "@/api/query-keys";
import { endTraining } from "@/api/training";
import ErrorBoundary from "@/components/ErrorBoundary";
import { useToast } from "@/components/Toast";
import { ActionPicker } from "@/components/training/conversation/ActionPicker";
import { Composer } from "@/components/training/conversation/Composer";
import { ConversationFeed } from "@/components/training/conversation/ConversationFeed";
import { buildConversationFlow } from "@/components/training/conversation/conversation-flow";
import { useTrainingConversation } from "@/components/training/conversation/useTrainingConversation";
import { TrainingUnavailable, trainingUnavailableCopy } from "@/components/training/TrainingUnavailable";
import { useConfirm } from "@/components/ui/confirm";
import { useTrainingData } from "@/engine/TrainingDataContext";
import { useTrainingTimer } from "@/hooks/useTrainingTimer";
import { getApiErrorMessage } from "@/utils/error";
import "@/components/training/conversation/conversation.css";

export default function ConversationScene({ recordId }: { recordId: string }) {
	return (
		<ErrorBoundary fallback={<TrainingUnavailable {...trainingUnavailableCopy.renderCrashed} onRetry={() => window.location.reload()} />}>
			<TrainingConversation recordId={recordId} />
		</ErrorBoundary>
	);
}

function TrainingConversation({ recordId }: { recordId: string }) {
	const record = useTrainingData();
	const queryClient = useQueryClient();
	const navigate = useNavigate();
	const toast = useToast();
	const { confirm } = useConfirm();
	const [confirming, setConfirming] = useState(false);
	const [ending, setEnding] = useState(false);
	const [endError, setEndError] = useState<string | null>(null);
	const finishing = useRef(false);
	const refreshRecord = useCallback(async () => {
		await queryClient.invalidateQueries({ queryKey: queryKeys.training.detail(recordId) }, { throwOnError: true });
	}, [queryClient, recordId]);
	const conversation = record?.conversation;
	const session = useTrainingConversation(recordId, record, refreshRecord);
	const { remaining, formatTime, expired } = useTrainingTimer({
		initialRemainingSeconds: record?.remaining_seconds ?? null,
		enabled: !ending,
		onTimeUp: () => {},
	});
	const flow = useMemo(() => conversation ? buildConversationFlow(
		record?.messages ?? [], record?.conversation_events ?? [], session.outbox, conversation,
	) : null, [record?.messages, record?.conversation_events, session.outbox, conversation]);
	const busy = session.sending || session.pendingAction !== null || session.refreshing;
	const locked = confirming || ending || expired;
	const unknownReply = session.sendError?.retryMode === "unknown";
	const endBlocked = busy || unknownReply || Boolean(session.refreshError);

	const handleEnd = async () => {
		if (finishing.current || endBlocked) return;
		finishing.current = true;
		setConfirming(true);
		const ok = await confirm({
			title: "结束本次训练？",
			message: "结束后可查看本次对话和操作记录。",
			confirmLabel: "交卷并查看结果", cancelLabel: "继续训练",
		});
		setConfirming(false);
		if (!ok) {
			finishing.current = false;
			return;
		}
		setEnding(true);
		setEndError(null);
		try {
			await endTraining(recordId);
			void queryClient.invalidateQueries({ queryKey: queryKeys.training.all });
			toast.success("训练已结束，可查看会话记录");
			navigate(`/record/${recordId}`, { replace: true });
		} catch (error) {
			setEndError(getApiErrorMessage(error, "交卷失败，请重试"));
			finishing.current = false;
			setEnding(false);
		}
	};

	if (!conversation || !flow) {
		return <TrainingUnavailable {...trainingUnavailableCopy.stateUnreadable(session.refreshError)} onRetry={() => void session.reload()} retrying={session.refreshing} />;
	}

	return (
		<Box className="cr-conversation">
			<header className="cr-header">
				<Group gap="xs" wrap="nowrap" miw={0}>
					<Button variant="subtle" color="gray" size="compact-sm" leftSection={<IconArrowLeft size={15} />} disabled={confirming || ending} onClick={() => navigate(`/record/${recordId}`)}>记录</Button>
					<Text fw={600} size="sm" truncate>{conversation.scenario.title || record?.case_name || "训练"}</Text>
				</Group>
				<Group gap="sm" wrap="nowrap" style={{ flexShrink: 0 }}>
					<Group gap={4} wrap="nowrap" c={expired ? "red" : "dimmed"}>
						<IconClock size={14} aria-hidden />
						<Text size="sm" className="tabular-nums" aria-label={remaining === null ? "不限时" : `剩余时间 ${formatTime(remaining)}`}>{formatTime(remaining)}</Text>
					</Group>
					<Button size="compact-sm" variant="light" onClick={() => void handleEnd()} loading={ending} disabled={confirming || ending || endBlocked}>结束训练</Button>
				</Group>
			</header>
			<ConversationFeed scenario={conversation.scenario} flow={flow}>
				{session.sending && <p className="cr-pending" role="status">患者正在回应…</p>}
				{session.pendingAction && <p className="cr-pending" role="status">正在执行操作，等待结果…</p>}
				{session.actionError && (
					<div className="cr-notice" role="alert">
						<p>操作结果未确认：{session.actionError.message}</p>
						<Group gap="xs"><Button size="compact-xs" variant="light" color="orange" disabled={locked || endBlocked} onClick={() => void session.retryAction()}>重试这一步</Button>
							<Button size="compact-xs" variant="subtle" color="gray" disabled={locked || busy} onClick={session.dismissActionError}>关闭提示</Button></Group>
					</div>
				)}
				{session.refreshError && (
					<div className="cr-notice" role="status"><p>资料刷新失败：{session.refreshError}</p><Button size="compact-xs" variant="subtle" disabled={confirming || ending || busy} onClick={() => void session.reload()}>重新加载</Button></div>
				)}
				{endError && <div className="cr-notice" role="alert"><p>{endError}</p><Button size="compact-xs" variant="light" onClick={() => void handleEnd()} disabled={confirming || ending || endBlocked}>重试交卷</Button></div>}
				{expired && <p className="cr-pending" role="status">训练时间已到，请结束训练查看结果。</p>}
			</ConversationFeed>
			<footer className="cr-input-panel">
				<div className="cr-input-inner">
					<ActionPicker actions={conversation.actions ?? []} disabled={locked || endBlocked} onAction={session.runAction} />
					<Composer sending={session.sending} sendError={session.sendError} locked={locked || session.pendingAction !== null || session.refreshing || Boolean(session.refreshError)} retryLocked={confirming || ending || busy || Boolean(session.refreshError) || (expired && !unknownReply)} onSend={session.send} onRetrySend={session.retrySend} />
				</div>
			</footer>
		</Box>
	);
}
