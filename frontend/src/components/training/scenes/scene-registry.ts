import { lazy } from "react";

const ConversationScene = lazy(() => import("./ConversationScene"));

/** 行为与评分由服务端 workflow 决定；两种训练共享同一会话界面。 */
export const TRAINING_SCENES: Record<string, React.ComponentType<{ recordId: string }>> = {
	history_taking: ConversationScene,
	clinical_reasoning: ConversationScene,
};
