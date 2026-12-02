import assert from "node:assert/strict";
import test from "node:test";
import {
  createModels,
  fauxAssistantMessage,
  fauxProvider,
  fauxText,
  fauxThinking,
  fauxToolCall,
  type Message,
} from "@earendil-works/pi-ai";
import { fitContext } from "../src/context.ts";
import { emptyUsage, RuntimeError, type PatientTurnRequest, type RuntimeEvent } from "../src/protocol.ts";
import { patientModels, runPatientTurn } from "../src/runtime.ts";

const answer = {
  reply: "刚才走路时开始喘的。",
  disclosed_findings: [{ id: "onset", quote: "走路时开始喘" }],
};
const finalMessage = () =>
  fauxAssistantMessage(fauxToolCall("respond_patient", answer), { stopReason: "toolUse" });

function setup(options: Parameters<typeof fauxProvider>[0] = {}) {
  const faux = fauxProvider({ tokensPerSecond: 100000, ...options });
  const models = createModels();
  models.setProvider(faux.provider);
  const request: PatientTurnRequest = {
    turn_id: "turn-1",
    system_prompt: "你扮演一名患者。",
    messages: [{ role: "user", content: "什么时候开始的？" }],
    model: { provider: faux.getModel().provider, id: faux.getModel().id },
    max_tokens: 256,
  };
  return { faux, models, request };
}

test("Pi executes the result tool once, returns usage, and does not expose thinking or credentials", async () => {
  const { faux, models, request } = setup();
  request.auth = { api_key: "private-provider-key" };
  request.thinking_level = "high";
  request.model.base_url = "https://model.example/v1";
  faux.setResponses([
    (context, options, _state, model) => {
      assert.equal(options?.apiKey, request.auth?.api_key);
      assert.equal(options?.reasoning, "high");
      assert.equal(options?.maxTokens, 256);
      assert.equal(options?.maxRetries, 0);
      assert.equal(model.baseUrl, request.model.base_url);
      assert.equal(context.messages.at(-1)?.role, "user");
      return fauxAssistantMessage(
        [fauxThinking("private reasoning"), fauxText("preparing"), fauxToolCall("respond_patient", answer)],
        { stopReason: "toolUse" },
      );
    },
    fauxAssistantMessage("This follow-up must not run."),
  ]);
  const events: RuntimeEvent[] = [];
  await runPatientTurn(request, models, (event) => {
    events.push(event);
  });
  const result = events.at(-1);
  assert.equal(result?.type, "result");
  if (result?.type !== "result") assert.fail(JSON.stringify(result));
  assert.deepEqual(result.disclosed_findings, answer.disclosed_findings);
  assert.equal(result.reply, answer.reply);
  assert.ok(result.usage.totalTokens > 0);
  assert.equal(result.context.input_messages, 1);
  assert.equal(result.context.dropped_messages, 0);
  assert.equal(faux.state.callCount, 1);
  assert.equal(faux.getPendingResponseCount(), 1);
  assert.ok(events.some((event) => event.type === "tool_execution_end" && !event.is_error));
  assert.ok(events.some((event) => event.type === "text_delta"));
  assert.doesNotMatch(JSON.stringify(events), /private reasoning|private-provider-key/);
});

test("provider failure after partial output is an error, with usage and no result", async () => {
  const { faux, models, request } = setup();
  request.auth = { api_key: "private-key" };
  faux.setResponses([
    fauxAssistantMessage(fauxText("unfinished"), {
      stopReason: "error",
      errorMessage: "429: private-key was rejected",
    }),
  ]);
  const events: RuntimeEvent[] = [];
  await runPatientTurn(request, models, (event) => {
    events.push(event);
  });
  const error = events.at(-1);
  assert.equal(error?.type, "error");
  if (error?.type !== "error") assert.fail(JSON.stringify(error));
  assert.equal(error.code, "provider_error");
  assert.match(error.message, /429/);
  assert.doesNotMatch(JSON.stringify(events), /private-key/);
  assert.equal(events.filter((event) => event.type === "result").length, 0);
  assert.equal(faux.state.callCount, 1);
});

for (const [label, message] of [
  ["missing result tool", fauxAssistantMessage("unstructured reply")],
  [
    "invalid tool arguments",
    fauxAssistantMessage(fauxToolCall("respond_patient", { reply: "missing findings" }), {
      stopReason: "toolUse",
    }),
  ],
  [
    "duplicate result calls",
    fauxAssistantMessage([fauxToolCall("respond_patient", answer), fauxToolCall("respond_patient", answer)], {
      stopReason: "toolUse",
    }),
  ],
] as const) {
  test(`${label} fails without a repair model call`, async () => {
    const { faux, models, request } = setup();
    faux.setResponses([message, finalMessage()]);
    const events: RuntimeEvent[] = [];
    await runPatientTurn(request, models, (event) => {
      events.push(event);
    });
    assert.equal(events.at(-1)?.type, "error");
    const error = events.at(-1);
    assert.equal(error?.type === "error" && error.code, "invalid_response");
    assert.equal(faux.state.callCount, 1);
    assert.equal(faux.getPendingResponseCount(), 1);
  });
}

test("cancellation during streaming aborts Pi and cannot produce a patient result", async () => {
  const { faux, models, request } = setup();
  const abort = new AbortController();
  faux.setResponses([
    fauxAssistantMessage(
      [fauxText("A sufficiently long partial reply to cancel."), fauxToolCall("respond_patient", answer)],
      { stopReason: "toolUse" },
    ),
  ]);
  const events: RuntimeEvent[] = [];
  await runPatientTurn(
    request,
    models,
    (event) => {
      events.push(event);
      if (event.type === "text_delta") abort.abort();
    },
    abort.signal,
  );
  const error = events.at(-1);
  assert.equal(error?.type === "error" && error.code, "aborted");
  assert.equal(
    events.some((event) => event.type === "result"),
    false,
  );
  assert.equal(faux.state.callCount, 1);
});

test("context trimming keeps system, current input, and complete recent rounds", () => {
  const user = (content: string): Message => ({ role: "user", content, timestamp: 0 });
  const assistant = (content: string): Message => ({
    role: "assistant",
    content: [{ type: "text", text: content }],
    api: "faux",
    provider: "faux",
    model: "faux",
    usage: emptyUsage(),
    stopReason: "stop",
    timestamp: 0,
  });
  const messages: Message[] = [
    { role: "system", content: "stable facts", timestamp: 0 },
    user("旧问题".repeat(200)),
    assistant("旧回答".repeat(200)),
    user("recent question"),
    assistant("recent answer"),
    user("完整的当前输入"),
  ];
  const fitted = fitContext(messages, 600, 100);
  assert.deepEqual(fitted.messages, [messages[0], ...messages.slice(3)]);
  assert.equal(fitted.diagnostics.dropped_messages, 2);
  assert.equal(fitted.diagnostics.input_messages, 5);
  assert.ok(fitted.diagnostics.estimated_input_tokens <= 500);
  assert.equal(fitted.diagnostics.estimation, "utf8_upper_bound");
  assert.throws(
    () => fitContext([messages[0], user("中文".repeat(200))], 600, 100),
    (error) => error instanceof RuntimeError && error.code === "context_budget_exceeded",
  );
});

test("result tool schema is budgeted before the provider is called", async () => {
  const { faux, models, request } = setup({ models: [{ id: "small", contextWindow: 600, maxTokens: 50 }] });
  const events: RuntimeEvent[] = [];
  await runPatientTurn(request, models, (event) => {
    events.push(event);
  });
  const error = events.at(-1);
  assert.equal(error?.type === "error" && error.code, "context_budget_exceeded");
  assert.equal(faux.state.callCount, 0);
});

test("fixed context overflow is explicit and never contacts the provider", async () => {
  const { faux, models, request } = setup({ models: [{ id: "tiny", contextWindow: 150, maxTokens: 50 }] });
  const events: RuntimeEvent[] = [];
  await runPatientTurn(request, models, (event) => {
    events.push(event);
  });
  const error = events.at(-1);
  assert.equal(error?.type === "error" && error.code, "context_budget_exceeded");
  assert.equal(faux.state.callCount, 0);
});

test("native provider catalogs load without network and unknown model IDs fail honestly", async () => {
  const models = patientModels();
  assert.ok(models.getModel("deepseek", "deepseek-flash"));
  for (const provider of ["deepseek", "openai", "anthropic", "google"])
    assert.ok(models.getModels(provider).length);
  const { request } = setup();
  request.model = { provider: "deepseek", id: "missing-model" };
  const events: RuntimeEvent[] = [];
  await runPatientTurn(request, models, (event) => {
    events.push(event);
  });
  const error = events.at(-1);
  assert.equal(error?.type === "error" && error.code, "model_not_found");
});
