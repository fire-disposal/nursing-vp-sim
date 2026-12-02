# Patient agent runtime

Requires Node 24. Install from the repository root, then run `pnpm --filter @vp/agent-runtime dev`.
The development listener defaults to `127.0.0.1:3001`; `AGENT_RUNTIME_HOST` and
`AGENT_RUNTIME_PORT` override it. Build the container from the repository root with
`docker build -f agent-runtime/Dockerfile .`. Keep the service on the backend's private
network: it accepts model credentials and patient context and does not authenticate browsers.

`POST /v1/patient-turn` returns NDJSON. HTTP 200 starts the stream; only its final
`result` event means the Agent produced a complete reply. An `error`, a disconnected
stream, or no terminal event is a failed turn. Disconnect cancels the Pi request.
Python owns authorization, idempotency, disclosure validation, usage recording and the
database commit. Intermediate text is unvalidated model output and must stay buffered
until Python accepts the result. Thought content is never emitted.

`usage` follows Pi's native shape. Its `cost` values are USD catalog estimates unless
`totalFromProvider` says otherwise; they must not be written into existing CNY cost
columns as if they were the same unit.

Each request supplies its existing model profile's provider, catalog model ID, optional
base URL and API key. Credentials are passed to Pi per request, without changing a shared
provider or saving another credential store. The selected catalog's context window and
output limit determine the input budget. Input estimates use UTF-8 bytes plus message
framing as a conservative bound, so Chinese history may be trimmed earlier than an exact
provider tokenizer would require. Only old complete rounds are removed; system facts,
tool declarations and the current input remain intact. Oversized fixed context fails
explicitly. No summarization model call runs.

Pi is pinned to 1.7.0. Its `Agent` executes the `respond_patient` result tool;
`terminate: true` ends that tool batch without another model call. Invalid or missing
results fail the turn rather than starting a repair loop. See the official
[Agent API](https://github.com/earendil-works/pi/tree/v1.7.0/packages/agent) and
[provider API](https://github.com/earendil-works/pi/tree/v1.7.0/packages/ai).

`pnpm --filter @vp/agent-runtime test` uses Pi's in-memory faux provider and local HTTP
only. It does not need an API key or make paid model calls.
