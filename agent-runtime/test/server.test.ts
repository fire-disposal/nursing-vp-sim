import assert from "node:assert/strict";
import { once } from "node:events";
import type { AddressInfo } from "node:net";
import test from "node:test";
import { createModels, fauxAssistantMessage, fauxProvider, fauxToolCall } from "@earendil-works/pi-ai";
import { createRuntimeServer } from "../src/server.ts";

async function fixture() {
  const faux = fauxProvider({ tokensPerSecond: 100000 });
  const models = createModels();
  models.setProvider(faux.provider);
  const server = createRuntimeServer(models);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const body = {
    turn_id: "http-turn",
    system_prompt: "Act as the patient.",
    messages: [{ role: "user", content: "How are you?" }],
    model: { provider: faux.getModel().provider, id: faux.getModel().id },
  };
  const close = async () => {
    server.closeAllConnections();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  };
  return { faux, base, body, close };
}

test("HTTP health and a streamed patient turn use the real Agent loop", async () => {
  const { faux, base, body, close } = await fixture();
  try {
    assert.equal((await fetch(`${base}/health`)).status, 200);
    faux.setResponses([
      fauxAssistantMessage(
        fauxToolCall("respond_patient", { reply: "A little tired.", disclosed_findings: [] }),
        { stopReason: "toolUse" },
      ),
    ]);
    const response = await fetch(`${base}/v1/patient-turn`, { method: "POST", body: JSON.stringify(body) });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("content-type"), "application/x-ndjson");
    const events = (await response.text())
      .trim()
      .split("\n")
      .map((line) => JSON.parse(line));
    assert.equal(events[0].type, "agent_start");
    assert.equal(events.at(-1).type, "result");
    assert.equal(events.at(-1).reply, "A little tired.");
    assert.equal(events.filter((event) => event.type === "result").length, 1);
    const invalid = await fetch(`${base}/v1/patient-turn`, { method: "POST", body: "{}" });
    assert.equal(invalid.status, 400);
    assert.equal(((await invalid.json()) as { code: string }).code, "invalid_request");
  } finally {
    await close();
  }
});

test("disconnecting the HTTP response aborts the provider request", async () => {
  const { faux, base, body, close } = await fixture();
  const started = Promise.withResolvers<void>();
  const aborted = Promise.withResolvers<void>();
  faux.setResponses([
    async (_context, options) => {
      started.resolve();
      if (options?.signal?.aborted) aborted.resolve();
      else options?.signal?.addEventListener("abort", () => aborted.resolve(), { once: true });
      await aborted.promise;
      return fauxAssistantMessage("", { stopReason: "aborted" });
    },
  ]);
  try {
    const response = await fetch(`${base}/v1/patient-turn`, { method: "POST", body: JSON.stringify(body) });
    await started.promise;
    await response.body!.cancel();
    await Promise.race([
      aborted.promise,
      new Promise<never>((_resolve, reject) => {
        const timeout = setTimeout(() => reject(new Error("Disconnect did not cancel the provider")), 1500);
        timeout.unref();
      }),
    ]);
    assert.equal(faux.state.callCount, 1);
  } finally {
    await close();
  }
});
