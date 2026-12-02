"""LLMClient — unified entry point for LLM API calls.

Consolidates call_llm / call_llm_stream / call_llm_json from
the old services/llm/service.py into a single class with shared
retry, rate-limiting, and logging logic.
"""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from core.exceptions import LLMParseError, NoProviderAvailable
from core.statuses import LLMCallStatus
from infra.llm.call_recorder import CallMeta, CallRecorder
from infra.llm.circuit import async_retry, backoff_delay

from .logging import LogWorker
from .parsing import safe_parse_json
from .router import ProfileRouter

log = logging.getLogger(__name__)


@dataclass
class CallContext:
    """Metadata for a single LLM call — user, record, case context."""

    purpose: str = "other"
    user_id: int | None = None
    record_id: int | None = None
    case_id: int | None = None
    log_meta: dict | None = None
    #: 输出字段：调用完成后由客户端回填本次 token 用量，供调用方透出成本（如病例生成）。
    usage: dict | None = None


@dataclass
class _CallState:
    """Internal state built per-call from config + context."""

    _config: object = field(default=None, repr=False)
    provider_name: str = "deepseek"
    model: str = "unknown"
    config_id: int | None = None
    api_key: str = ""
    base_url: str = ""
    price_input: float = 0.0
    price_output: float = 0.0
    usage: dict | None = None
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    #: 供应商给出的结束原因（``stop`` / ``length`` / …）。**截断的唯一可靠信号**：
    #: 没有它就只能靠 JSON 形状猜"模型说完了"还是"被输出上限切断"。
    finish_reason: str = ""


@dataclass
class _CallResult:
    """Result of a single LLM HTTP call."""

    content: str = ""
    usage: dict = field(default_factory=dict)
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0


class LLMClient:
    """Unified LLM caller with retry, concurrency limiting, and logging."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        router: ProfileRouter,
        log_worker: LogWorker,
        metrics=None,
    ):
        self._http = http
        self._router = router
        self._log_worker = log_worker
        self._metrics = metrics
        self._recorder = CallRecorder(log_worker, metrics)
        from core.config import LLM_WORKER_COUNT
        from infra.llm.profile import PROFILES

        _divisor = max(1, LLM_WORKER_COUNT)
        self._semaphores: dict[str, asyncio.Semaphore] = {
            p: asyncio.Semaphore(max(1, pf.semaphore // _divisor)) for p, pf in PROFILES.items()
        }
        self._default_sem = asyncio.Semaphore(max(1, 500 // _divisor))

    # ── Public API ──

    def _sem_for(self, purpose: str) -> asyncio.Semaphore:
        for prefix in sorted(self._semaphores, key=len, reverse=True):
            if purpose.startswith(prefix):
                return self._semaphores[prefix]
        return self._default_sem

    async def call(
        self,
        messages: list[dict],
        *,
        purpose: str,
        temperature: float = 0.7,
        max_tokens: int = 512,
        timeout: int = 30,
        max_retries: int = 2,
        response_format: dict | None = None,
        ctx: CallContext | None = None,
    ) -> str:
        ctx = ctx or CallContext(purpose=purpose)
        state = _CallState()
        request_text = " ".join(m.get("content", "") for m in messages)
        t0 = time.perf_counter()

        async def _attempt() -> _CallResult:
            return await self._do_call(messages, state, purpose, temperature, max_tokens, timeout, response_format, ctx)

        try:
            result = await async_retry(_attempt, max_retries=max_retries, purpose=purpose)
            meta = CallMeta(
                purpose=purpose,
                model=state.model,
                temperature=temperature,
                max_tokens=max_tokens,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                status=LLMCallStatus.SUCCESS,
                request_text=request_text,
                response_text=result.content,
                usage=result.usage or None,
                meta=ctx.log_meta,
                config_id=state.config_id,
                provider_name=state.provider_name,
                price_input=state.price_input,
                price_output=state.price_output,
                cache_hit_tokens=result.cache_hit_tokens,
                cache_miss_tokens=result.cache_miss_tokens,
                user_id=ctx.user_id,
                record_id=ctx.record_id,
                case_id=ctx.case_id,
            )
            ctx.usage = result.usage or None
            self._recorder.record_success(meta)
            return result.content
        except Exception:
            meta = CallMeta(
                purpose=purpose,
                model=state.model,
                temperature=temperature,
                max_tokens=max_tokens,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                status=LLMCallStatus.FAILED,
                error_type="all_providers_failed",
                request_text=request_text,
                meta=ctx.log_meta,
                config_id=state.config_id,
                provider_name=state.provider_name,
                price_input=state.price_input,
                price_output=state.price_output,
                user_id=ctx.user_id,
                record_id=ctx.record_id,
                case_id=ctx.case_id,
            )
            log.exception("LLM call failed: purpose=%s latency=%dms", purpose, meta.latency_ms)
            self._recorder.record_failure(meta)
            raise

    async def stream(
        self,
        messages: list[dict],
        *,
        purpose: str,
        temperature: float = 0.7,
        max_tokens: int = 512,
        timeout: int = 30,
        max_retries: int = 2,
        response_format: dict | None = None,
        ctx: CallContext | None = None,
        on_reasoning: Callable[[str], Awaitable[None]] | None = None,
        on_finish: Callable[[str], Awaitable[None]] | None = None,
        enable_thinking: bool = False,
    ) -> AsyncIterator[str]:
        """Send a streaming chat completion and yield content chunks.

        If *on_reasoning* is provided, reasoning_content chunks are passed
        to it instead of being yielded.  If *enable_thinking* is True,
        reasoning_effort=high and thinking={type:enabled} are added to the
        request body (DeepSeek thinking mode).

        If *on_finish* is provided, it receives the provider's ``finish_reason``
        once the stream ends —— 调用方据此区分"模型说完了"与"被输出上限切断"。
        自动重试仅发生在首次输出之前；已交付的正文或推理片段不能撤回重放。
        """
        ctx = ctx or CallContext(purpose=purpose)
        request_text = " ".join(m.get("content", "") for m in messages)
        full_reply: list[str] = []
        t0 = time.perf_counter()
        state = _CallState()
        output_started = False
        stream_error: Exception | None = None

        async def forward_reasoning(chunk: str) -> None:
            nonlocal output_started
            output_started = True
            if on_reasoning is not None:
                await on_reasoning(chunk)

        for attempt in range(max_retries + 1):
            state = _CallState()
            full_reply = []
            try:
                async for chunk in self._do_stream(
                    messages,
                    state,
                    purpose,
                    temperature,
                    max_tokens,
                    timeout,
                    response_format,
                    ctx,
                    on_reasoning=forward_reasoning if on_reasoning is not None else None,
                    enable_thinking=enable_thinking,
                ):
                    full_reply.append(chunk)
                    output_started = True
                    yield chunk
                latency_ms = int((time.perf_counter() - t0) * 1000)
                total_text = "".join(full_reply)
                usage = state.usage or {}
                prompt_tokens = usage.get("prompt_tokens")
                completion_tokens = usage.get("completion_tokens")
                if prompt_tokens is None or completion_tokens is None:
                    from infra.llm.token_counter import estimate_tokens

                    prompt_tokens = estimate_tokens(request_text or "")
                    completion_tokens = estimate_tokens(total_text or "")
                else:
                    prompt_tokens = prompt_tokens or 0
                    completion_tokens = completion_tokens or 0
                total_tokens = usage.get("total_tokens") or (prompt_tokens + completion_tokens)
                await self._router.report_result(
                    state._config,
                    success=True,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency_ms,
                    error=None,
                )
                self._recorder.record_success(
                    CallMeta(
                        purpose=purpose,
                        model=state.model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        latency_ms=latency_ms,
                        status=LLMCallStatus.SUCCESS,
                        request_text=request_text,
                        response_text=total_text,
                        usage=usage or None,
                        meta=ctx.log_meta,
                        config_id=state.config_id,
                        provider_name=state.provider_name,
                        price_input=state.price_input,
                        price_output=state.price_output,
                        cache_hit_tokens=state.cache_hit_tokens,
                        cache_miss_tokens=state.cache_miss_tokens,
                        user_id=ctx.user_id,
                        record_id=ctx.record_id,
                        case_id=ctx.case_id,
                    )
                )
                if state.finish_reason == "length":
                    # 输出被上限切断：这是"截断"的**确证**，而不是从 JSON 形状推测
                    log.warning(
                        "LLM 输出被长度上限截断: purpose=%s model=%s completion_tokens=%s max_tokens=%s",
                        purpose,
                        state.model,
                        usage.get("completion_tokens"),
                        max_tokens,
                    )
                if on_finish is not None and state.finish_reason:
                    await on_finish(state.finish_reason)
                return
            except (
                httpx.TimeoutException,
                httpx.ConnectError,
                httpx.RemoteProtocolError,
                httpx.ReadError,
                httpx.HTTPStatusError,
            ) as e:
                if isinstance(e, httpx.HTTPStatusError) and e.response.status_code not in (429, 500, 502, 503, 504):
                    raise
                # _do_stream 已上报 provider 失败；交付过片段后不再重试或切到整段兜底。
                stream_error = e
                if output_started or attempt >= max_retries:
                    break
                await asyncio.sleep(backoff_delay(attempt))

        latency_ms = int((time.perf_counter() - t0) * 1000)
        if not output_started:
            try:
                content = await self.call(
                    messages,
                    purpose=purpose,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=timeout,
                    max_retries=0,
                    response_format=response_format,
                    ctx=ctx,
                )
                yield content
                return
            except Exception:
                log.exception("Stream fallback batch call also failed: purpose=%s", purpose)
        self._recorder.record_failure(
            CallMeta(
                purpose=purpose,
                model=state.model,
                temperature=temperature,
                max_tokens=max_tokens,
                latency_ms=latency_ms,
                status=LLMCallStatus.FAILED,
                error_type="stream_interrupted" if output_started else "all_providers_failed",
                request_text=request_text,
                meta=ctx.log_meta,
                config_id=state.config_id,
                provider_name=state.provider_name,
                price_input=state.price_input,
                price_output=state.price_output,
                user_id=ctx.user_id,
                record_id=ctx.record_id,
                case_id=ctx.case_id,
            )
        )
        if output_started and stream_error is not None:
            raise stream_error
        raise NoProviderAvailable(f"purpose={purpose}")

    async def call_json(
        self,
        messages: list[dict],
        *,
        purpose: str,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        timeout: int = 120,
        max_retries: int = 3,
        response_format: dict | None = None,
        ctx: CallContext | None = None,
    ) -> dict:
        """call() + safe JSON parse. Raises LLMParseError on failure."""
        text = await self.call(
            messages,
            purpose=purpose,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            max_retries=max_retries,
            response_format=response_format,
            ctx=ctx,
        )
        try:
            return safe_parse_json(text)
        except (json.JSONDecodeError, ValueError) as e:
            raise LLMParseError(f"purpose={purpose}: {e!s}") from e

    # ── Internal ──

    async def _select_config(self, purpose: str) -> _CallState:
        """Select a profile from the router and build call state."""
        from infra.llm.profile import get_model

        config = self._router.select(purpose)
        api_key = self._router.get_api_key(config)

        state = _CallState()
        state._config = config
        state.api_key = api_key
        state.model = getattr(config, "model_override", None) or get_model(purpose)
        state.config_id = config.id

        state.provider_name = getattr(config, "label", None) or "deepseek"
        state.base_url = getattr(config, "base_url", "") or "https://api.deepseek.com"
        state.price_input = float(getattr(config, "price_input_per_1m", 0) or 0)
        state.price_output = float(getattr(config, "price_output_per_1m", 0) or 0)

        return state

    async def _do_call(
        self,
        messages,
        state,
        purpose,
        temperature,
        max_tokens,
        timeout,
        response_format,
        ctx,
    ) -> _CallResult:
        """Single HTTP call attempt."""
        new_state = await self._select_config(purpose)
        self._copy_state(new_state, state)

        payload: dict = {
            "model": state.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if ctx and ctx.record_id:
            payload["user"] = str(ctx.record_id)
        if response_format:
            payload["response_format"] = response_format
        # thinking 显式关闭（flash-0731 默认开启）：非评分链走非推理模式。
        # 评分链经 stream() 路径传 enable_thinking=True，不经过此处。
        payload["thinking"] = {"type": "disabled"}

        t0 = time.perf_counter()
        try:
            async with asyncio.timeout(timeout + 10):
                async with self._sem_for(purpose):
                    resp = await self._http.post(
                        f"{state.base_url}/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {state.api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                        timeout=httpx.Timeout(timeout, connect=15.0),
                    )
            resp.raise_for_status()
            data = resp.json()
            msg = data["choices"][0]["message"]
            content = msg.get("content", "") or ""
            latency_ms = int((time.perf_counter() - t0) * 1000)

            usage = data.get("usage", {})
            state.usage = usage
            state.cache_hit_tokens = usage.get("prompt_cache_hit_tokens", 0) or 0
            state.cache_miss_tokens = usage.get("prompt_cache_miss_tokens", 0) or 0
            prompt_tokens = usage.get("prompt_tokens", 0) or 0
            completion_tokens = usage.get("completion_tokens", 0) or 0
            total_tokens = usage.get("total_tokens", 0) or prompt_tokens + completion_tokens
            await self._router.report_result(
                state._config,
                success=True,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
                error=None,
            )
            return _CallResult(
                content=content,
                usage=usage,
                cache_hit_tokens=state.cache_hit_tokens,
                cache_miss_tokens=state.cache_miss_tokens,
            )
        except Exception as e:
            error_str = self._describe_llm_error(e)
            log.error("_do_call HTTP/post-parse failure: purpose=%s model=%s error=%s", purpose, state.model, error_str)
            await self._router.report_result(
                state._config,
                success=False,
                error=error_str,
            )
            raise

    async def _do_stream(
        self,
        messages,
        state,
        purpose,
        temperature,
        max_tokens,
        timeout,
        response_format,
        ctx,
        *,
        on_reasoning=None,
        enable_thinking=False,
    ) -> AsyncIterator[str]:
        """Single streaming HTTP attempt — yields content chunks.

        If *on_reasoning* is set, reasoning_content is passed to it instead
        of being yielded.  If *enable_thinking* is True, reasoning_effort
        and thinking headers are added (DeepSeek thinking mode).
        """
        new_state = await self._select_config(purpose)
        self._copy_state(new_state, state)

        payload = {
            "model": state.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if enable_thinking:
            payload["reasoning_effort"] = "high"
            payload["thinking"] = {"type": "enabled"}
        else:
            # V4-Flash-0731 起 thinking 默认开启：未显式启用时必须显式关闭，
            # 否则 enable_thinking=False 的用途（patient_chat/emotion…）会静默
            # 进入推理模式——延迟、成本、温度语义全部漂移。
            payload["thinking"] = {"type": "disabled"}
        if response_format:
            payload["response_format"] = response_format
        if ctx and ctx.record_id:
            payload["user"] = str(ctx.record_id)

        try:
            async with asyncio.timeout(timeout + 10):
                async with self._sem_for(purpose):
                    async with self._http.stream(
                        "POST",
                        f"{state.base_url}/v1/chat/completions",
                        headers={
                            "Authorization": f"Bearer {state.api_key}",
                            "Content-Type": "application/json",
                        },
                        json=payload,
                        timeout=httpx.Timeout(timeout, connect=15.0),
                    ) as resp:
                        resp.raise_for_status()
                        last_obj = None
                        async for line in resp.aiter_lines():
                            if line.startswith("data: "):
                                raw = line[6:]
                                if raw == "[DONE]":
                                    break
                                try:
                                    obj = json.loads(raw)
                                    last_obj = obj
                                    finish = obj["choices"][0].get("finish_reason")
                                    if finish:
                                        state.finish_reason = str(finish)
                                    delta = obj["choices"][0].get("delta", {})
                                    reasoning = delta.get("reasoning_content", "")
                                    if reasoning and on_reasoning:
                                        await on_reasoning(reasoning)
                                    content = delta.get("content", "") or ""
                                    if content:
                                        yield content
                                except (json.JSONDecodeError, KeyError, IndexError):
                                    log.debug("SSE chunk parse skipped: %s", raw[:120])
                        # Extract usage from last SSE chunk (some providers include it)
                        if last_obj and "usage" in last_obj:
                            state.usage = last_obj["usage"]
                            state.cache_hit_tokens = last_obj["usage"].get("prompt_cache_hit_tokens", 0) or 0
                            state.cache_miss_tokens = last_obj["usage"].get("prompt_cache_miss_tokens", 0) or 0
        except Exception as e:
            error_str = self._describe_llm_error(e)
            log.error("_do_stream failure: purpose=%s model=%s error=%s", purpose, state.model, error_str)
            await self._router.report_result(
                state._config,
                success=False,
                error=error_str,
            )
            raise

    @staticmethod
    def _describe_llm_error(e: Exception) -> str:
        """Enrich provider HTTP errors with status code + response body snippet.

        router.report_result() 据此分类 402 (余额不足) / 429 / 5xx (容量波动)：
        httpx str(e) 不含响应体，DeepSeek 的 "Insufficient Balance" 等错误信息
        只在 body 里，必须带上才能可靠区分"钱花光了"和"官方承载能力下降"。
        """
        if isinstance(e, httpx.HTTPStatusError):
            body = ""
            try:
                body = (e.response.text or "")[:200]
            except Exception:
                pass
            return f"HTTP {e.response.status_code} {body}".strip()
        return str(e)

    @staticmethod
    def _copy_state(src: _CallState, dst: _CallState) -> None:
        dst._config = src._config
        dst.provider_name = src.provider_name
        dst.model = src.model
        dst.config_id = src.config_id
        dst.api_key = src.api_key
        dst.base_url = src.base_url
        dst.price_input = src.price_input
        dst.price_output = src.price_output
        dst.usage = src.usage
