import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeRecord } from "@/__tests__/fixtures/record";
import { act, cleanup, render, screen, waitFor, within } from "@/__tests__/render";
import type { ClinicalJudgmentState } from "@/api/clinical-reasoning";
import { queryKeys } from "@/api/query-keys";
import { getRecordDetail } from "@/api/training";
import ClinicalReasoningScene from "@/components/training/scenes/ClinicalReasoningScene";
import { TrainingDataProvider } from "@/engine/TrainingDataContext";

const mocks = vi.hoisted(() => ({ load: vi.fn(), command: vi.fn(), send: vi.fn(), record: vi.fn(), end: vi.fn() }));
vi.mock("@/api/clinical-reasoning", async (importOriginal) => ({
	...await importOriginal<typeof import("@/api/clinical-reasoning")>(),
	loadClinicalJudgment: mocks.load, callClinicalJudgment: mocks.command, sendClinicalMessage: mocks.send,
}));
vi.mock("@/api/training", async (importOriginal) => ({
	...await importOriginal<typeof import("@/api/training")>(),
	getRecordDetail: mocks.record, endTraining: mocks.end,
}));

let state: ClinicalJudgmentState;
let record: ReturnType<typeof makeRecord>;
const clients: QueryClient[] = [];
const at = (seconds: number) => `2026-12-02T06:00:${String(seconds).padStart(2, "0")}Z`;

function response() {
	return { response: { ok: true, revision: state.revision }, state: structuredClone(state) };
}

beforeEach(() => {
	vi.clearAllMocks();
	state = {
		scenario: { title: "床旁访谈", setting: "普通病房", summary: "患者希望了解接下来的护理安排。", learner_brief: "先了解患者的感受，再选择评估与行动。" },
		evidence: [
			{ finding_id: "initial", label: "患者在床旁等候", note: "", kind: "observation", source: "initial" },
			{ finding_id: "history", label: "患者的担忧", note: "担心检查会影响休息。", kind: "history", source: "patient", message_id: 2 },
		],
		available_findings: [{ finding_id: "spo2", label: "测量血氧", action: "床旁检查" }],
		objectives: {
			notice_count: 0, notice_total: 2, must_communicate: [],
			must_act: [{ id: "report", label: "记录并报告观察结果", action: "记录并报告", completed: false, available: false, missing_findings: ["血氧"] }],
		}, revision: 0,
	};
	record = makeRecord({
		remaining_seconds: 600,
		messages: [
			{ id: 1, role: "student", content: "你有什么顾虑？", created_at: at(1) },
			{ id: 2, role: "patient", content: "我担心检查会打断休息。", created_at: at(3) },
		], clinical_events: [],
	});
	mocks.load.mockImplementation(async () => response());
	mocks.record.mockImplementation(async () => ({ data: structuredClone(record) }));
	mocks.command.mockImplementation(async (_id, cmd, params) => {
		if (cmd === "clinical_judgment.observe") {
			state = { ...state, revision: 1, available_findings: [], evidence: [...state.evidence,
				{ finding_id: params.finding_id, label: "血氧饱和度", note: "92%", kind: "vital_sign", source: "observed" },
			], objectives: { ...state.objectives, must_act: [{ ...state.objectives.must_act[0], available: true }] } };
			record = { ...record, clinical_events: [...(record.clinical_events ?? []), { id: 10, kind: "observe", target_id: params.finding_id, label: "测量血氧", created_at: at(4) }] };
		} else {
			state = { ...state, revision: 2, objectives: { ...state.objectives, must_act: [{ ...state.objectives.must_act[0], completed: true }] } };
			record = { ...record, clinical_events: [...(record.clinical_events ?? []), { id: 11, kind: "act", target_id: params.objective_id, label: "记录并报告", created_at: at(5) }] };
		}
		const result = response();
		// 真实写指令先生成 state 再 bump revision，快照游标比响应游标少一。
		result.state.revision -= 1;
		return result;
	});
});
afterEach(() => {
	cleanup();
	for (const client of clients.splice(0)) client.clear();
});

function Session() {
	const { data } = useQuery({ queryKey: queryKeys.training.detail("1"), queryFn: () => getRecordDetail(1).then((result) => result.data) });
	if (!data) return null;
	return <TrainingDataProvider value={data}><ClinicalReasoningScene recordId="1" /></TrainingDataProvider>;
}

function renderSession() {
	const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
	clients.push(client);
	return render(<QueryClientProvider client={client}><MemoryRouter><Session /></MemoryRouter></QueryClientProvider>);
}

async function choose(value: string) {
	const user = userEvent.setup();
	const summary = await screen.findByText("检查与行动");
	if (!summary.closest("details")?.open) await user.click(summary);
	await user.selectOptions(screen.getByLabelText("选择一项操作"), value);
	await user.click(screen.getByRole("button", { name: "执行" }));
}

const entryKeys = () => Array.from(screen.getByRole("log").querySelectorAll("[data-entry-key]"), (item) => item.getAttribute("data-entry-key"));

describe("临床训练会话流", () => {
	it("初始资料在简报中，患者披露证据紧贴对应原话", async () => {
		renderSession();
		const quote = await screen.findByText("我担心检查会打断休息。");
		const message = quote.closest("article")!;
		expect(within(message).getByText("患者的担忧")).toBeInTheDocument();
		expect(within(screen.getByRole("region", { name: "开场简报" })).getByText("患者在床旁等候")).toBeInTheDocument();
		expect(screen.queryByText(/关键线索|待传达|判断刻度/)).not.toBeInTheDocument();
	});

	it("点击检查与行动后，真实回执和结果进入会话流", async () => {
		renderSession();
		await userEvent.click(await screen.findByText("检查与行动"));
		expect(screen.getByRole("option", { name: "测量血氧" })).toBeInTheDocument();
		expect(screen.queryByRole("option", { name: "床旁检查" })).not.toBeInTheDocument();
		await choose("observe:spo2");
		await waitFor(() => expect(screen.getByText("92%").closest("article")).toHaveAttribute("data-entry-key", "action:10"));
		expect(within(screen.getByText("92%").closest("article")!).getByText("测量血氧")).toBeInTheDocument();
		await choose("act:report");
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "action:10", "action:11"]));
		expect(within(screen.getByRole("log")).getByText(/已执行/)).toBeInTheDocument();
		expect(screen.queryByText(/病情改善|症状缓解/)).not.toBeInTheDocument();
	});

	it("重新进入后仍按服务端时间（含微秒）重建消息和动作的顺序", async () => {
		record.messages[0].created_at = "2026-12-02T06:00:01.000100Z";
		record.clinical_events = [
			{ id: 11, kind: "act", target_id: "report", label: "记录并报告", created_at: at(4) },
			{ id: 10, kind: "observe", target_id: "spo2", label: "测量血氧", created_at: "2026-12-02T06:00:01.000900Z" },
		];
		const first = renderSession();
		await screen.findByRole("log");
		const expected = ["message:1", "action:10", "message:2", "action:11"];
		expect(entryKeys()).toEqual(expected);
		first.unmount();
		renderSession();
		await screen.findByRole("log");
		expect(entryKeys()).toEqual(expected);
	});

	it("失败不显示成功回执，重试沿用同一个幂等键", async () => {
		mocks.command.mockRejectedValueOnce(new Error("检查请求失败"));
		renderSession();
		await choose("observe:spo2");
		await screen.findByText(/操作结果未确认/);
		expect(entryKeys()).toEqual(["message:1", "message:2"]);
		expect(screen.queryByText("92%")).not.toBeInTheDocument();
		const idemKey = mocks.command.mock.calls[0][3];
		await userEvent.click(screen.getByRole("button", { name: "重试这一步" }));
		await waitFor(() => expect(entryKeys()).toContain("action:10"));
		expect(mocks.command.mock.calls[1][3]).toBe(idemKey);
	});

	it("服务器已执行但响应丢失时，旧幂等回放后重读当前资料", async () => {
		const applyCommand = mocks.command.getMockImplementation()!;
		let replay!: ReturnType<typeof response>;
		mocks.command.mockImplementationOnce(async (...args) => {
			replay = await applyCommand(...args);
			throw new Error("连接中断");
		}).mockRejectedValueOnce({ response: { status: 409, data: { detail: { current_revision: 1 } } } })
			.mockImplementationOnce(async () => replay);
		renderSession();
		await choose("observe:spo2");
		await screen.findByText(/操作结果未确认/);
		await userEvent.click(screen.getByRole("button", { name: "重试这一步" }));
		await waitFor(() => expect(screen.getByText("92%").closest("article")).toHaveAttribute("data-entry-key", "action:10"));
		expect(new Set(mocks.command.mock.calls.map((call) => call[3])).size).toBe(1);
		expect(mocks.command).toHaveBeenCalledTimes(3);
		expect(screen.queryByRole("option", { name: "测量血氧" })).not.toBeInTheDocument();
	});

	it("无来源的旧资料明确单列，不放入虚构的发生顺序", async () => {
		state.evidence.push({ finding_id: "legacy", label: "既有检查记录", note: "旧记录没有来源时间。", kind: "exam", source: "observed" });
		state.objectives.must_act[0].completed = true;
		renderSession();
		const section = await screen.findByRole("region", { name: "已获取资料" });
		expect(within(section).getByText("既有检查记录")).toBeInTheDocument();
		expect(within(section).getByText(/记录并报告观察结果 · 已记录/)).toBeInTheDocument();
		expect(entryKeys()).toEqual(["message:1", "message:2"]);
	});

	it("成功发送后按服务端ID去重，本地回声不重复显示", async () => {
		mocks.send.mockImplementation(async () => {
			record = { ...record, messages: [...record.messages,
				{ id: 3, role: "student", content: "我先说明一下。", created_at: at(4) },
				{ id: 4, role: "patient", content: "好，我听着。", created_at: at(5) },
			] };
			return { role: "patient", content: "好，我听着。", operation: { student_message_id: 3, patient_message_id: 4 } };
		});
		renderSession();
		const input = await screen.findByLabelText("对患者说的话");
		await userEvent.type(input, "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(screen.getAllByText("好，我听着。")).toHaveLength(1);
	});

	it("迟到的对话刷新不能清掉新检查的证据或倒退下一步版本", async () => {
		const oldSnapshot = response();
		let finishRefresh!: (value: ReturnType<typeof response>) => void;
		mocks.load.mockResolvedValueOnce(response()).mockImplementationOnce(() => new Promise((resolve) => { finishRefresh = resolve; }));
		mocks.send.mockResolvedValueOnce({ role: "patient", content: "好，我听着。", operation: { student_message_id: 3, patient_message_id: 4 } });
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await waitFor(() => expect(mocks.load).toHaveBeenCalledTimes(2));
		await choose("observe:spo2");
		await waitFor(() => expect(screen.getByText("92%").closest("article")).toHaveAttribute("data-entry-key", "action:10"));
		await act(async () => { finishRefresh(oldSnapshot); });
		expect(screen.getByText("92%")).toBeInTheDocument();
		expect(screen.queryByRole("option", { name: "测量血氧" })).not.toBeInTheDocument();
		await choose("act:report");
		expect(mocks.command.mock.calls[1][4]).toBe(1);
	});

	it.each(["患者回复", "检查"])("%s未完成时不能交卷", async (pending) => {
		if (pending === "患者回复") mocks.send.mockImplementationOnce(() => new Promise(() => {}));
		else mocks.command.mockImplementationOnce(() => new Promise(() => {}));
		renderSession();
		if (pending === "患者回复") {
			await userEvent.type(await screen.findByLabelText("对患者说的话"), "你现在感觉怎么样？");
			await userEvent.click(screen.getByRole("button", { name: "发送" }));
			await screen.findByText("患者正在回应…");
		} else {
			await choose("observe:spo2");
			await screen.findByText("正在执行操作，等待结果…");
		}
		expect(screen.getByRole("button", { name: "结束训练" })).toBeDisabled();
		expect(mocks.end).not.toHaveBeenCalled();
	});

	it("交卷确认和提交期间锁住发送、检查和行动，取消确认可继续", async () => {
		mocks.end.mockImplementation(() => new Promise(() => {}));
		renderSession();
		await userEvent.click(await screen.findByText("检查与行动"));
		await userEvent.selectOptions(screen.getByLabelText("选择一项操作"), "observe:spo2");
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		expect(screen.getByRole("button", { name: "执行", hidden: true })).toBeDisabled();
		await userEvent.click(await screen.findByRole("button", { name: "继续训练" }));
		expect(screen.getByLabelText("对患者说的话")).toBeEnabled();
		expect(screen.getByRole("button", { name: "执行" })).toBeEnabled();
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		await userEvent.click(await screen.findByRole("button", { name: "交卷并查看结果" }));
		await waitFor(() => expect(mocks.end).toHaveBeenCalled());
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		expect(screen.getByRole("button", { name: "执行" })).toBeDisabled();
	});
});
