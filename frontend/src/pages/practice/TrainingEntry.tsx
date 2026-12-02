import { useQuery } from "@tanstack/react-query";
import { Center, Loader, Stack, Text } from "@mantine/core";
import { useEffect, useRef, useState } from "react";
import { Navigate, useParams } from "react-router-dom";
import { queryKeys } from "@/api/query-keys";
import { QuestionnaireModal } from "@/components/QuestionnaireModal";
import { TrainingUnavailable, trainingUnavailableCopy } from "@/components/training/TrainingUnavailable";
import { useQuestionnaire } from "@/hooks/useQuestionnaire";
import { getRecordDetail, pauseTraining, pauseTrainingOnHide, resumeTraining } from "@/api/training";
import { TRAINING_SCENES } from "@/components/training/scenes/scene-registry";
import { TrainingDataProvider } from "@/engine/TrainingDataContext";

export default function TrainingEntry() {
	const { recordId } = useParams<{ recordId: string }>();
	const [sessionReady, setSessionReady] = useState(false);
	const questionnairePauseActiveRef = useRef(false);
	const questionnairePauseRequestRef = useRef<Promise<unknown> | null>(null);

	// 唯一数据查询 — 整个训练页子树共享此缓存
	const { data: record, isLoading, isFetching, error, refetch } = useQuery({
		queryKey: queryKeys.training.detail(recordId ?? ""),
		queryFn: () => getRecordDetail(Number(recordId!)).then((r) => r.data),
		enabled: !!recordId,
		retry: 3,
		staleTime: 5 * 60_000,
		// 训练进行中每 15s 轻量轮询：感知服务端状态变更（他端结束、remaining 校准）。
		refetchInterval: (query) =>
			query.state.data?.status === "in_progress" ? 15_000 : false,
	});

	// 进入训练页：恢复引导/盲盒暂停时间；独立考核由服务端保持连续计时。
	useEffect(() => {
		if (!recordId) return;
		questionnairePauseActiveRef.current = false;
		setSessionReady(false);
		resumeTraining(Number(recordId))
			.catch(() => {})
			.finally(() => {
				setSessionReady(true);
				void refetch();
			});
	}, [recordId, refetch]);

	const mode = record?.mode;
	useEffect(() => {
		if (!recordId || !mode) return;
		return () => {
			const pendingQuestionnairePause =
				questionnairePauseRequestRef.current?.catch(() => {});
			void (pendingQuestionnairePause ?? Promise.resolve()).then(() =>
				pauseTraining(Number(recordId)),
			);
		};
	}, [mode, recordId]);

	// 页面关闭/刷新/进入 bfcache：服务端按模式决定暂停，且会结束问卷专用暂停。
	// 必须是**带 Authorization 的 keepalive 请求** —— 旧实现的 navigator.sendBeacon 无法
	// 附加请求头，服务端 401，从未真正暂停；而且此处无法向正在卸载的页面回报结果，
	// 因此不承诺任何状态（页面已离开，UI 也不该显示「已暂停」——重进时以服务端 detail 为准）。
	useEffect(() => {
		if (!recordId || !mode) return;
		const handler = (event: PageTransitionEvent) => {
			if (event.persisted) return; // 进 bfcache：页面未真正离开，训练仍在继续
			void pauseTrainingOnHide(recordId).catch(() => {
				/* 页面正在卸载：无法提示，也不谎称已暂停（服务端 detail 才是真值） */
			});
		};
		window.addEventListener("pagehide", handler);
		return () => window.removeEventListener("pagehide", handler);
	}, [mode, recordId]);

	const caseId = record?.case_id ?? null;

	const {
		checkResponse,
		hasChecked: qHasChecked,
		isLoading: qLoading,
		shouldShow: qShouldShow,
		check: qCheck,
		submit: qSubmit,
		dismiss: qDismiss,
	} = useQuestionnaire({
		caseId,
		trigger: "before_training",
	});

	useEffect(() => {
		if (caseId && sessionReady) void qCheck();
	}, [caseId, qCheck, sessionReady]);
	useEffect(() => {
		if (!recordId) return;
		const requiredQuestionnaireOpen =
			qShouldShow && checkResponse?.is_required === true;
		if (requiredQuestionnaireOpen && !questionnairePauseActiveRef.current) {
			questionnairePauseActiveRef.current = true;
			const request = pauseTraining(Number(recordId), { questionnaire: true });
			questionnairePauseRequestRef.current = request;
			void request
				.catch(() => {
					questionnairePauseActiveRef.current = false;
				})
				.finally(() => {
					if (questionnairePauseRequestRef.current === request) {
						questionnairePauseRequestRef.current = null;
					}
				});
		} else if (!requiredQuestionnaireOpen && questionnairePauseActiveRef.current) {
			questionnairePauseActiveRef.current = false;
			const pendingQuestionnairePause =
				questionnairePauseRequestRef.current?.catch(() => {});
			void (pendingQuestionnairePause ?? Promise.resolve()).then(() =>
				resumeTraining(Number(recordId)),
			);
		}
	}, [checkResponse?.is_required, qShouldShow, recordId]);

	if (!recordId) return <Text p="md">缺少训练记录 ID</Text>;
	if (isLoading) return <TrainingSkeleton />;
	if (error) {
		return (
			<TrainingUnavailable
				{...trainingUnavailableCopy.loadFailed}
				detail={error instanceof Error ? error.message : trainingUnavailableCopy.loadFailed.detail}
				onRetry={() => refetch()}
				retrying={isFetching}
			/>
		);
	}
	if (!record) {
		return (
			<TrainingUnavailable {...trainingUnavailableCopy.missing} onRetry={() => refetch()} retrying={isFetching} />
		);
	}
	// 会话一旦结束（本端交卷、他端结束、超时结算、患者中止），训练工作区就不再适用：
	// 服务端 manifest 会把唯一的「结束训练」动作置为不可用（`SESSION_NOT_ACTIVE`），而结果、
	// 评分进度与重试都只在记录详情页。旧实现继续渲染训练界面，学生点开确认框只能看到
	// 禁用按钮与「训练已结束」的阻塞项——既拿不到评分，也找不到出口。
	if (record.status !== "in_progress") {
		return <Navigate to={`/record/${recordId}`} replace />;
	}
	if (!qHasChecked) return <TrainingSkeleton />;

	const workflow = record.manifest?.workflow;
	const workflowId = workflow && typeof workflow === "object" && "id" in workflow && typeof workflow.id === "string" ? workflow.id : null;
	if (!workflowId) {
		if (isFetching || !sessionReady) return <TrainingSkeleton />;
		return <TrainingUnavailable {...trainingUnavailableCopy.stateUnreadable("服务器没有返回本次训练的类型，请重试。")} onRetry={() => refetch()} />;
	}
	const SceneComponent = TRAINING_SCENES[workflowId];
	if (!SceneComponent) {
		return <TrainingUnavailable {...trainingUnavailableCopy.workspaceMissing(workflowId)} onRetry={() => refetch()} retrying={isFetching} />;
	}

	const requiredQuestionnaireOpen = qShouldShow && checkResponse?.is_required === true;

	return (
		<TrainingDataProvider value={record}>
			{qShouldShow && checkResponse && (
				<QuestionnaireModal
					key={checkResponse.template_id}
					open={qShouldShow}
					onComplete={() => { void qCheck(); }}
					onSkip={qDismiss}
					// 必答问卷的题目拿不到时不得让场景一直空着：给出重试入口（重新 check）
					onRetry={() => { void qCheck(); }}
					checkResponse={checkResponse}
					loading={qLoading}
					onSubmit={qSubmit}
				/>
			)}
			{!requiredQuestionnaireOpen && (
				<SceneComponent key={recordId} recordId={recordId} />
			)}
		</TrainingDataProvider>
	);
}

function TrainingSkeleton() {
	return (
		<Center className="training-immersive-min" aria-busy="true" aria-label="正在载入训练">
			<Stack align="center" gap="sm"><Loader size="sm" /><Text size="sm" c="dimmed">正在载入会话…</Text></Stack>
		</Center>
	);
}
