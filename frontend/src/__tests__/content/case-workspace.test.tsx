import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@/__tests__/render";
import type { components } from "@/api/api-types.gen";
import CaseWorkspacePage from "@/pages/content/CaseWorkspacePage";

type Detail = components["schemas"]["CaseDetail"];
const mocks = vi.hoisted(() => ({ detail: vi.fn(), defaults: vi.fn(), create: vi.fn(), update: vi.fn(), publish: vi.fn() }));
vi.mock("@/api", async (importOriginal) => ({
	...await importOriginal<typeof import("@/api")>(),
	getCaseDetail: mocks.detail, getCaseRoleplayDefaults: mocks.defaults, createCase: mocks.create, updateCase: mocks.update, publishCase: mocks.publish,
}));
let detail: Detail;
const managed = () => ({ ...detail, training_count: 0 });
const defaults = { instructions: "来自服务端的自然患者预设。", thinking_level: "off" };
beforeEach(() => {
	vi.resetAllMocks();
	detail = { id: 7, name: "床旁访谈", description: "访谈练习", status: "draft", is_open: false, difficulty: 1, time_limit_minutes: 30, current_revision_no: null,
		case_data: { workflow: "clinical_reasoning", scenario: { title: "床旁访谈", setting: "外科病房", summary: "患者正在休息。" }, present_illness: "术后第一天。" },
	} as Detail;
	mocks.detail.mockImplementation(async () => ({ data: structuredClone(detail) }));
	mocks.defaults.mockResolvedValue({ data: defaults });
	mocks.create.mockImplementation(async ({ case_data }) => {
		detail = { ...detail, name: case_data.name, case_data };
		return { data: managed() };
	});
	mocks.update.mockImplementation(async (_id, { case_data }) => {
		detail = { ...detail, name: case_data.name, case_data };
		return { data: managed() };
	});
	mocks.publish.mockImplementation(async () => {
		detail = { ...detail, status: "published", current_revision_no: 1 };
		return { data: { case: managed(), report: { errors: [], warnings: [], infos: [], publishable: true, case_id: 7, case_name: detail.name } } };
	});
});
function renderAt(path: string) {
	const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
	return render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><Routes>
		<Route path="/admin/cases" element={<div>病例库列表</div>} />
		<Route path="/admin/cases/new" element={<CaseWorkspacePage />} />
		<Route path="/admin/cases/:caseId" element={<CaseWorkspacePage />} />
	</Routes></MemoryRouter></QueryClientProvider>);
}
async function field(name: string, value: string) { fireEvent.change(await screen.findByLabelText(name, { exact: false }), { target: { value } }); }

describe("简化病例创作", () => {
	it("只填名称可保存新草稿，默认临床会话与服务端预设，不制造评分配置", async () => {
		renderAt("/admin/cases/new");
		await field("病例名称", "术后访谈");
		expect(screen.getByLabelText("扮演指令")).toHaveValue(defaults.instructions);
		expect(screen.queryByRole("radio")).not.toBeInTheDocument();
		await userEvent.click(screen.getByRole("button", { name: "保存草稿" }));
		await waitFor(() => expect(mocks.create).toHaveBeenCalledOnce());
		const data = mocks.create.mock.calls[0][0];
		expect(data).toMatchObject({ is_open: false, case_data: { name: "术后访谈", workflow: "clinical_reasoning", scenario: { title: "术后访谈", setting: "", summary: "" }, roleplay: defaults, findings: [] } });
		expect(data.case_data).not.toHaveProperty("rubric");
		expect(data.case_data).not.toHaveProperty("activities");
		await waitFor(() => expect(mocks.detail).toHaveBeenCalledWith(7));
	});

	it("观察的结果与操作名分开保存，并自动生成显隐声明", async () => {
		renderAt("/admin/cases/7");
		await userEvent.click(await screen.findByRole("button", { name: "添加可获取资料" }));
		await field("资料 1 名称或结果", "血氧饱和度");
		await field("资料 1 详细内容", "92%");
		await field("资料 1 操作名称", "测量血氧");
		await field("患者开场白", "我有些担心。");
		await userEvent.click(screen.getByRole("button", { name: "保存草稿" }));
		await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
		const data = mocks.update.mock.calls[0][1].case_data;
		expect(data.findings[0]).toMatchObject({ label: "血氧饱和度", note: "92%", obtainable_via: ["exam:测量血氧"] });
		expect(data.initial).toEqual({ visible_findings: [], hidden_findings: [data.findings[0].id] });
	});

	it("旧病史病例编辑背景保留工作流与查体声明，不注入临床字段", async () => {
		const activities = { physical_exam: { config: { vital_signs: { temperature: "38.5-39.2" } } } };
		const personality = { verbosity: "terse", mood: "neutral" };
		detail.case_data = { workflow: "history_taking", chief_complaint: "发热三天", activities, personality, deep_background: { concern: "担心误工" } };
		renderAt("/admin/cases/7");
		await field("经历、生活与顾虑", "担心继续住院会错过孩子的考试。");
		expect(screen.queryByRole("button", { name: "添加可获取资料" })).not.toBeInTheDocument();
		await userEvent.click(screen.getByRole("button", { name: "保存草稿" }));
		await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
		const data = mocks.update.mock.calls[0][1].case_data;
		expect(data).toMatchObject({ workflow: "history_taking", activities, personality, deep_background: "担心继续住院会错过孩子的考试。" });
		for (const key of ["scenario", "findings", "initial", "objectives"]) expect(data).not.toHaveProperty(key);
	});

	it("修改扮演预设与思考力度会保存，恢复默认只使用服务端文本", async () => {
		renderAt("/admin/cases/7");
		await field("扮演指令", "说话简短，但会主动表达自己的顾虑。");
		await userEvent.selectOptions(screen.getByLabelText("模型思考力度"), "low");
		await userEvent.click(screen.getByRole("button", { name: "保存草稿" }));
		await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
		expect(mocks.update.mock.calls[0][1].case_data.roleplay).toEqual({ instructions: "说话简短，但会主动表达自己的顾虑。", thinking_level: "low" });
		await userEvent.click(screen.getByRole("button", { name: "恢复默认预设" }));
		expect(screen.getByLabelText("扮演指令")).toHaveValue(defaults.instructions);
		expect(screen.getByLabelText("模型思考力度")).toHaveValue("off");
	});

	it("保存并发布先保存当前资料，再发布同一病例", async () => {
		renderAt("/admin/cases/7");
		await field("开场已知情况", "患者刚返回病房。请开始一次简短访谈。");
		await userEvent.click(screen.getByRole("button", { name: "保存并发布" }));
		await waitFor(() => expect(mocks.publish).toHaveBeenCalledWith(7));
		expect(mocks.update.mock.calls[0][1].case_data.scenario.summary).toBe("患者刚返回病房。请开始一次简短访谈。");
		expect(mocks.update.mock.invocationCallOrder[0]).toBeLessThan(mocks.publish.mock.invocationCallOrder[0]);
	});

	it("新草稿发布失败保留已经创建的ID，重试不会重复创建", async () => {
		mocks.publish.mockRejectedValueOnce({ response: { status: 422, data: { detail: { code: "CASE_NOT_PUBLISHABLE", message: "开场摘要未填写", report: { case_id: 7, case_name: "访谈", publishable: false, errors: [{ severity: "error", field: "scenario.summary", message: "需要填写开场摘要", fix_hint: "填写学生开场已知情况" }], warnings: [], infos: [] } } } } });
		renderAt("/admin/cases/new");
		await field("病例名称", "访谈");
		await userEvent.click(screen.getByRole("button", { name: "保存并发布" }));
		await screen.findByText(/草稿已保存，发布未完成/);
		await screen.findByText("需要填写开场摘要");
		await waitFor(() => expect(mocks.detail).toHaveBeenCalledWith(7));
		await field("开场已知情况", "患者在病床上休息。");
		await field("所在场景", "内科病房");
		await userEvent.click(screen.getByRole("button", { name: "保存并发布" }));
		await waitFor(() => expect(mocks.publish).toHaveBeenCalledTimes(2));
		expect(mocks.create).toHaveBeenCalledOnce();
		expect(mocks.update.mock.calls[0][0]).toBe(7);
	});

	it("旧高级声明和未编辑的多种获取途径原样往返", async () => {
		const rubric = { anchors: [{ id: "r1", rule: "finding_observed", label: "发现信息", findings: ["f1"], objectives: [], weight: 1 }] };
		detail.case_data = { ...detail.case_data, roleplay: { ...defaults, author_note: "保留预设扩展" }, rubric, findings: [{ id: "f1", label: "已知信息", kind: "lab", obtainable_via: ["lab:调阅报告", "exam:查询记录"] }], initial: { visible_findings: [], hidden_findings: ["f1"] } };
		renderAt("/admin/cases/7");
		await field("病例库简介", "新的说明");
		expect(screen.getByRole("button", { name: "删除资料 1" })).toBeDisabled();
		await userEvent.click(screen.getByRole("button", { name: "保存草稿" }));
		await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
		expect(mocks.update.mock.calls[0][1].case_data.rubric).toEqual(rubric);
		expect(mocks.update.mock.calls[0][1].case_data.roleplay.author_note).toBe("保留预设扩展");
		expect(mocks.update.mock.calls[0][1].case_data.findings[0].obtainable_via).toEqual(["lab:调阅报告", "exam:查询记录"]);
	});

	it("已发布病例直接保存新版本，不再次调用发布", async () => {
		detail.status = "published"; detail.current_revision_no = 3;
		renderAt("/admin/cases/7");
		await field("病例库简介", "修订介绍");
		await userEvent.click(screen.getByRole("button", { name: "保存为新版本" }));
		await waitFor(() => expect(mocks.update).toHaveBeenCalledOnce());
		expect(mocks.publish).not.toHaveBeenCalled();
	});

	it("归档只读，详情加载失败不出现可保存的空表单", async () => {
		detail.status = "archived";
		const first = renderAt("/admin/cases/7");
		expect(await screen.findByRole("button", { name: "保存草稿" })).toBeDisabled();
		expect(screen.getByLabelText("扮演指令")).toBeDisabled();
		first.unmount();
		mocks.detail.mockRejectedValueOnce(new Error("网络不可用"));
		renderAt("/admin/cases/7");
		await screen.findByText("加载病例失败");
		expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
	});
});
