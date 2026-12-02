"""Stream retries must never append a new answer to an already delivered prefix."""

from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from infra.llm.client import LLMClient


@pytest.fixture
def client(monkeypatch):
    instance = LLMClient(http=Mock(), router=Mock(), log_worker=Mock())
    instance._router.report_result = AsyncMock()
    instance._recorder = Mock()
    instance.call = AsyncMock(return_value="batch fallback")
    monkeypatch.setattr("infra.llm.client.backoff_delay", lambda attempt: 0)
    return instance


@pytest.mark.parametrize("reasoning_only", [False, True])
async def test_disconnect_after_output_does_not_retry_or_fallback(client, reasoning_only):
    attempts = 0
    error = httpx.ReadError("stream disconnected")
    reasoning = AsyncMock()

    async def stream(*args, on_reasoning=None, **kwargs):
        nonlocal attempts
        attempts += 1
        if reasoning_only:
            await on_reasoning("partial reasoning")
        else:
            yield "partial answer"
        raise error

    client._do_stream = stream
    response = client.stream([], purpose="scoring", on_reasoning=reasoning)
    chunks = [] if reasoning_only else [await anext(response)]
    with pytest.raises(httpx.ReadError) as caught:
        await anext(response)

    assert caught.value is error
    assert attempts == 1
    assert chunks == ([] if reasoning_only else ["partial answer"])
    assert reasoning.await_count == int(reasoning_only)
    client.call.assert_not_awaited()
    client._recorder.record_success.assert_not_called()
    assert client._recorder.record_failure.call_args.args[0].error_type == "stream_interrupted"


@pytest.mark.parametrize("status_code", [None, 503])
async def test_failure_before_output_can_retry(client, status_code):
    attempts = 0

    async def stream(messages, state, *args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            if status_code is None:
                raise httpx.ReadError("no output yet")
            request = httpx.Request("POST", "https://provider.invalid/chat")
            response = httpx.Response(status_code, request=request)
            raise httpx.HTTPStatusError("temporarily unavailable", request=request, response=response)
        state.usage = {"prompt_tokens": 1, "completion_tokens": 2}
        yield "complete answer"

    client._do_stream = stream
    chunks = [chunk async for chunk in client.stream([], purpose="patient_chat", max_retries=1)]

    assert chunks == ["complete answer"]
    assert attempts == 2
    client.call.assert_not_awaited()
    client._recorder.record_success.assert_called_once()
    client._recorder.record_failure.assert_not_called()
