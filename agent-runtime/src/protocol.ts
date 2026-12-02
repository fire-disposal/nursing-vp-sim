import type { Usage } from "@earendil-works/pi-ai";

export interface PatientTurnRequest {
  turn_id: string;
  system_prompt: string;
  messages: { role: "user" | "assistant"; content: string }[];
  model: { provider: string; id: string; base_url?: string };
  auth?: { api_key?: string };
  max_tokens?: number;
  temperature?: number;
  thinking_level?: "off" | "low" | "medium" | "high";
}

export interface PatientReply {
  reply: string;
  disclosed_findings: { id: string; quote: string }[];
}

export interface ContextDiagnostics {
  input_messages: number;
  dropped_messages: number;
  estimated_input_tokens: number;
  context_window: number;
  reserved_output_tokens: number;
  estimation: "utf8_upper_bound";
}

export type RuntimePayload =
  | { type: "agent_start" | "agent_end" | "turn_start" | "turn_end" }
  | { type: "text_delta"; delta: string }
  | { type: "tool_execution_start"; tool_name: string }
  | { type: "tool_execution_end"; tool_name: string; is_error: boolean }
  | ({
      type: "result";
      usage: Usage;
      model: { provider: string; id: string };
      context: ContextDiagnostics;
    } & PatientReply)
  | {
      type: "error";
      code: string;
      message: string;
      usage: Usage;
      model: { provider: string; id: string };
      context?: ContextDiagnostics;
    };
export type RuntimeEvent = RuntimePayload & { turn_id: string };

export class RuntimeError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.name = "RuntimeError";
    this.code = code;
  }
}

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function parseRequest(value: unknown): PatientTurnRequest {
  if (
    !object(value) ||
    typeof value.turn_id !== "string" ||
    !value.turn_id.trim() ||
    typeof value.system_prompt !== "string" ||
    !value.system_prompt.trim() ||
    !Array.isArray(value.messages) ||
    value.messages.length === 0 ||
    !value.messages.every(
      (message) =>
        object(message) &&
        (message.role === "user" || message.role === "assistant") &&
        typeof message.content === "string",
    ) ||
    value.messages.at(-1)?.role !== "user" ||
    !value.messages.at(-1)?.content.trim() ||
    !object(value.model) ||
    typeof value.model.provider !== "string" ||
    typeof value.model.id !== "string" ||
    !value.model.provider.trim() ||
    !value.model.id.trim() ||
    (value.model.base_url !== undefined && typeof value.model.base_url !== "string") ||
    (value.auth !== undefined &&
      (!object(value.auth) ||
        (value.auth.api_key !== undefined && typeof value.auth.api_key !== "string"))) ||
    (value.max_tokens !== undefined &&
      (!Number.isSafeInteger(value.max_tokens) || Number(value.max_tokens) <= 0)) ||
    (value.temperature !== undefined &&
      (typeof value.temperature !== "number" || !Number.isFinite(value.temperature))) ||
    (value.thinking_level !== undefined &&
      (typeof value.thinking_level !== "string" ||
        !["off", "low", "medium", "high"].includes(value.thinking_level)))
  ) {
    throw new RuntimeError(
      "invalid_request",
      "Expected a patient turn with a system prompt, text history ending in a user message, and a provider/model.",
    );
  }
  return value as unknown as PatientTurnRequest;
}

export function emptyUsage(): Usage {
  return {
    input: 0,
    output: 0,
    cacheRead: 0,
    cacheWrite: 0,
    totalTokens: 0,
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 },
  };
}
