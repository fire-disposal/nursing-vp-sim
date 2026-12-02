import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { toast } from "@/components/Toast";
import { useTrainingWS } from "@/hooks/useTrainingWS";
import { queryKeys } from "@/api/query-keys";

export function useScoringNotifications() {
	const navigate = useNavigate();
	const queryClient = useQueryClient();
	const location = useLocation();
	const shouldConnect =
		location.pathname.startsWith("/training") || location.pathname.startsWith("/record") ||
		location.pathname.startsWith("/history") || location.pathname.startsWith("/admin/records");
	const hasInlineScoringSurface = location.pathname.startsWith("/record");

	useTrainingWS((msg) => {
		if (msg.type !== "scoring_complete" && msg.type !== "scoring_failed") return;
		const payload = msg as unknown as { record_id: number; error?: string };
		if (!payload.record_id) return;
		void queryClient.invalidateQueries({ queryKey: queryKeys.training.all });
		void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.all });
		const action = { label: "查看", onClick: () => navigate(`/record/${payload.record_id}`) };
		if (msg.type === "scoring_complete") {
			toast.success("评分已完成！", { description: "训练评分已生成，可点击查看详情", action, duration: 10000 });
		} else if (!hasInlineScoringSurface) {
			toast.error("评分失败", { description: payload.error || "请稍后重试", action, duration: 10000 });
		}
	}, shouldConnect);
}
