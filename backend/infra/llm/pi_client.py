"""Internal Pi patient-agent transport; durable training state stays in Python.

Only the final structured result is a patient reply. Text/tool lifecycle events
are diagnostic, and an interrupted stream never becomes a successful turn.
Provider routing, credentials, budgets and usage logs reuse the existing owners.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx

from core.config import AGENT_RUNTIME_URL, LLM_WORKER_COUNT
from core.statuses import LLMCallStatus
from infra.llm.call_recorder import CallMeta, CallRecorder
from infra.llm.client import CallContext
from infra.llm.profile import PROFILES

PURPOSE = "patient_turn"


class PatientAgentError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class PiPatientClient:
    def __init__(self, *, http: httpx.AsyncClient, router, log_worker, metrics=None, base_url=AGENT_RUNTIME_URL):
        self._http = http
        self._router = router
        self._recorder = CallRecorder(log_worker, metrics)
        self._base_url = base_url.rstrip("/")
        self._semaphore = asyncio.Semaphore(max(1, PROFILES[PURPOSE].semaphore // max(1, LLM_WORKER_COUNT)))

    async def run(
        self,
        *,
        turn_id: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        thinking_level: str,
        ctx: CallContext,
    ) -> dict[str, Any]:
        profile = PROFILES[PURPOSE]
        config = self._router.select(PURPOSE)
        provider = getattr(config, "provider", None) or "deepseek"
        model = config.model_override or profile.model
        request_body = {
            "turn_id": turn_id,
            "system_prompt": system_prompt,
            "messages": messages,
            "model": {"provider": provider, "id": model},
            "auth": {"api_key": self._router.get_api_key(config)},
            "max_tokens": profile.max_tokens,
            "temperature": profile.temperature,
            "thinking_level": thinking_level,
        }
        if config.base_url:
            request_body["model"]["base_url"] = config.base_url
        t0 = time.perf_counter()
        final: dict[str, Any] | None = None
        terminal: dict[str, Any] | None = None
        error_code: str | None = None
        cancelled = False
        try:
            async with (
                self._semaphore,
                asyncio.timeout(profile.timeout),
                self._http.stream(
                    "POST", f"{self._base_url}/v1/patient-turn", json=request_body, timeout=profile.timeout
                ) as response,
            ):
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if not isinstance(event, dict) or event.get("turn_id") != turn_id:
                        raise PatientAgentError("invalid_runtime_event")
                    if event.get("type") not in {"result", "error"}:
                        continue
                    if terminal is not None:
                        raise PatientAgentError("duplicate_runtime_result")
                    terminal = event
                    if event["type"] == "error":
                        raise PatientAgentError(str(event.get("code") or "runtime_error"))
                    if not isinstance(event.get("reply"), str) or not event["reply"].strip():
                        raise PatientAgentError("empty_reply")
                    if not isinstance(event.get("disclosed_findings"), list):
                        raise PatientAgentError("invalid_patient_result")
                    final = event
            if final is None:
                raise PatientAgentError("incomplete_runtime_stream")
            return final
        except asyncio.CancelledError:
            cancelled = True
            error_code = "cancelled"
            raise
        except PatientAgentError as exc:
            error_code = exc.code
            raise
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            error_code = "runtime_unavailable"
            raise PatientAgentError(error_code) from exc
        finally:
            # Pi counts non-cached input separately; existing CNY accounting expects
            # all input tokens. Keep Pi's USD catalogue estimate as named metadata.
            raw_usage = (terminal or {}).get("usage") or {}
            input_tokens = sum(int(raw_usage.get(key) or 0) for key in ("input", "cacheRead", "cacheWrite"))
            output_tokens = int(raw_usage.get("output") or 0)
            usage = {
                "prompt_tokens": input_tokens,
                "completion_tokens": output_tokens,
                "total_tokens": int(raw_usage.get("totalTokens") or input_tokens + output_tokens),
            }
            ctx.usage = usage
            meta = CallMeta(
                purpose=PURPOSE,
                model=model,
                temperature=profile.temperature,
                max_tokens=profile.max_tokens,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                status=LLMCallStatus.FAILED if error_code else LLMCallStatus.SUCCESS,
                error_type=error_code,
                request_text=system_prompt + "\n" + "\n".join(item["content"] for item in messages),
                response_text=final["reply"] if final and not error_code else "",
                usage=usage,
                meta={
                    "runtime": "pi",
                    "turn_id": turn_id,
                    "thinking_level": thinking_level,
                    "context": (terminal or {}).get("context"),
                    "pi_cost_usd": raw_usage.get("cost"),
                },
                config_id=config.id if config.id > 0 else None,
                provider_name=provider,
                price_input=float(getattr(config, "price_input_per_1m", 0) or 0),
                price_output=float(getattr(config, "price_output_per_1m", 0) or 0),
                cache_hit_tokens=int(raw_usage.get("cacheRead") or 0),
                cache_miss_tokens=int(raw_usage.get("input") or 0) + int(raw_usage.get("cacheWrite") or 0),
                user_id=ctx.user_id,
                record_id=ctx.record_id,
                case_id=ctx.case_id,
            )
            if error_code:
                self._recorder.record_failure(meta)
            else:
                self._recorder.record_success(meta)
            # Bad case context/model configuration and a disconnected browser are
            # not provider failures. Bill measured usage even if the turn failed.
            provider_used = error_code is None or error_code == "provider_error" or usage["total_tokens"] > 0
            if provider_used and (not cancelled or usage["total_tokens"] > 0):
                await self._router.report_result(
                    config,
                    success=error_code != "provider_error",
                    **usage,
                    model=model,
                    latency_ms=meta.latency_ms,
                    cache_hit_tokens=meta.cache_hit_tokens,
                    error=str((terminal or {}).get("message") or error_code),
                )
