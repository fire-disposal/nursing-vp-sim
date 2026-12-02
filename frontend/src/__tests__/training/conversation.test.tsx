import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render, screen, waitFor, within } from "@/__tests__/render";
import { makeRecord } from "@/__tests__/fixtures/record";
import { getRecordDetail } from "@/api/training";
import { queryKeys } from "@/api/query-keys";
import { TrainingDataProvider } from "@/engine/TrainingDataContext";
import ConversationScene from "@/components/training/scenes/ConversationScene";

const mocks = vi.hoisted(() => ({ command: vi.fn(), send: vi.fn(), record: vi.fn(), end: vi.fn() }));
vi.mock("@/api/chat", () => ({ sendTrainingMessage: mocks.send }));
vi.mock("@/api/training", async (importOriginal) => ({
	...await importOriginal<typeof import("@/api/training")>(),
	postToolCommand: mocks.command, getRecordDetail: mocks.record, endTraining: mocks.end,
}));

let record: ReturnType<typeof makeRecord>;
const clients: QueryClient[] = [];
const at = (seconds: number) => `2026-12-02T06:00:${String(seconds).padStart(2, "0")}Z`;

beforeEach(() => {
	vi.resetAllMocks();
	record = makeRecord({
		remaining_seconds: 600,
		conversation: {
			scenario: { title: "床旁访谈", setting: "普通病房", summary: "患者希望了解接下来的护理安排。", learner_brief: "先了解患者的感受，再选择评估与行动。" },
			evidence: [
				{ finding_id: "initial", label: "患者在床旁等候", note: "", kind: "observation", source: "initial" },
				{ finding_id: "history", label: "患者的担忧", note: "担心检查会影响休息。", kind: "history", source: "patient", message_id: 2 },
			],
			actions: [{ id: "observe:spo2", label: "测量血氧", kind: "observe", command: "clinical_judgment.observe", params: { finding_id: "spo2" } }],
			revision: 0,
		},
		messages: [
			{ id: 1, role: "student", content: "你有什么顾虑？", created_at: at(1) },
			{ id: 2, role: "patient", content: "我担心检查会打断休息。", created_at: at(3) },
		], conversation_events: [],
	});
	mocks.record.mockImplementation(async () => ({ data: structuredClone(record) }));
	mocks.command.mockImplementation(async (_id, request) => {
		const previous = record.conversation!;
		if (request.cmd.endsWith("observe") || request.cmd.endsWith("measure")) {
			record = { ...record, conversation: {
				...previous, revision: 1,
				evidence: [...(previous.evidence ?? []), { finding_id: "spo2", label: "血氧饱和度", note: "92%", kind: "vital_sign", source: "observed" }],
				actions: [{ id: "act:report", label: "记录并报告观察结果", kind: "act", command: "clinical_judgment.act", params: { objective_id: "report" } }],
			}, conversation_events: [...(record.conversation_events ?? []), { id: 10, kind: "observe", target_id: "spo2", label: "测量血氧", created_at: at(4) }] };
		} else {
			record = { ...record, conversation: { ...previous, revision: 2, actions: [] },
				conversation_events: [...(record.conversation_events ?? []), { id: 11, kind: "act", target_id: "report", label: "记录并报告", created_at: at(5) }] };
		}
		// 响应不应成为第二份会话状态；UI 必须等详情刷新。
		return { ok: true, revision: record.conversation!.revision, error: "", data: { state: { evidence: [{ label: "不应采用的响应快照" }] } } };
	});
});
afterEach(() => {
	cleanup();
	for (const client of clients.splice(0)) client.clear();
});

function Session() {
	const { data } = useQuery({ queryKey: queryKeys.training.detail("1"), queryFn: () => getRecordDetail(1).then((result) => result.data) });
	if (!data) return null;
	return <TrainingDataProvider value={data}><ConversationScene recordId="1" /></TrainingDataProvider>;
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

function appendReply() {
	record = { ...record, messages: [...record.messages,
		{ id: 3, role: "student", content: "我先说明一下。", created_at: at(4) },
		{ id: 4, role: "patient", content: "好，我听着。", created_at: at(5) },
	] };
	return { role: "patient", content: "好，我听着。", operation: { student_message_id: 3, patient_message_id: 4 } };
}

describe("共享训练会话", () => {
	it("初始资料在简报中，患者披露证据紧贴对应原话", async () => {
		renderSession();
		const quote = await screen.findByText("我担心检查会打断休息。");
		expect(within(quote.closest("article")!).getByText("患者的担忧")).toBeInTheDocument();
		expect(within(screen.getByRole("region", { name: "开场简报" })).getByText("患者在床旁等候")).toBeInTheDocument();
		expect(screen.queryByText(/关键线索|待传达|判断刻度/)).not.toBeInTheDocument();
	});

	it.each(["clinical_judgment.observe", "physical_exam.measure"])("%s 使用同一入口并将已保存结果放回会话", async (command) => {
		const params: Record<string, string> = command.endsWith("measure") ? { op_type: "spo2" } : { finding_id: "spo2" };
		record.conversation!.actions![0] = { ...record.conversation!.actions![0], command, params };
		renderSession();
		await choose("observe:spo2");
		expect(mocks.command).toHaveBeenCalledWith("1", expect.objectContaining({ cmd: command, params, revision: 0 }));
		await waitFor(() => expect(screen.getByText("92%").closest("article")).toHaveAttribute("data-entry-key", "action:10"));
		expect(screen.queryByText("不应采用的响应快照")).not.toBeInTheDocument();
	});

	it("旧病例查体回执直接承载已保存结果，不需要第二份证据或查体面板", async () => {
		record.conversation!.actions = [{ id: "exam:temperature", label: "测量体温", kind: "observe", command: "physical_exam.measure", params: { op_type: "temperature" } }];
		mocks.command.mockImplementationOnce(async () => {
			record = { ...record, conversation: { ...record.conversation!, revision: 1 }, conversation_events: [{ id: 10, kind: "observe", target_id: "temperature", label: "体温：38.5-39.2℃", created_at: at(4) }] };
			return { ok: true, revision: 1, error: "", data: {} };
		});
		renderSession();
		await choose("exam:temperature");
		expect((await screen.findByText("体温：38.5-39.2℃")).closest("article")).toHaveAttribute("data-entry-key", "action:10");
		expect(screen.queryByText(/正常范围|异常提示/)).not.toBeInTheDocument();
	});

	it("行动只记录已执行，不臆造病情改善", async () => {
		renderSession();
		await choose("observe:spo2");
		await screen.findByText("92%");
		await choose("act:report");
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "action:10", "action:11"]));
		expect(within(screen.getByRole("log")).getByText(/已执行/)).toBeInTheDocument();
		expect(screen.queryByText(/病情改善|症状缓解/)).not.toBeInTheDocument();
	});

	it("刷新后按服务端时间（含微秒）重建消息和动作顺序", async () => {
		record.messages[0].created_at = "2026-12-02T06:00:01.000100Z";
		record.conversation_events = [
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

	it("失败没有成功回执，重试使用同一个幂等键", async () => {
		mocks.command.mockRejectedValueOnce(new Error("检查请求失败"));
		renderSession();
		await choose("observe:spo2");
		await screen.findByText(/操作结果未确认/);
		expect(entryKeys()).toEqual(["message:1", "message:2"]);
		expect(screen.queryByText("92%")).not.toBeInTheDocument();
		const key = mocks.command.mock.calls[0][1].idem_key;
		await userEvent.click(screen.getByRole("button", { name: "重试这一步" }));
		await waitFor(() => expect(entryKeys()).toContain("action:10"));
		expect(mocks.command.mock.calls[1][1].idem_key).toBe(key);
	});

	it("响应丢失后经过409与旧幂等回放，仍取详情中的当前资料", async () => {
		const applyCommand = mocks.command.getMockImplementation()!;
		let replay: unknown;
		mocks.command.mockImplementationOnce(async (...args) => { replay = await applyCommand(...args); throw new Error("连接中断"); })
			.mockRejectedValueOnce({ response: { status: 409, data: { detail: { current_revision: 1 } } } })
			.mockImplementationOnce(async () => replay);
		renderSession();
		await choose("observe:spo2");
		await screen.findByText(/操作结果未确认/);
		await userEvent.click(screen.getByRole("button", { name: "重试这一步" }));
		await waitFor(() => expect(screen.getByText("92%").closest("article")).toHaveAttribute("data-entry-key", "action:10"));
		expect(new Set(mocks.command.mock.calls.map((call) => call[1].idem_key)).size).toBe(1);
		expect(mocks.command.mock.calls[2][1].revision).toBe(1);
	});

	it("没有来源时间的旧资料单列，不虚构顺序", async () => {
		record.conversation!.evidence!.push({ finding_id: "legacy", label: "既有检查记录", note: "旧记录没有来源时间。", kind: "exam", source: "observed" });
		renderSession();
		const section = await screen.findByRole("region", { name: "已获取资料" });
		expect(within(section).getByText("既有检查记录")).toBeInTheDocument();
		expect(entryKeys()).toEqual(["message:1", "message:2"]);
	});

	it("发送成功后按服务端ID去重，本地回声不重复", async () => {
		mocks.send.mockImplementation(async () => appendReply());
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(screen.getAllByText("好，我听着。")).toHaveLength(1);
	});

	it("结果未知后仍在生成的409继续使用同一消息键，不重复本地发言", async () => {
		mocks.send.mockRejectedValueOnce(new Error("响应中断"))
			.mockRejectedValueOnce({ response: { status: 409, data: { detail: { status: "pending", student_message_id: 3, code: "chat.turn_in_progress" } } } })
			.mockImplementationOnce(async () => appendReply());
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await userEvent.click(await screen.findByRole("button", { name: "重试发送" }));
		await waitFor(() => expect(mocks.send).toHaveBeenCalledTimes(2));
		await userEvent.click(await screen.findByRole("button", { name: "重试发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(new Set(mocks.send.mock.calls.map((call) => call[2])).size).toBe(1);
		expect(screen.getAllByText("我先说明一下。")).toHaveLength(1);
	});

	it("网关503未说明回合失败时使用同一请求键取回已保存回复", async () => {
		let reply: ReturnType<typeof appendReply>;
		mocks.send.mockImplementationOnce(async () => {
			reply = appendReply();
			throw { response: { status: 503, data: "upstream unavailable" } };
		}).mockImplementationOnce(async () => reply);
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await screen.findByRole("button", { name: "重试发送" });
		await userEvent.type(screen.getByLabelText("对患者说的话"), "下一条先写在这里");
		expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
		await userEvent.click(screen.getByRole("button", { name: "重试发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(mocks.send.mock.calls[0][2]).toBe(mocks.send.mock.calls[1][2]);
		expect(screen.getAllByText("我先说明一下。")).toHaveLength(1);
	});

	it.each([503, 409])("%s确认失败的回合保留已保存发言，重试使用新回合键", async (status) => {
		mocks.send.mockImplementationOnce(async () => {
			record = { ...record, messages: [...record.messages, { id: 3, role: "student", content: "我先说明一下。", created_at: at(4) }] };
			throw { response: { status, data: { detail: { status: "failed", student_message_id: 3, code: "chat.turn_failed" } } } };
		}).mockImplementationOnce(async () => {
			record = { ...record, messages: [...record.messages,
				{ id: 4, role: "student", content: "我先说明一下。", created_at: at(5) },
				{ id: 5, role: "patient", content: "好，我听着。", created_at: at(6) },
			] };
			return { role: "patient", content: "好，我听着。", operation: { student_message_id: 4, patient_message_id: 5 } };
		});
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await userEvent.click(await screen.findByRole("button", { name: "重试发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4", "message:5"]));
		expect(mocks.send.mock.calls[0][2]).not.toBe(mocks.send.mock.calls[1][2]);
	});

	it("明确拒绝后改写发送会移除未保存的本地回声", async () => {
		mocks.send.mockRejectedValueOnce({ response: { status: 400, data: { detail: "问题内容不合法" } } })
			.mockImplementationOnce(async () => appendReply());
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "未被保存的原问题");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await screen.findByRole("button", { name: "重试发送" });
		await userEvent.type(screen.getByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(screen.queryByText("未被保存的原问题")).not.toBeInTheDocument();
	});

	it("工具成功后等待详情刷新，期间锁定操作和交卷", async () => {
		let finishRefresh!: (value: { data: typeof record }) => void;
		mocks.record.mockResolvedValueOnce({ data: structuredClone(record) })
			.mockImplementationOnce(() => new Promise((resolve) => { finishRefresh = resolve; }));
		renderSession();
		await choose("observe:spo2");
		await waitFor(() => expect(mocks.record).toHaveBeenCalledTimes(2));
		expect(screen.queryByText("92%")).not.toBeInTheDocument();
		expect(screen.getByRole("button", { name: "结束训练" })).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		await act(async () => { finishRefresh({ data: structuredClone(record) }); });
		await screen.findByText("92%");
		expect(screen.getByRole("button", { name: "结束训练" })).toBeEnabled();
	});

	it("已成功发送后的刷新失败不会谎称发送失败或重发患者回合", async () => {
		mocks.send.mockImplementation(async () => appendReply());
		mocks.record.mockResolvedValueOnce({ data: structuredClone(record) }).mockRejectedValueOnce(new Error("刷新失败"));
		renderSession();
		await userEvent.type(await screen.findByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await screen.findByText(/资料刷新失败/);
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.queryByRole("button", { name: "重试发送" })).not.toBeInTheDocument();
		await userEvent.click(screen.getByRole("button", { name: "重新加载" }));
		await waitFor(() => expect(entryKeys()).toEqual(["message:1", "message:2", "message:3", "message:4"]));
		expect(mocks.send).toHaveBeenCalledTimes(1);
	});

	it("未知患者回合阻止检查与交卷，计时到期仍可确认原请求解除阻塞", async () => {
		mocks.send.mockRejectedValueOnce(new Error("回复结果未知"))
			.mockRejectedValueOnce({ response: { status: 409, data: { detail: "训练已超时，无法继续对话" } } });
		renderSession();
		await userEvent.click(await screen.findByText("检查与行动"));
		await userEvent.selectOptions(screen.getByLabelText("选择一项操作"), "observe:spo2");
		await userEvent.type(screen.getByLabelText("对患者说的话"), "我先说明一下。");
		await userEvent.click(screen.getByRole("button", { name: "发送" }));
		await screen.findByRole("button", { name: "重试发送" });
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		expect(screen.getByRole("button", { name: "执行" })).toBeDisabled();
		expect(screen.getByRole("button", { name: "结束训练" })).toBeDisabled();
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		expect(mocks.end).not.toHaveBeenCalled();
		expect(mocks.command).not.toHaveBeenCalled();
		// 同步到已到期的服务端计时；新发言仍锁住，但确认旧请求不能被一起锁死。
		await act(async () => { clients.at(-1)!.setQueryData(queryKeys.training.detail("1"), { ...record, remaining_seconds: 0 }); });
		await screen.findByLabelText("剩余时间 00:00");
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.getByRole("button", { name: "重试发送" })).toBeEnabled();
		await userEvent.click(screen.getByRole("button", { name: "重试发送" }));
		await waitFor(() => expect(screen.getByRole("button", { name: "结束训练" })).toBeEnabled());
		expect(mocks.send.mock.calls[0][2]).toBe(mocks.send.mock.calls[1][2]);
		expect(screen.getByRole("button", { name: "执行" })).toBeDisabled();
	});

	it("成功检查后的详情刷新失败阻止交卷，到期后仍可重新加载且不会重做检查", async () => {
		const beforeCheck = structuredClone(record);
		mocks.record.mockResolvedValueOnce({ data: beforeCheck }).mockRejectedValueOnce(new Error("详情未同步"));
		renderSession();
		await choose("observe:spo2");
		await screen.findByText(/资料刷新失败/);
		expect(screen.getByRole("button", { name: "结束训练" })).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		expect(mocks.end).not.toHaveBeenCalled();
		await act(async () => { clients.at(-1)!.setQueryData(queryKeys.training.detail("1"), { ...beforeCheck, remaining_seconds: 0 }); });
		await screen.findByLabelText("剩余时间 00:00");
		expect(screen.getByRole("button", { name: "重新加载" })).toBeEnabled();
		record.remaining_seconds = 0;
		await userEvent.click(screen.getByRole("button", { name: "重新加载" }));
		await screen.findByText("92%");
		await waitFor(() => expect(screen.getByRole("button", { name: "结束训练" })).toBeEnabled());
		expect(mocks.command).toHaveBeenCalledTimes(1);
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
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

	it("确认与交卷期间锁住全部输入，取消确认可继续", async () => {
		mocks.end.mockImplementation(() => new Promise(() => {}));
		renderSession();
		await userEvent.click(await screen.findByText("检查与行动"));
		await userEvent.selectOptions(screen.getByLabelText("选择一项操作"), "observe:spo2");
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
		await userEvent.click(await screen.findByRole("button", { name: "继续训练" }));
		expect(screen.getByLabelText("对患者说的话")).toBeEnabled();
		await userEvent.click(screen.getByRole("button", { name: "结束训练" }));
		await userEvent.click(await screen.findByRole("button", { name: "交卷并查看结果" }));
		await waitFor(() => expect(mocks.end).toHaveBeenCalled());
		expect(screen.getByLabelText("对患者说的话")).toBeDisabled();
		expect(screen.getByLabelText("选择一项操作")).toBeDisabled();
	});
});
