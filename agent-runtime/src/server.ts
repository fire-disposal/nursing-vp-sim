import { createServer, type IncomingMessage } from "node:http";
import { pathToFileURL } from "node:url";
import type { Models } from "@earendil-works/pi-ai";
import { emptyUsage, parseRequest, RuntimeError } from "./protocol.ts";
import { patientModels, runPatientTurn } from "./runtime.ts";

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of request) {
    size += chunk.length;
    if (size > 4 * 1024 * 1024) throw new RuntimeError("invalid_request", "Request body exceeds 4 MiB.");
    chunks.push(chunk);
  }
  try {
    return JSON.parse(Buffer.concat(chunks).toString("utf8"));
  } catch {
    throw new RuntimeError("invalid_request", "Request body must be valid JSON.");
  }
}

export function createRuntimeServer(models: Models = patientModels()) {
  return createServer(async (request, response) => {
    if (request.method === "GET" && request.url === "/health") {
      response.writeHead(200, { "content-type": "application/json" }).end('{"status":"ok"}');
      return;
    }
    if (request.method !== "POST" || request.url !== "/v1/patient-turn") {
      response.writeHead(404).end();
      return;
    }
    const cancelled = new AbortController();
    response.once("close", () => cancelled.abort());
    try {
      const turn = parseRequest(await readJson(request));
      response.writeHead(200, { "content-type": "application/x-ndjson", "cache-control": "no-store" });
      await runPatientTurn(
        turn,
        models,
        async (event) => {
          if (response.destroyed) return;
          await new Promise<void>((resolve) => response.write(`${JSON.stringify(event)}\n`, () => resolve()));
        },
        cancelled.signal,
      );
      response.end();
    } catch (error) {
      if (response.destroyed) return;
      const problem =
        error instanceof RuntimeError ? error : new RuntimeError("runtime_error", "Patient runtime failed.");
      if (!response.headersSent)
        response.writeHead(problem.code === "invalid_request" ? 400 : 500, {
          "content-type": "application/json",
          "cache-control": "no-store",
        });
      response.end(
        JSON.stringify({ type: "error", code: problem.code, message: problem.message, usage: emptyUsage() }),
      );
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const server = createRuntimeServer();
  const host = process.env.AGENT_RUNTIME_HOST || "127.0.0.1";
  const port = Number(process.env.AGENT_RUNTIME_PORT || 3001);
  server.listen(port, host, () => console.info(`Patient agent runtime listening on ${host}:${port}`));
  process.once("SIGTERM", () => server.close());
  process.once("SIGINT", () => server.close());
}
