import type { ApiPath } from "./api-path";
import type { components } from "./api-types.gen";
import { api } from "./client";

/** 两种训练共用的患者回合；request_id 由会话 controller 管理。 */
export async function sendTrainingMessage(recordId: number | string, content: string, requestId: string) {
	const response = await api.post<components["schemas"]["ChatMessageResponse"]>(
		`/chat/${recordId}/message` as ApiPath,
		{ content, request_id: requestId },
		// 患者回合服务端预算为 90s；留出响应与落盘时间。
		{ timeout: 100_000 },
	);
	return response.data;
}
