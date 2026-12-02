export type EmotionState =
	| "withdrawn"
	| "defensive"
	| "anxious"
	| "neutral"
	| "relaxed"
	| "open";

// ── 四维情绪标签（向后兼容旧的六标签） ──
export type Emotion4DLabel =
	| "open_trusting"
	| "trusting_anxious"
	| "irritated"
	| "anxious_cooperative"
	| "anxious_guarded"
	| "withdrawn"
	| "defensive"
	| "relaxed"
	| "neutral";

export const EMOTION_LABELS: Record<EmotionState, string> = {
	withdrawn: "沉默回避",
	defensive: "防御抵触",
	anxious: "焦虑不安",
	neutral: "正常配合",
	relaxed: "放松友好",
	open: "开放信任",
};

export const EMOTION_4D_LABELS: Record<Emotion4DLabel, string> = {
	open_trusting: "开放信任",
	trusting_anxious: "信任但焦虑",
	irritated: "烦躁抵触",
	anxious_cooperative: "焦虑但配合",
	anxious_guarded: "焦虑戒备",
	withdrawn: "沉默回避",
	defensive: "防御抵触",
	relaxed: "放松配合",
	neutral: "正常交流",
};
