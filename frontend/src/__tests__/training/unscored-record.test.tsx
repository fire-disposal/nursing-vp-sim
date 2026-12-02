import { expect, it, vi } from "vitest";
import { render, screen } from "@/__tests__/render";
import ScoreStatusBanner from "@/components/record-detail/ScoreStatusBanner";

it("完成的纯对话训练说明未配置评分，不提示等待或重新评分", () => {
	render(<ScoreStatusBanner record={{ status: "completed", scoring_status: null, scoring_error: "未配置评分标准，本次未评分" }} onRetry={vi.fn()} onRefresh={vi.fn()} />);
	expect(screen.getByText("未配置评分标准，本次未评分")).toBeInTheDocument();
	expect(screen.queryByRole("button")).not.toBeInTheDocument();
	expect(screen.queryByText(/正在生成|评分失败/)).not.toBeInTheDocument();
});
