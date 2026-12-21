"""T2.5: model fallback in the gateway, with mocked HTTP and no retry waits.
Test defaults: model_smart = Sonnet 5.5, model_fast = Haiku 5.5, so task "write" tries
[Sonnet, Haiku] and task "plan" also starts with Sonnet."""
import anthropic
import pytest
from pydantic import BaseModel
from tenacity import wait_none

from conftest import anthropic_message, api_error
from researchops.llm.gateway import LLMGateway

SONNET, HAIKU = "claude-sonnet-5-5", "claude-haiku-5-5"
OVERLOADED = api_error(529, "overloaded_error")
OK = anthropic_message("from the fallback")


class Queries(BaseModel):
    queries: list[str]


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(LLMGateway, "RETRY_WAIT", wait_none())


async def write(gw):
    return await gw.complete(task="write", agent="writer", system="s", user="q")


def models_called(mock):
    return [r["model"] for r in mock.requests]


async def test_primary_529_four_times_answer_comes_from_fallback(mock_anthropic, caplog):
    # Acceptance (T2.5).
    mock = mock_anthropic(by_model={SONNET: OVERLOADED, HAIKU: OK})
    with caplog.at_level("WARNING", logger="researchops.llm.gateway"):
        res = await write(LLMGateway(client=mock.client))
    assert res.text == "from the fallback"
    assert res.model == HAIKU                                # the model that really answered
    assert models_called(mock) == [SONNET] * 4 + [HAIKU]     # 4 attempts, then 1 on the fallback
    assert "writer/write: claude-sonnet-5-5 failed (OverloadedError), falling back to " \
           "claude-haiku-5-5" in caplog.text


async def test_400_on_primary_is_raised_without_fallback(mock_anthropic):
    mock = mock_anthropic(by_model={SONNET: api_error(400, "invalid_request_error"), HAIKU: OK})
    with pytest.raises(anthropic.BadRequestError):
        await write(LLMGateway(client=mock.client))
    assert models_called(mock) == [SONNET]                   # our bug: don't hide it


async def test_both_models_failing_raises_the_last_error(mock_anthropic):
    mock = mock_anthropic(by_model={SONNET: OVERLOADED, HAIKU: api_error(429, "rate_limit_error")})
    with pytest.raises(anthropic.RateLimitError):            # the fallback's error, the last one
        await write(LLMGateway(client=mock.client))
    assert models_called(mock) == [SONNET] * 4 + [HAIKU] * 4


async def test_open_circuit_skips_primary_without_sending_a_request(mock_anthropic, caplog):
    mock = mock_anthropic(by_model={SONNET: OVERLOADED, HAIKU: OK})
    gw = LLMGateway(client=mock.client)
    with caplog.at_level("WARNING", logger="researchops.llm.gateway"):
        for _ in range(5):                                   # 5 failed calls open Sonnet's circuit
            await write(gw)
    assert gw._breaker(SONNET).state == "open"
    assert "circuit OPEN for claude-sonnet-5-5 after 5 failed calls" in caplog.text

    before = len(mock.requests)
    res = await write(gw)
    assert res.model == HAIKU
    assert models_called(mock)[before:] == [HAIKU]           # 0 requests to Sonnet: fail fast


async def test_fallback_request_gets_its_own_thinking_setting(mock_anthropic):
    # D2: Sonnet needs "between_tools", Haiku "disabled"; the wrong one is a 400.
    mock = mock_anthropic(by_model={SONNET: OVERLOADED, HAIKU: OK})
    await write(LLMGateway(client=mock.client))
    assert mock.requests[0]["thinking"] == {"type": "between_tools"}
    assert mock.requests[-1]["thinking"] == {"type": "disabled"}


async def test_same_model_twice_is_tried_once(mock_anthropic, monkeypatch):
    # With MODEL_SMART == MODEL_FAST (like the user's .env) there is no real fallback.
    from researchops.config import get_settings
    monkeypatch.setenv("MODEL_SMART", HAIKU)
    monkeypatch.setenv("MODEL_FAST", HAIKU)
    get_settings.cache_clear()
    mock = mock_anthropic(OVERLOADED)
    with pytest.raises(anthropic.InternalServerError):
        await write(LLMGateway(client=mock.client))
    assert models_called(mock) == [HAIKU] * 4                # not 8


async def test_structured_calls_fall_back_too(mock_anthropic):
    mock = mock_anthropic(by_model={SONNET: OVERLOADED,
                                    HAIKU: anthropic_message('{"queries": ["a"]}')})
    q = await LLMGateway(client=mock.client).complete_structured(
        task="plan", agent="planner", system="s", user="q", schema=Queries)
    assert q.queries == ["a"]
    assert models_called(mock) == [SONNET] * 4 + [HAIKU]


async def test_usage_tally_records_the_model_that_answered(mock_anthropic):
    # D5: the tally has one entry per successful call; failed attempts aren't billed calls.
    mock = mock_anthropic(by_model={SONNET: OVERLOADED, HAIKU: OK})
    gw = LLMGateway(client=mock.client)
    await write(gw)
    assert [(u["agent"], u["task"], u["model"], u["stop"]) for u in gw.usage] == \
        [("writer", "write", HAIKU, "end_turn")]
