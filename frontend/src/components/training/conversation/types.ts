import type { components } from "@/api/api-types.gen";

type RecordDetail = components["schemas"]["TrainingRecordDetail"];
export type Conversation = NonNullable<RecordDetail["conversation"]>;
export type ConversationAction = NonNullable<Conversation["actions"]>[number];
export type ConversationEvidence = NonNullable<Conversation["evidence"]>[number];
export type ConversationScenario = Conversation["scenario"];
export type ConversationEvent = NonNullable<RecordDetail["conversation_events"]>[number];
