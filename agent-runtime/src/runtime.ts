import { Agent, type AgentTool } from "@earendil-works/pi-agent-core";
import { createModels, type Message, type Models } from "@earendil-works/pi-ai";
import { anthropicProvider } from "@earendil-works/pi-ai/providers/anthropic";
import { deepseekProvider } from "@earendil-works/pi-ai/providers/deepseek";
import { googleProvider } from "@earendil-works/pi-ai/providers/google";
import { openaiProvider } from "@earendil-works/pi-ai/providers/openai";
import { fitContext } from "./context.ts";
import {
  emptyUsage,
  RuntimeError,
  type ContextDiagnostics,
  type PatientReply,
  type PatientTurnRequest,
  type RuntimeEvent,
  type RuntimePayload,
} from "./protocol.ts";

export function patientModels(): Models {
  const models = createModels();
  for (const provider of [deepseekProvider(), openaiProvider(), anthropicProvider(), googleProvider()]) {
    models.setProvider(provider);
  }
  return models;
}

const RESULT_INSTRUCTION =
  "Return this patient's next spoken reply by calling respond_patient exactly once. " +
  "For a newly disclosed fact, include its supplied id and the exact quote from your reply in disclosed_findings. " +
  "Use an empty array when no supplied fact was newly disclosed. Do not assess the learner or perform nursing actions.";

export async function runPatientTurn(
  request: PatientTurnRequest,
  models: Models,
  emit: (event: RuntimeEvent) => void | Promise<void>,
  signal?: AbortSignal,
): Promise<void> {
  const selected = { provider: request.model.provider, id: request.model.id };
  let usage = emptyUsage();
  let context: ContextDiagnostics | undefined;
  let failure: RuntimeError | undefined;
  const send = (event: RuntimePayload) => emit({ ...event, turn_id: request.turn_id });
  const cleanError = (text: string) =>
    request.auth?.api_key ? text.replaceAll(request.auth.api_key, "[redacted]") : text;

  try {
    const catalogModel = models.getModel(selected.provider, selected.id);
    if (!catalogModel)
      throw new RuntimeError("model_not_found", `Unknown model: ${selected.provider}/${selected.id}`);
    const model = request.model.base_url
      ? { ...catalogModel, baseUrl: request.model.base_url }
      : catalogModel;
    const maxTokens = Math.min(request.max_tokens ?? 2048, model.maxTokens);
    const history: Message[] = request.messages
      .slice(0, -1)
      .map((message, index) =>
        message.role === "user"
          ? { role: "user", content: message.content, timestamp: index }
          : {
              role: "assistant",
              content: [{ type: "text", text: message.content }],
              api: model.api,
              provider: model.provider,
              model: model.id,
              usage: emptyUsage(),
              stopReason: "stop",
              timestamp: index,
            },
      );
    const resultTool: AgentTool = {
      name: "respond_patient",
      label: "Patient reply",
      description:
        "Submit the patient's spoken reply and the newly disclosed facts anchored to exact quotes in that reply.",
      parameters: {
        type: "object",
        additionalProperties: false,
        required: ["reply", "disclosed_findings"],
        properties: {
          reply: { type: "string", minLength: 1 },
          disclosed_findings: {
            type: "array",
            items: {
              type: "object",
              additionalProperties: false,
              required: ["id", "quote"],
              properties: { id: { type: "string", minLength: 1 }, quote: { type: "string", minLength: 1 } },
            },
          },
        },
      },
      constrainedSampling: { type: "json_schema", strict: "prefer" },
      execute: async (_id, args) => ({
        content: [{ type: "text", text: "Reply received." }],
        details: args,
        terminate: true,
      }),
    };
    const agent = new Agent({
      initialState: {
        model,
        thinkingLevel: request.thinking_level ?? "off",
        systemPrompt: `${request.system_prompt}\n\n${RESULT_INSTRUCTION}`,
        messages: history,
        tools: [resultTool],
      },
      streamFn: (activeModel, transcript, options) =>
        models.streamSimple(activeModel, transcript, {
          ...options,
          apiKey: request.auth?.api_key,
          maxTokens,
          temperature: request.temperature,
          maxRetries: 0,
        }),
      transformContext: async (messages) => {
        try {
          const fitted = fitContext(messages, model.contextWindow, maxTokens);
          context = fitted.diagnostics;
          return fitted.messages;
        } catch (error) {
          if (error instanceof RuntimeError) failure = error;
          throw error;
        }
      },
      // A missing/invalid result is a failed patient turn, not an unbounded repair loop.
      finishTurn: ({ toolResults }) =>
        toolResults.length !== 1 || toolResults.some((result) => result.isError)
          ? { action: "end" }
          : undefined,
    });
    agent.subscribe(async (event) => {
      if (event.type === "message_end" && event.message.role === "assistant") {
        usage = event.message.usage;
      }
      if (
        event.type === "agent_start" ||
        event.type === "agent_end" ||
        event.type === "turn_start" ||
        event.type === "turn_end"
      ) {
        await send({ type: event.type });
      } else if (event.type === "message_update" && event.assistantMessageEvent.type === "text_delta") {
        await send({ type: "text_delta", delta: event.assistantMessageEvent.delta });
      } else if (event.type === "tool_execution_start") {
        await send({ type: event.type, tool_name: event.toolName });
      } else if (event.type === "tool_execution_end") {
        await send({ type: event.type, tool_name: event.toolName, is_error: event.isError });
      }
    });
    const abort = () => agent.abort();
    signal?.addEventListener("abort", abort, { once: true });
    try {
      if (signal?.aborted) throw new RuntimeError("aborted", "Patient turn cancelled.");
      await agent.prompt(request.messages.at(-1)!.content);
    } finally {
      signal?.removeEventListener("abort", abort);
    }
    const lastMessage = agent.state.messages.findLast((message) => message.role === "assistant");
    if (signal?.aborted || lastMessage?.stopReason === "aborted") {
      throw new RuntimeError("aborted", "Patient turn cancelled.");
    }
    if (failure) throw failure;
    if (lastMessage?.stopReason === "error") {
      throw new RuntimeError(
        "provider_error",
        lastMessage.errorMessage || "The provider could not complete the patient turn.",
      );
    }
    const results = agent.state.messages.filter((message) => message.role === "toolResult");
    // Details come only from the schema-validated result tool executed by Pi.
    const reply = results[0]?.details as PatientReply | undefined;
    if (
      results.length !== 1 ||
      results[0].isError ||
      results[0].toolName !== "respond_patient" ||
      !reply ||
      !reply.reply.trim()
    ) {
      throw new RuntimeError("invalid_response", "The agent did not return one complete patient reply.");
    }
    await send({ type: "result", ...reply, usage, model: selected, context: context! });
  } catch (error) {
    const problem =
      error instanceof RuntimeError
        ? error
        : new RuntimeError("runtime_error", error instanceof Error ? error.message : "Patient turn failed.");
    await send({
      type: "error",
      code: problem.code,
      message: cleanError(problem.message),
      usage,
      model: selected,
      context,
    });
  }
}
