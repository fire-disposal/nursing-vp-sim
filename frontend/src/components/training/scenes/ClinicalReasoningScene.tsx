import { Box, Button, Center, Group, Loader, Stack, Text } from "@mantine/core";
import { IconArrowLeft, IconClock } from "@tabler/icons-react";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { queryKeys } from "@/api/query-keys";
import { endTraining } from "@/api/training";
import ErrorBoundary from "@/components/ErrorBoundary";
import { useToast } from "@/components/Toast";
import { ActionPicker } from "@/components/training/clinical-reasoning/ActionPicker";
import { Composer } from "@/components/training/clinical-reasoning/Composer";
import { ConversationFeed } from "@/components/training/clinical-reasoning/ConversationFeed";
import { buildConversationFlow } from "@/components/training/clinical-reasoning/conversation-flow";
import { useClinicalReasoning } from "@/components/training/clinical-reasoning/useClinicalReasoning";
import { TrainingUnavailable, trainingUnavailableCopy } from "@/components/training/TrainingUnavailable";
import { useConfirm } from "@/components/ui/confirm";
import { useTrainingData } from "@/engine/TrainingDataContext";
import { useTrainingTimer } from "@/hooks/useTrainingTimer";
import { getApiErrorMessage } from "@/utils/error";
import "@/components/training/clinical-reasoning/clinical-reasoning.css";

export default function ClinicalReasoningScene({ recordId }: { recordId: string }) {
	return (
		<ErrorBoundary fallback={<TrainingUnavailable {...trainingUnavailableCopy.renderCrashed} onRetry={() => window.location.reload()} />}>
			<ClinicalConversation recordId={recordId} />
		</ErrorBoundary>
	);
}

function ClinicalConversation({ recordId }: { recordId: string }) {
	const record = useTrainingData();
	const queryClient = useQueryClient();
	const navigate = useNavigate();
	const toast = useToast();
	const { confirm } = useConfirm();
	const [confirming, setConfirming] = useState(false);
	const [ending, setEnding] = useState(false);
	const [endError, setEndError] = useState<string | null>(null);
	const finishing = useRef(false);
	const refreshRecord = useCallback(() => {
		void queryClient.invalidateQueries({ queryKey: queryKeys.training.detail(recordId) });
	}, [queryClient, recordId]);
	const clinical = useClinicalReasoning(recordId, refreshRecord);
	const { remaining, formatTime, expired } = useTrainingTimer({
		initialRemainingSeconds: record?.remaining_seconds ?? null,
		enabled: !ending,
		onTimeUp: () => {},
	});
	const flow = useMemo(() => clinical.state ? buildConversationFlow(
		record?.messages ?? [], record?.clinical_events ?? [], clinical.outbox, clinical.state,
	) : null, [record?.messages, record?.clinical_events, clinical.outbox, clinical.state]);
	const busy = clinical.sending || clinical.pendingAction !== null;
	const locked = confirming || ending || expired;

	const handleEnd = async () => {
		if (finishing.current || busy) return;
		finishing.current = true;
		setConfirming(true);
		const ok = await confirm({
			title: "结束本次训练？",
			message: "交卷后将根据本次对话和操作生成复盘。",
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
			toast.success("已交卷，正在生成评分");
			navigate(`/record/${recordId}`, { replace: true });
		} catch (error) {
			setEndError(getApiErrorMessage(error, "交卷失败，请重试"));
			finishing.current = false;
			setEnding(false);
		}
	};

	if (!clinical.state || !flow) {
		if (clinical.loading) return (
			<Center className="training-immersive-min"><Stack gap="sm" align="center"><Loader size="sm" /><Text>正在载入训练…</Text></Stack></Center>
		);
		return <TrainingUnavailable {...trainingUnavailableCopy.stateUnreadable(clinical.loadError)} onRetry={() => void clinical.reload()} />;
	}

	return (
		<Box className="cr-conversation">
			<header className="cr-header">
				<Group gap="xs" wrap="nowrap" miw={0}>
					<Button variant="subtle" color="gray" size="compact-sm" leftSection={<IconArrowLeft size={15} />} disabled={confirming || ending} onClick={() => navigate(`/record/${recordId}`)}>记录</Button>
					<Text fw={600} size="sm" truncate>{clinical.state.scenario.title || record?.case_name || "训练"}</Text>
				</Group>
				<Group gap="sm" wrap="nowrap" style={{ flexShrink: 0 }}>
					<Group gap={4} wrap="nowrap" c={expired ? "red" : "dimmed"}>
						<IconClock size={14} aria-hidden />
						<Text size="sm" className="tabular-nums" aria-label={remaining === null ? "不限时" : `剩余时间 ${formatTime(remaining)}`}>{formatTime(remaining)}</Text>
					</Group>
					<Button size="compact-sm" variant="light" onClick={() => void handleEnd()} loading={ending} disabled={confirming || ending || busy}>结束训练</Button>
				</Group>
			</header>
			<ConversationFeed scenario={clinical.state.scenario} flow={flow}>
				{clinical.sending && <p className="cr-pending" role="status">患者正在回应…</p>}
				{clinical.pendingAction && <p className="cr-pending" role="status">正在执行操作，等待结果…</p>}
				{clinical.actionError && (
					<div className="cr-notice" role="alert">
						<p>操作结果未确认：{clinical.actionError.message}</p>
						<Group gap="xs"><Button size="compact-xs" variant="light" color="orange" disabled={locked || busy} onClick={() => void clinical.retryAction()}>重试这一步</Button>
							<Button size="compact-xs" variant="subtle" color="gray" disabled={locked || busy} onClick={clinical.dismissActionError}>关闭提示</Button></Group>
					</div>
				)}
				{clinical.refreshError && (
					<div className="cr-notice" role="status"><p>资料刷新失败：{clinical.refreshError}</p><Button size="compact-xs" variant="subtle" disabled={locked || busy} onClick={() => void clinical.reload()}>重新加载</Button></div>
				)}
				{endError && <div className="cr-notice" role="alert"><p>{endError}</p><Button size="compact-xs" variant="light" onClick={() => void handleEnd()} disabled={confirming || ending || busy}>重试交卷</Button></div>}
				{expired && <p className="cr-pending" role="status">训练时间已到，请结束训练查看结果。</p>}
			</ConversationFeed>
			<footer className="cr-input-panel">
				<div className="cr-input-inner">
					<ActionPicker state={clinical.state} disabled={locked || busy} onObserve={clinical.observe} onAct={clinical.act} />
					<Composer sending={clinical.sending} sendError={clinical.sendError} locked={locked || clinical.pendingAction !== null} onSend={clinical.send} onRetrySend={clinical.retrySend} />
				</div>
			</footer>
		</Box>
	);
}
