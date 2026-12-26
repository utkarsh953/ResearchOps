"""T1.2: the gateway returns text, usage and stop_reason; cut-off structured output raises.
Uses a mocked HTTP transport: the real SDK runs, but nothing goes over the network."""
import pytest
from pydantic import BaseModel

from conftest import anthropic_message
from researchops.config import get_settings
from researchops.llm.gateway import LLMGateway, LLMResult


class Queries(BaseModel):
    queries: list[str]


async def test_complete_returns_text_usage_and_stop_reason(mock_anthropic):
    mock = mock_anthropic(anthropic_message("Hello report", input_tokens=42, output_tokens=7))
    gw = LLMGateway(client=mock.client)

    res = await gw.complete(task="write", agent="test", system="sys", user="question")

    assert isinstance(res, LLMResult)
    assert res.text == "Hello report"
    assert (res.input_tokens, res.output_tokens) == (42, 7)
    assert res.stop_reason == "end_turn"
    assert res.latency_ms >= 0
    # The router chose the model: "write" is a smart task -> model_smart default.
    assert res.model == "claude-sonnet-5-5"
    sent = mock.requests[0]
    assert sent["model"] == "claude-sonnet-5-5"
    assert sent["system"] == "sys"
    assert sent["messages"] == [{"role": "user", "content": "question"}]


async def test_fast_task_goes_to_fast_model(mock_anthropic):
    mock = mock_anthropic(anthropic_message("summary"))
    res = await LLMGateway(client=mock.client).complete(task="summarise", agent="t", system="s", user="u")
    assert res.model == mock.requests[0]["model"] == "claude-haiku-5-5"


async def test_complete_reports_cutoff_without_raising(mock_anthropic):
    # Plain text: a cut-off answer is still usable, so we return it and let the caller check.
    mock = mock_anthropic(anthropic_message("half a report", stop_reason="max_tokens"))
    res = await LLMGateway(client=mock.client).complete(task="write", agent="t", system="s", user="u")
    assert res.stop_reason == "max_tokens"
    assert res.text == "half a report"


async def test_complete_structured_returns_validated_model(mock_anthropic):
    mock = mock_anthropic(anthropic_message('{"queries": ["a", "b", "c"]}'))
    out = await LLMGateway(client=mock.client).complete_structured(
        task="plan", agent="t", system="s", user="u", schema=Queries)
    assert isinstance(out, Queries)
    assert out.queries == ["a", "b", "c"]


async def test_complete_structured_cutoff_broken_json_raises(mock_anthropic):
    # Structured: half a JSON object is useless, so a cut-off answer must raise.
    # Here the SDK itself fails to parse the broken JSON and raises pydantic's ValidationError,
    # which is a subclass of ValueError, before our own check runs.
    mock = mock_anthropic(anthropic_message('{"queries": ["a", "b"', stop_reason="max_tokens"))
    gw = LLMGateway(client=mock.client)
    with pytest.raises(ValueError):
        await gw.complete_structured(task="plan", agent="t", system="s", user="u", schema=Queries)


async def test_complete_structured_cutoff_valid_json_still_raises(mock_anthropic):
    # The JSON happens to parse, but stop_reason says the model was cut off, so the answer
    # may be incomplete (e.g. a list missing items). Our gateway check catches this case.
    mock = mock_anthropic(anthropic_message('{"queries": ["a"]}', stop_reason="max_tokens"))
    gw = LLMGateway(client=mock.client)
    with pytest.raises(ValueError, match="max_tokens"):
        await gw.complete_structured(task="plan", agent="t", system="s", user="u", schema=Queries)


# --- D2: thinking is off by default, with the right switch per model -------------------------
# Defaults (conftest): "write" -> model_smart = claude-sonnet-5-5, "summarise" -> claude-haiku-5-5.

async def test_haiku_gets_thinking_disabled(mock_anthropic):
    mock = mock_anthropic(anthropic_message("s"))
    await LLMGateway(client=mock.client).complete(task="summarise", agent="t", system="s", user="u")
    assert mock.requests[0]["model"] == "claude-haiku-5-5"
    assert mock.requests[0]["thinking"] == {"type": "disabled"}


async def test_sonnet_gets_between_tools_not_disabled(mock_anthropic):
    # Sonnet 5.5 rejects {"type": "disabled"} with a 400, so it must get its own off switch.
    mock = mock_anthropic(anthropic_message("r"))
    await LLMGateway(client=mock.client).complete(task="write", agent="t", system="s", user="u")
    assert mock.requests[0]["model"] == "claude-sonnet-5-5"
    assert mock.requests[0]["thinking"] == {"type": "between_tools"}


async def test_structured_calls_also_turn_thinking_off(mock_anthropic):
    # The verifier (max_tokens=400) is a structured call: it is the one that needs this most.
    mock = mock_anthropic(anthropic_message('{"queries": ["a"]}'))
    await LLMGateway(client=mock.client).complete_structured(
        task="extract", agent="t", system="s", user="u", schema=Queries)
    assert mock.requests[0]["thinking"] == {"type": "disabled"}


async def test_llm_thinking_true_sends_no_thinking_field(mock_anthropic, monkeypatch):
    monkeypatch.setenv("LLM_THINKING", "true")
    get_settings.cache_clear()
    mock = mock_anthropic(anthropic_message("r"))
    gw = LLMGateway(client=mock.client)
    await gw.complete(task="write", agent="t", system="s", user="u")
    await gw.complete(task="summarise", agent="t", system="s", user="u")
    assert all("thinking" not in body for body in mock.requests)   # model default (adaptive)


async def test_unknown_model_sends_no_thinking_field(mock_anthropic, monkeypatch):
    # No known off switch -> send nothing rather than risk a 400 on a model we haven't checked.
    monkeypatch.setenv("MODEL_FAST", "some-future-model")
    get_settings.cache_clear()
    mock = mock_anthropic(anthropic_message("s"))
    await LLMGateway(client=mock.client).complete(task="summarise", agent="t", system="s", user="u")
    assert "thinking" not in mock.requests[0]


async def test_each_call_logs_one_line_and_cut_off_is_a_warning(mock_anthropic, caplog):
    # Not in the plan: the -v log line. Sizes only, never the prompt.
    gw = LLMGateway(client=mock_anthropic(anthropic_message("ok", input_tokens=42, output_tokens=7)).client)
    with caplog.at_level("INFO", logger="researchops.llm.gateway"):
        await gw.complete(task="write", agent="writer", system="sys", user="SECRET-ISH PROMPT")
    [rec] = caplog.records
    assert rec.levelname == "INFO"
    assert "LLM writer/write model=claude-sonnet-5-5 in=42 out=7" in rec.getMessage()
    assert "SECRET-ISH PROMPT" not in caplog.text

    caplog.clear()
    gw = LLMGateway(client=mock_anthropic(anthropic_message("half", stop_reason="max_tokens")).client)
    await gw.complete(task="write", agent="writer", system="sys", user="q")
    assert caplog.records[0].levelname == "WARNING" and "stop=max_tokens" in caplog.text


async def test_usage_tally_has_one_entry_per_call(mock_anthropic):
    # D5: complete and complete_structured both record agent, task, model, tokens, stop.
    gw = LLMGateway(client=mock_anthropic([
        anthropic_message("a", input_tokens=42, output_tokens=7),
        anthropic_message('{"queries": ["x"]}', input_tokens=5, output_tokens=3),
        anthropic_message("cut", stop_reason="max_tokens", input_tokens=9, output_tokens=800)]).client)
    await gw.complete(task="write", agent="writer", system="s", user="q")
    await gw.complete_structured(task="plan", agent="planner", system="s", user="q", schema=Queries)
    await gw.complete(task="summarise", agent="researcher", system="s", user="q")
    assert [(u["agent"], u["task"], u["in"], u["out"], u["stop"]) for u in gw.usage] == [
        ("writer", "write", 42, 7, "end_turn"),
        ("planner", "plan", 5, 3, "end_turn"),
        ("researcher", "summarise", 9, 800, "max_tokens")]
    assert all(u["ms"] >= 0 and u["model"] for u in gw.usage)


async def test_call_time_excludes_the_wait_for_a_slot(mock_anthropic):
    # T4.1 fix: 8 calls at once, 4 slots, each answer takes 0.1 s. Before the fix, the last 4
    # recorded ~0.2 s (0.1 queueing + 0.1 call). Now every call records ~0.1 s, and the queueing
    # shows separately as wait_ms: ~0 for the first 4, ~0.1 s for the other 4.
    import asyncio
    mock = mock_anthropic(anthropic_message("ok"), delay=0.1)
    gw = LLMGateway(client=mock.client)            # llm_max_concurrency = 4 (default)
    results = await asyncio.gather(*(gw.complete(task="verify", agent="verifier", system="s", user=str(i))
                                     for i in range(8)))
    assert mock.peak == 4
    assert all(90 <= r.latency_ms < 180 for r in results)          # the call only
    waits = sorted(r.wait_ms for r in results)
    assert all(w < 50 for w in waits[:4]) and all(w >= 80 for w in waits[4:])
    assert sorted(u["wait_ms"] for u in gw.usage) == [round(w) for w in waits]   # tally too
