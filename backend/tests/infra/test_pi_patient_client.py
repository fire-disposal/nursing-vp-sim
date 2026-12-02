"""Pi transport contracts without invoking an external model."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from infra.llm.client import CallContext
from infra.llm.pi_client import PatientAgentError, PiPatientClient
from infra.llm.token_counter import estimate_cost_cny


def client_for(handler):
    router = Mock()
    router.select.return_value = SimpleNamespace(
        id=1,
        provider="anthropic",
        model_override="claude-sonnet-4-5",
        base_url="",
        price_input_per_1m=20,
        price_output_per_1m=100,
    )
    router.get_api_key.return_value = "private-test-key"
    router.report_result = AsyncMock()
    logs = Mock()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return PiPatientClient(http=http, router=router, log_worker=logs), http, router, logs


def result(**extra):
    return {
        "type": "result",
        "turn_id": "turn-1",
        "reply": "我有些喘。",
        "disclosed_findings": [],
        "usage": {
            "input": 100,
            "output": 20,
            "cacheRead": 40,
            "cacheWrite": 10,
            "totalTokens": 170,
            "cost": {"total": 0.123},
        },
        "context": {"dropped_messages": 2},
        **extra,
    }


async def run(client):
    return await client.run(
        turn_id="turn-1",
        system_prompt="患者预设",
        messages=[{"role": "user", "content": "哪里不舒服？"}],
        thinking_level="low",
        ctx=CallContext(user_id=1, record_id=2, case_id=3),
    )


@pytest.mark.asyncio
async def test_native_provider_credentials_and_actual_usage_have_one_owner():
    def handler(request):
        payload = json.loads(request.content)
        assert payload["model"] == {"provider": "anthropic", "id": "claude-sonnet-4-5"}
        assert payload["auth"] == {"api_key": "private-test-key"}
        assert payload["thinking_level"] == "low"
        return httpx.Response(200, text=json.dumps(result()) + "\n")

    client, http, router, logs = client_for(handler)
    async with http:
        assert (await run(client))["reply"] == "我有些喘。"
    logged = logs.enqueue.call_args.kwargs
    assert "private-test-key" not in repr(logged)
    assert logged["provider_name"] == "anthropic"
    assert logged["usage"] == {"prompt_tokens": 150, "completion_tokens": 20, "total_tokens": 170}
    assert logged["meta"]["pi_cost_usd"] == {"total": 0.123}
    assert logged["meta"]["context"] == {"dropped_messages": 2}
    assert router.report_result.call_args.kwargs["model"] == "claude-sonnet-4-5"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("events", "code"),
    [
        ([{"type": "text_delta", "turn_id": "turn-1", "delta": "不是完整回复"}], "incomplete_runtime_stream"),
        ([result(), result()], "duplicate_runtime_result"),
        ([result(turn_id="different")], "invalid_runtime_event"),
        ([result(reply="")], "empty_reply"),
        ([result(type="error", code="provider_error")], "provider_error"),
    ],
)
async def test_partial_invalid_or_error_stream_never_succeeds(events, code):
    client, http, _, logs = client_for(lambda _: httpx.Response(200, text="\n".join(map(json.dumps, events))))
    async with http:
        with pytest.raises(PatientAgentError) as problem:
            await run(client)
    assert problem.value.code == code
    assert logs.enqueue.call_args.kwargs["status"] == "failed"


@pytest.mark.asyncio
async def test_cancellation_closes_runtime_stream_without_penalizing_provider():
    closed = asyncio.Event()
    reading = asyncio.Event()

    class BlockingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            reading.set()
            await asyncio.Future()
            yield b""

        async def aclose(self):
            closed.set()

    client, http, router, logs = client_for(lambda _: httpx.Response(200, stream=BlockingStream()))
    async with http:
        task = asyncio.create_task(run(client))
        await reading.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert closed.is_set()
    assert logs.enqueue.call_args.kwargs["error_type"] == "cancelled"
    router.report_result.assert_not_awaited()


def test_non_deepseek_price_uses_configured_cny_without_deepseek_cache_discount():
    assert (
        estimate_cost_cny(
            1_000_000,
            100_000,
            model="claude-sonnet-4-5",
            price_input=20,
            price_output=100,
            cache_hit_tokens=500_000,
        )
        == 30
    )


def test_native_key_is_never_selected_by_legacy_deepseek_transport(monkeypatch):
    from core import config
    from infra.llm.router import ProfileRouter

    monkeypatch.setattr(config, "DEEPSEEK_API_KEY", "")
    native = SimpleNamespace(
        id=7,
        provider="anthropic",
        status="active",
        priority=0,
        model_override="claude-sonnet-4-5",
        monthly_cost_limit=None,
    )
    router = ProfileRouter()
    router._profiles = {7: native}
    with pytest.raises(RuntimeError, match="无可用密钥"):
        router.select("scoring")
    assert router.select("patient_turn") is native


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "header", "path"),
    [
        ("deepseek", "authorization", "/v1/models"),
        ("openai", "authorization", "/v1/models"),
        ("anthropic", "x-api-key", "/v1/models"),
        ("google", "x-goog-api-key", "/v1beta/models"),
    ],
)
async def test_credential_probe_uses_native_auth_and_rejects_unauthorized(provider, header, path):
    from modules.admin.secrets import _test_secret

    def handler(request):
        assert request.url.path == path
        assert "private-test-key" in request.headers[header]
        assert "private-test-key" not in str(request.url)
        return httpx.Response(401)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        outcome = await _test_secret(SimpleNamespace(provider=provider, base_url="", api_key="private-test-key"), http)
    assert outcome["ok"] is False
    assert outcome["status_code"] == 401
