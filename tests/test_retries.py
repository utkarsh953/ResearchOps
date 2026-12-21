"""T2.4: retries (only for temporary errors) and the concurrency cap, with mocked HTTP.
The wait between attempts is patched to zero, so these tests don't sleep."""
import asyncio

import anthropic
import httpx2
import pytest
from pydantic import BaseModel
from tenacity import wait_none

from conftest import anthropic_message, api_error
from researchops.llm.gateway import MAX_ATTEMPTS, LLMGateway


class Queries(BaseModel):
    queries: list[str]


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(LLMGateway, "RETRY_WAIT", wait_none())


OK = anthropic_message("finally")


async def call(gw):
    return await gw.complete(task="write", agent="writer", system="s", user="q")


async def test_429_then_200_succeeds_with_two_requests(mock_anthropic):
    # Acceptance (T2.4): a rate limit is temporary, so the gateway tries again.
    mock = mock_anthropic([api_error(429, "rate_limit_error"), OK])
    res = await call(LLMGateway(client=mock.client))
    assert res.text == "finally"
    assert len(mock.requests) == 2


async def test_400_is_not_retried(mock_anthropic):
    # Acceptance (T2.4): a bad request is our bug; retrying would fail 4 times the same way.
    mock = mock_anthropic([api_error(400, "invalid_request_error"), OK])
    with pytest.raises(anthropic.BadRequestError):
        await call(LLMGateway(client=mock.client))
    assert len(mock.requests) == 1


async def test_401_is_not_retried(mock_anthropic):
    mock = mock_anthropic([api_error(401, "authentication_error"), OK])
    with pytest.raises(anthropic.AuthenticationError):
        await call(LLMGateway(client=mock.client))
    assert len(mock.requests) == 1


async def test_overloaded_529_gives_up_after_max_attempts(mock_anthropic, monkeypatch):
    # One model only (both settings the same), so no fallback: 4 attempts, then give up.
    # The fallback after those 4 is tested in test_fallback.py (T2.5).
    from researchops.config import get_settings
    monkeypatch.setenv("MODEL_FAST", "claude-sonnet-5-5")
    get_settings.cache_clear()
    mock = mock_anthropic([api_error(529, "overloaded_error")])        # repeats forever
    with pytest.raises(anthropic.InternalServerError):                  # OverloadedError is one
        await call(LLMGateway(client=mock.client))
    assert len(mock.requests) == MAX_ATTEMPTS == 4


async def test_network_error_is_retried(mock_anthropic):
    mock = mock_anthropic([httpx2.ConnectError("connection refused"), OK])
    res = await call(LLMGateway(client=mock.client))
    assert res.text == "finally" and len(mock.requests) == 2


async def test_structured_calls_are_retried_too(mock_anthropic):
    mock = mock_anthropic([api_error(503), anthropic_message('{"queries": ["a"]}')])
    q = await LLMGateway(client=mock.client).complete_structured(
        task="plan", agent="planner", system="s", user="q", schema=Queries)
    assert q.queries == ["a"] and len(mock.requests) == 2


async def test_cut_off_structured_answer_is_not_retried(mock_anthropic):
    # A cut-off isn't a temporary error: asking again with the same limit would cut off again.
    mock = mock_anthropic(anthropic_message('{"queries": ["a"]}', stop_reason="max_tokens"))
    with pytest.raises(ValueError, match="max_tokens"):
        await LLMGateway(client=mock.client).complete_structured(
            task="plan", agent="planner", system="s", user="q", schema=Queries)
    assert len(mock.requests) == 1


async def test_at_most_four_calls_in_flight(mock_anthropic):
    # llm_max_concurrency defaults to 4: of 10 calls started together, only 4 run at a time.
    mock = mock_anthropic(OK, delay=0.02)
    gw = LLMGateway(client=mock.client)
    results = await asyncio.gather(*(call(gw) for _ in range(10)))
    assert len(results) == 10 and len(mock.requests) == 10
    assert mock.peak == 4


async def test_cap_follows_the_setting(mock_anthropic, monkeypatch):
    from researchops.config import get_settings
    monkeypatch.setenv("LLM_MAX_CONCURRENCY", "2")
    get_settings.cache_clear()
    mock = mock_anthropic(OK, delay=0.02)
    gw = LLMGateway(client=mock.client)
    await asyncio.gather(*(call(gw) for _ in range(6)))
    assert mock.peak == 2


async def test_each_retry_logs_a_warning(mock_anthropic, caplog):
    mock = mock_anthropic([api_error(429, "rate_limit_error"), api_error(529, "overloaded_error"), OK])
    with caplog.at_level("WARNING", logger="researchops.llm.gateway"):
        await call(LLMGateway(client=mock.client))
    retries = [r.getMessage() for r in caplog.records if r.getMessage().startswith("retrying")]
    assert retries[0].startswith("retrying writer/write after RateLimitError (attempt 1 of 4")
    assert retries[1].startswith("retrying writer/write after OverloadedError (attempt 2 of 4")
