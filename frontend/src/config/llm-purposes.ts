// LLM 用途标签用于日志显示等引用场景。
// 密钥→用途绑定层已移除；用途由路由层按优先级自动选择密钥。
// 与后端 backend/infra/llm/profile.py 的 PROFILES 保持一致。
export interface LlmPurpose {
	value: string;
	label: string;
	desc: string;
	icon: string;
}

export const LLM_PURPOSES: LlmPurpose[] = [
	{
		value: "patient_turn",
		label: "患者对话",
		desc: "训练会话中的患者回复",
		icon: "💬",
	},
	{
		value: "scoring",
		label: "评分",
		desc: "训练对话结束后按配置评分",
		icon: "📊",
	},
	{
		value: "scoring_feedback",
		label: "评分反馈",
		desc: "评分后的反馈与建议生成",
		icon: "📝",
	},
	{
		value: "case_generation",
		label: "病例生成",
		desc: "AI 辅助生成训练病例",
		icon: "📋",
	},
];

// 用途 value → 中文标签。含 "other" 兜底（调用日志中未知用途的显示）。
export const LLM_PURPOSE_LABELS: Record<string, string> = {
	...Object.fromEntries(LLM_PURPOSES.map((p) => [p.value, p.label])),
	case_review: "病例审阅",
	json: "结构化提取",
	// 历史日志用途，不再作为活动用途列出。
	patient_chat: "患者对话",
	clinical_reasoning_turn: "临床判断对话",
	emotion_analysis: "情绪分析",
	other: "其他",
};
