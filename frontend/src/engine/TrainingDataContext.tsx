import { createContext, useContext, type ReactNode } from "react";
import type { components } from "@/api/api-types.gen";

type TrainingRecord = components["schemas"]["TrainingRecordDetail"];
const TrainingDataCtx = createContext<TrainingRecord | null>(null);

export function TrainingDataProvider({ value, children }: { value: TrainingRecord | null; children: ReactNode }) {
	return <TrainingDataCtx.Provider value={value}>{children}</TrainingDataCtx.Provider>;
}

/** record detail 查询是会话事实的唯一来源，不再复制到独立 store。 */
export function useTrainingData() {
	return useContext(TrainingDataCtx);
}
