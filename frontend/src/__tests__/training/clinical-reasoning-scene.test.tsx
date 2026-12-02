import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import ClinicalReasoningScene from "@/components/training/scenes/ClinicalReasoningScene";
import { act, cleanup, render, screen } from "../render";

const { state, record } = vi.hoisted(() => ({
	state: {
		scenario: { title: "产后随访", setting: "社区门诊", summary: "患者带着自己的护理记录前来咨询。", learner_brief: "了解患者的顾虑。" },
		evidence: [],
		available_findings: [],
		objectives: { notice_count: 0, notice_total: 0, must_act: [], must_communicate: [] },
		revision: 0,
	},
	record: { id: 1, case_name: "产后随访", remaining_seconds: 600, messages: [] },
}));
vi.mock("@/engine/TrainingDataContext", () => ({ useTrainingData: () => record }));
vi.mock("@/components/training/clinical-reasoning/useClinicalReasoning", async (importOriginal) => ({
	...await importOriginal<typeof import("@/components/training/clinical-reasoning/useClinicalReasoning")>(),
	useClinicalReasoning: () => ({
		state, outbox: [], sending: false, loading: false, sendError: null,
		pendingAction: null, actionError: null, refreshError: null,
	}),
}));
vi.mock("@/components/Toast", () => ({
	useToast: () => ({ warning: vi.fn(), success: vi.fn(), apiError: vi.fn() }),
}));

beforeEach(() => vi.useFakeTimers());
afterEach(() => {
	cleanup();
	vi.useRealTimers();
});

it("临床判断场景显示本地倒计时，并使用当前病例而非固定哮喘画像", () => {
	const client = new QueryClient();
	render(
		<QueryClientProvider client={client}>
			<MemoryRouter>
				<ClinicalReasoningScene recordId="1" />
			</MemoryRouter>
		</QueryClientProvider>,
	);
	expect(screen.getAllByLabelText("剩余时间 10:00")).toHaveLength(1);
	act(() => vi.advanceTimersByTime(1000));
	expect(screen.getAllByLabelText("剩余时间 09:59")).toHaveLength(1);
	expect(screen.getAllByText("社区门诊").length).toBeGreaterThan(0);
	expect(screen.getAllByText(state.scenario.summary).length).toBeGreaterThan(0);
	expect(screen.queryByRole("img", { name: /青年男性/ })).not.toBeInTheDocument();
	expect(screen.queryByText(/张口费力呼吸|夜间当班|夜间病区/)).not.toBeInTheDocument();
});
