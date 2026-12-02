import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, render, screen } from "@/__tests__/render";
import { makeRecord, withTrainingData } from "@/__tests__/fixtures/record";
import ConversationScene from "@/components/training/scenes/ConversationScene";

beforeEach(() => vi.useFakeTimers());
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("共享会话使用本地倒计时与当前病例内容", () => {
	const record = makeRecord({ remaining_seconds: 600, conversation: {
		scenario: { title: "产后随访", setting: "社区门诊", summary: "患者带着自己的护理记录前来咨询。", learner_brief: "了解患者的顾虑。" },
		evidence: [], actions: [], revision: 0,
	} });
	render(<QueryClientProvider client={new QueryClient()}><MemoryRouter>
		{withTrainingData(<ConversationScene recordId="1" />, record)}
	</MemoryRouter></QueryClientProvider>);
	expect(screen.getByLabelText("剩余时间 10:00")).toBeInTheDocument();
	act(() => vi.advanceTimersByTime(1000));
	expect(screen.getByLabelText("剩余时间 09:59")).toBeInTheDocument();
	expect(screen.getByText("社区门诊")).toBeInTheDocument();
	expect(screen.getByText("患者带着自己的护理记录前来咨询。")).toBeInTheDocument();
	expect(screen.queryByText(/张口费力呼吸|夜间当班|夜间病区/)).not.toBeInTheDocument();
});
