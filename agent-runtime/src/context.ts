import type { Message } from "@earendil-works/pi-ai";
import { getSystemMessageText } from "@earendil-works/pi-ai/utils/text";
import { RuntimeError, type ContextDiagnostics } from "./protocol.ts";

// A conservative estimate, not provider usage. Unlike chars/3.5 it does not treat
// Chinese text as cheap ASCII. Include the tool schema and per-message framing.
function estimate(message: Message): number {
  const content =
    message.role === "system"
      ? { text: getSystemMessageText(message), tools: message.toolsAdded, removed: message.toolsRemoved }
      : message.content;
  return Buffer.byteLength(JSON.stringify(content), "utf8") + 16;
}

export function fitContext(messages: Message[], contextWindow: number, maxTokens: number) {
  const systems = messages.filter((message) => message.role === "system");
  const conversation = messages.filter((message) => message.role !== "system");
  const currentIndex = conversation.findLastIndex((message) => message.role === "user");
  const current = conversation.slice(currentIndex);
  const history = conversation.slice(0, currentIndex);
  const rounds: Message[][] = [];
  for (const message of history) {
    if (message.role === "user" || rounds.length === 0) rounds.push([]);
    rounds.at(-1)!.push(message);
  }
  const available = contextWindow - maxTokens;
  let tokens = [...systems, ...current].reduce((sum, message) => sum + estimate(message), 0);
  if (currentIndex < 0 || tokens > available) {
    throw new RuntimeError(
      "context_budget_exceeded",
      "The system prompt and current input exceed the selected model's input budget.",
    );
  }
  const kept: Message[][] = [];
  for (let index = rounds.length - 1; index >= 0; index -= 1) {
    const cost = rounds[index].reduce((sum, message) => sum + estimate(message), 0);
    if (tokens + cost > available) break;
    tokens += cost;
    kept.unshift(rounds[index]);
  }
  const retained = [...kept.flat(), ...current];
  const diagnostics: ContextDiagnostics = {
    input_messages: conversation.length,
    dropped_messages: conversation.length - retained.length,
    estimated_input_tokens: tokens,
    context_window: contextWindow,
    reserved_output_tokens: maxTokens,
    estimation: "utf8_upper_bound",
  };
  return { messages: [...systems, ...retained], diagnostics };
}
