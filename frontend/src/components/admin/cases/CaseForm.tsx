import { Alert, Box, Button, Group, Loader, MultiSelect, NativeSelect, NumberInput, Paper, SimpleGrid, Stack, Text, Textarea, TextInput, Title } from "@mantine/core";
import { IconChevronLeft, IconPlus, IconTrash } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { getCaseDetail, getCaseRoleplayDefaults, publishReportOf } from "@/api";
import type { components } from "@/api/api-types.gen";
import { queryKeys } from "@/api/query-keys";
import { useToast } from "@/components/Toast";
import { useConfirm } from "@/components/ui/confirm";
import ErrorState from "@/components/ui/error-state";
import { getApiErrorMessage } from "@/utils/error";
import { type CaseDraft, caseDataFrom, draftFrom, objectData, type ThinkingLevel } from "./case-draft";
import { CaseStatusBadge } from "./CaseStatusBadge";
import CaseValidationReportView from "./CaseValidationReportView";
import { useCreateCase, usePublishCase, useUpdateCase } from "./useCaseMutations";

export const CASES_LIST_PATH = "/admin/cases";
export const newCasePath = () => `${CASES_LIST_PATH}/new`;
export const editCasePath = (caseId: number | string) => `${CASES_LIST_PATH}/${caseId}`;
interface Props { caseId: number | null; startWithAiPanel?: boolean }
type ValidationReport = components["schemas"]["CaseValidationReport"];
type SaveFeedback = { message: string; report: ValidationReport | null };
type CaseMeta = { id: number | null; status: string; revision: number | null };
const findingsKinds = [
	{ value: "observation", label: "一般观察" }, { value: "history", label: "患者经历" },
	{ value: "vital_sign", label: "生命体征" }, { value: "exam", label: "检查" }, { value: "lab", label: "检验" },
];

/** 病例写作只编辑训练实际消费的资料；其余已有声明保持原样。 */
export default function CaseFormPage({ caseId }: Props) {
	const navigate = useNavigate();
	const location = useLocation();
	const feedback = (location.state as { caseSaveFeedback?: SaveFeedback } | null)?.caseSaveFeedback;
	const toast = useToast();
	const { confirm } = useConfirm();
	const [draft, setDraft] = useState<CaseDraft | null>(null);
	const [meta, setMeta] = useState<CaseMeta>({ id: caseId, status: "draft", revision: null });
	const [saved, setSaved] = useState("");
	const [error, setError] = useState(feedback?.message ?? "");
	const [report, setReport] = useState<ValidationReport | null>(feedback?.report ?? null);
	const [saving, setSaving] = useState(false);
	const initialized = useRef(false);
	const original = useRef<unknown>({});
	const create = useCreateCase();
	const update = useUpdateCase();
	const publish = usePublishCase();
	const detail = useQuery({ queryKey: queryKeys.cases.managed.detail(caseId ?? "new"), queryFn: () => getCaseDetail(caseId!).then((response) => response.data), enabled: caseId != null, retry: false });
	const preset = useQuery({ queryKey: ["case-roleplay-defaults"], queryFn: () => getCaseRoleplayDefaults().then((response) => response.data), staleTime: 5 * 60_000, retry: false });

	useEffect(() => {
		if (feedback) navigate(location.pathname, { replace: true, state: null });
	}, [feedback, location.pathname, navigate]);
	useEffect(() => {
		if (initialized.current || !preset.data || (caseId != null && !detail.data)) return;
		const loaded = detail.data ?? null;
		const next = draftFrom(loaded, preset.data);
		original.current = loaded?.case_data ?? {};
		setDraft(next);
		setSaved(JSON.stringify(next));
		if (loaded) setMeta({ id: loaded.id, status: loaded.status, revision: loaded.current_revision_no ?? null });
		initialized.current = true;
	}, [caseId, detail.data, preset.data]);
	const dirty = draft != null && JSON.stringify(draft) !== saved;
	useEffect(() => {
		if (!dirty) return;
		const preventUnload = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ""; };
		window.addEventListener("beforeunload", preventUnload);
		return () => window.removeEventListener("beforeunload", preventUnload);
	}, [dirty]);
	const leave = async () => {
		if (dirty && !await confirm({ title: "离开病例编辑", message: "还有未保存的内容，确定离开？", confirmLabel: "放弃修改" })) return;
		navigate(CASES_LIST_PATH);
	};
	const change = <K extends keyof CaseDraft>(key: K, value: CaseDraft[K]) => setDraft((previous) => previous ? { ...previous, [key]: value } : previous);
	const archived = meta.status === "archived";
	const published = meta.status === "published";

	const save = async (andPublish: boolean) => {
		if (!draft || saving || archived) return;
		setError(""); setReport(null);
		if (!draft.name.trim()) { setError("请填写病例名称。"); return; }
		if (draft.patientName && !["男", "女"].includes(draft.patientGender)) { setError("填写患者姓名后，请同时填写年龄与性别。"); return; }
		if (draft.findings.some((item) => !item.label.trim() || (item.access !== "initial" && !item.entry.trim())) || draft.actions.some((item) => !item.label.trim())) {
			setError("请填写每条资料的内容和获取方式，以及行动名称；不需要的空行可以删除。"); return;
		}
		setSaving(true);
		let id = meta.id;
		let persisted = false;
		try {
			const data = caseDataFrom(draft, original.current);
			const response = id == null ? await create.mutateAsync({ case_data: data, is_open: false }) : await update.mutateAsync({ id, data: { case_data: data } });
			id = response.data.id;
			setMeta({ id, status: response.data.status, revision: response.data.current_revision_no ?? null });
			original.current = data;
			setSaved(JSON.stringify(draft));
			persisted = true;
			if (andPublish && response.data.status !== "published") {
				const result = await publish.mutateAsync(id);
				setMeta({ id, status: result.data.case.status, revision: result.data.case.current_revision_no ?? null });
			}
			toast.success(andPublish || published ? "病例已发布" : "草稿已保存");
			if (caseId == null) navigate(editCasePath(id), { replace: true });
		} catch (failure) {
			const nextFeedback: SaveFeedback = {
				message: `${persisted ? "草稿已保存，发布未完成。" : ""}${getApiErrorMessage(failure, "保存失败，请重试。")}`,
				report: publishReportOf(failure),
			};
			setReport(nextFeedback.report);
			setError(nextFeedback.message);
			// 草稿已创建但发布失败，也切到真实病例地址；刷新不会回到新建页。
			if (caseId == null && persisted && id != null) navigate(editCasePath(id), { replace: true, state: { caseSaveFeedback: nextFeedback } });
		} finally { setSaving(false); }
	};

	if (detail.isError && !draft) return <ErrorState title="加载病例失败" error={detail.error} onRetry={() => { void detail.refetch(); }} />;
	if (preset.isError && !draft) return <ErrorState title="加载扮演预设失败" error={preset.error} onRetry={() => { void preset.refetch(); }} />;
	if (!draft) return <Group justify="center" p="xl"><Loader size="sm" /><Text>正在载入病例…</Text></Group>;

	// 旧评分、沟通目标与进展仍消费的引用不在这个简表中改写；避免删资料后留下坏引用。
	const base = objectData(original.current);
	const retainedRules = JSON.stringify({ rubric: base.rubric, progression: base.progression, must_notice: objectData(base.objectives).must_notice });
	const usedByRules = (id: string) => retainedRules.includes(JSON.stringify(id));
	const textarea = (key: keyof CaseDraft, label: string, description?: string, minRows = 3) => (
		<Textarea label={label} description={description} value={String(draft[key])} onChange={(event) => change(key, event.currentTarget.value)} autosize minRows={minRows} maxRows={12} />
	);
	return (
		<Box maw={900} mx="auto">
			<Button variant="subtle" leftSection={<IconChevronLeft size={16} />} onClick={() => { void leave(); }} disabled={saving} mb="md">返回病例库</Button>
			<Group justify="space-between" mb="lg" gap="sm">
				<div><Title order={1} size="xl">{meta.id == null ? "新建病例" : "编辑病例"}</Title><Text size="sm" c="dimmed">写清患者是谁、学生知道什么，以及需要时能得到什么。</Text></div>
				<CaseStatusBadge status={meta.status} revisionNo={meta.revision} />
			</Group>
			{archived && <Alert color="gray" mb="md">该病例已归档，内容已冻结、不能再编辑。</Alert>}
			<form onSubmit={(event) => { event.preventDefault(); void save(false); }}>
				<fieldset disabled={archived || saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
					<Stack gap="lg">
						<Paper withBorder p="md"><Stack gap="sm">
							<Title order={2} size="md">基本信息</Title>
							<TextInput label="病例名称" withAsterisk maxLength={100} value={draft.name} onChange={(event) => change("name", event.currentTarget.value)} placeholder="例：一次术后床旁访谈" />
							<TextInput label="病例库简介" value={draft.description} onChange={(event) => change("description", event.currentTarget.value)} />
							<SimpleGrid cols={{ base: 1, sm: 2 }}>
								<NativeSelect label="难度标记" description="用于病例选择，不会自动改变患者行为。" data={[{ value: "1", label: "入门" }, { value: "2", label: "进阶" }, { value: "3", label: "挑战" }]} value={draft.difficulty} onChange={(event) => change("difficulty", event.currentTarget.value)} />
								<NumberInput label="训练时限（分钟）" min={30} max={180} step={5} allowDecimal={false} value={draft.timeLimit} onChange={(value) => change("timeLimit", Number(value) || 30)} />
							</SimpleGrid>
							<Text size="xs" c="dimmed">训练类型：{draft.workflow === "clinical_reasoning" ? "证据驱动训练" : "病史采集（既有病例）"}。两种类型使用同一会话界面，检查与评分仍按各自病例声明执行。</Text>
						</Stack></Paper>

						<Paper withBorder p="md"><Stack gap="sm">
							<Title order={2} size="md">学生开场简报</Title>
							{draft.workflow === "clinical_reasoning" ? <>
								<TextInput label="所在场景" value={draft.setting} onChange={(event) => change("setting", event.currentTarget.value)} placeholder="例：普通外科病房，晨间巡视" maxLength={200} />
								{textarea("summary", "开场已知情况", "会直接展示给学生，只写开始时应当知道的事实。")}
								{textarea("learnerBrief", "给学生的任务", "说明这次练习要做什么，避免直接列出标准答案。", 2)}
							</> : <Text size="sm" c="dimmed">该病例沿用主诉和患者开场白作为开场内容。已有查体结果与评分声明保留，不自动转换训练类型。</Text>}
							{textarea("chiefComplaint", "主诉", undefined, 2)}
							{textarea("openingLine", "患者开场白", "患者进入会话时说的第一句话。", 2)}
						</Stack></Paper>

						<Paper withBorder p="md"><Stack gap="sm">
							<Title order={2} size="md">患者自己的背景</Title>
							<Text size="sm" c="dimmed">这些资料供患者扮演使用，不会整段展示给学生。</Text>
							<SimpleGrid cols={{ base: 1, sm: 3 }}>
								<TextInput label="患者姓名（可选）" value={draft.patientName} onChange={(event) => change("patientName", event.currentTarget.value)} maxLength={20} />
								<NumberInput label="年龄" min={0} max={150} allowDecimal={false} value={draft.patientAge} onChange={(value) => change("patientAge", Number(value) || 0)} />
								<NativeSelect label="性别" value={draft.patientGender} onChange={(event) => change("patientGender", event.currentTarget.value)} data={[{ value: "", label: "请选择" }, "男", "女"]} />
							</SimpleGrid>
							{textarea("presentIllness", "这次生病的经过", "从患者视角写症状、时间经过和已经发生的事。")}
							{textarea("background", "经历、生活与顾虑", "例如工作安排、家庭处境、以前就医的经历，以及不愿马上说出的顾虑。")}
							{textarea("personality", "性格与说话习惯", "用自然语言描述，避免给情绪打分。", 2)}
							<details><summary style={{ cursor: "pointer" }}>补充既往健康资料</summary><Stack gap="sm" mt="sm">
								{textarea("pastHistory", "既往病史", undefined, 2)}{textarea("medicationHistory", "用药情况", undefined, 2)}
								{textarea("allergyHistory", "过敏情况", undefined, 2)}{textarea("familyHistory", "家族健康情况", undefined, 2)}
								{textarea("socialHistory", "生活习惯", undefined, 2)}{textarea("communicationStyle", "其他沟通背景", undefined, 2)}
							</Stack></details>
						</Stack></Paper>

						<Paper withBorder p="md"><Stack gap="sm">
							<Group justify="space-between"><Title order={2} size="md">患者扮演预设</Title><Button variant="subtle" size="xs" type="button" onClick={() => { if (preset.data) { change("instructions", preset.data.instructions ?? ""); change("thinkingLevel", preset.data.thinking_level ?? "off"); } }}>恢复默认预设</Button></Group>
							{textarea("instructions", "扮演指令", "控制回答方式与信息披露节奏；病例事实请写在上面的背景中。", 6)}
							<NativeSelect label="模型思考力度" description="是否生效取决于所选模型；默认关闭。" value={draft.thinkingLevel} onChange={(event) => change("thinkingLevel", event.currentTarget.value as ThinkingLevel)} data={[{ value: "off", label: "关闭" }, { value: "low", label: "低" }, { value: "medium", label: "中" }, { value: "high", label: "高" }]} />
						</Stack></Paper>

						{draft.workflow === "clinical_reasoning" && <Paper withBorder p="md"><Stack gap="md">
							<Title order={2} size="md">按需观察与行动</Title>
							<Text size="sm" c="dimmed">纯对话病例可以留空。只添加学生在这次练习中确实能获取的资料或完成的行动。</Text>
							{draft.findings.map((item, index) => <Stack key={item.id} gap="xs" pb="sm" style={{ borderBottom: "1px solid var(--mantine-color-default-border)" }}>
								<Group justify="space-between"><Text fw={500} size="sm">资料 {index + 1}</Text><Button type="button" size="xs" variant="subtle" color="red" leftSection={<IconTrash size={13} />} disabled={usedByRules(item.id)} onClick={() => { change("findings", draft.findings.filter((finding) => finding.id !== item.id)); change("actions", draft.actions.map((action) => ({ ...action, requires: action.requires.filter((id) => id !== item.id) }))); }}>删除资料 {index + 1}</Button></Group>
								{usedByRules(item.id) && <Text size="xs" c="dimmed">既有评分或进展引用了这条资料，可编辑内容，不能单独删除。</Text>}
								<TextInput label={`资料 ${index + 1} 名称或结果`} value={item.label} onChange={(event) => change("findings", draft.findings.map((finding) => finding.id === item.id ? { ...finding, label: event.currentTarget.value } : finding))} maxLength={300} />
								<Textarea label={`资料 ${index + 1} 详细内容`} value={item.note} onChange={(event) => change("findings", draft.findings.map((finding) => finding.id === item.id ? { ...finding, note: event.currentTarget.value } : finding))} autosize minRows={2} />
								<SimpleGrid cols={{ base: 1, sm: 2 }}>
									<NativeSelect label={`资料 ${index + 1} 类型`} value={item.kind} data={findingsKinds} onChange={(event) => change("findings", draft.findings.map((finding) => finding.id === item.id ? { ...finding, kind: event.currentTarget.value } : finding))} />
									<NativeSelect label={`资料 ${index + 1} 获取方式`} value={item.access} data={[{ value: "initial", label: "开场可见" }, { value: "inquiry", label: "向患者询问" }, { value: "exam", label: "执行检查或调阅" }]} onChange={(event) => change("findings", draft.findings.map((finding) => finding.id === item.id ? { ...finding, access: event.currentTarget.value as "initial" | "inquiry" | "exam" } : finding))} />
								</SimpleGrid>
								{item.access !== "initial" && <TextInput label={item.access === "inquiry" ? `资料 ${index + 1} 询问话题` : `资料 ${index + 1} 操作名称`} description={item.access === "inquiry" ? "例如：是否担心检查。患者在适当的对话中披露。" : "学生可见的操作名，例如：测量血氧；不要把检查结果写在操作名中。"} value={item.entry} onChange={(event) => change("findings", draft.findings.map((finding) => finding.id === item.id ? { ...finding, entry: event.currentTarget.value } : finding))} />}
							</Stack>)}
							<Button type="button" variant="light" leftSection={<IconPlus size={14} />} onClick={() => change("findings", [...draft.findings, { id: `f.${crypto.randomUUID()}`, label: "", note: "", kind: "observation", access: "exam", entry: "" }])}>添加可获取资料</Button>
							{draft.actions.map((item, index) => <Stack key={item.id} gap="xs" pb="sm" style={{ borderBottom: "1px solid var(--mantine-color-default-border)" }}>
								<Group justify="space-between"><Text fw={500} size="sm">行动 {index + 1}</Text><Button type="button" size="xs" variant="subtle" color="red" disabled={usedByRules(item.id)} onClick={() => change("actions", draft.actions.filter((action) => action.id !== item.id))}>删除行动 {index + 1}</Button></Group>
								{usedByRules(item.id) && <Text size="xs" c="dimmed">既有评分或进展引用了这项行动，可编辑内容，不能单独删除。</Text>}
								<TextInput label={`行动 ${index + 1} 名称`} value={item.label} onChange={(event) => change("actions", draft.actions.map((action) => action.id === item.id ? { ...action, label: event.currentTarget.value } : action))} maxLength={300} />
								<TextInput label={`行动 ${index + 1} 执行内容`} description="记录学生实际做了什么，不会自动宣称患者病情改善。" value={item.action} onChange={(event) => change("actions", draft.actions.map((action) => action.id === item.id ? { ...action, action: event.currentTarget.value } : action))} maxLength={300} />
								<MultiSelect label={`行动 ${index + 1} 前置资料（可选）`} data={draft.findings.filter((finding) => finding.label.trim()).map((finding) => ({ value: finding.id, label: finding.label }))} value={item.requires} onChange={(value) => change("actions", draft.actions.map((action) => action.id === item.id ? { ...action, requires: value } : action))} />
							</Stack>)}
							<Button type="button" variant="light" leftSection={<IconPlus size={14} />} onClick={() => change("actions", [...draft.actions, { id: `a.${crypto.randomUUID()}`, label: "", action: "", requires: [] }])}>添加可执行行动</Button>
							<Text size="xs" c="dimmed">{Array.isArray(objectData(base.rubric).anchors) && (objectData(base.rubric).anchors as unknown[]).length > 0 ? "保留该病例已有评分规则。" : "本病例未配置评分标准，完成后保留会话与行动记录，不生成分数。"}</Text>
						</Stack></Paper>}
					</Stack>
				</fieldset>
				{error && <Alert color="red" mt="md" role="alert">{error}</Alert>}
				{report && <Box mt="md"><CaseValidationReportView report={report} /></Box>}
				<Group justify="space-between" mt="lg" pb="xl">
					<Text size="xs" c="dimmed">{dirty ? "有未保存的修改" : meta.id ? "内容已保存" : "尚未保存"}</Text>
					<Group gap="sm"><Button type="submit" variant={published ? "filled" : "default"} disabled={archived || saving}>{saving ? "保存中…" : published ? "保存为新版本" : "保存草稿"}</Button>{!published && <Button type="button" onClick={() => { void save(true); }} disabled={archived || saving}>保存并发布</Button>}</Group>
				</Group>
			</form>
		</Box>
	);
}
