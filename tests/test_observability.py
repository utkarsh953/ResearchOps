"""T4.1: JSON logs with run_id (S4.1) and Langfuse generations (S4.1b). No network: tracing is
off in tests (conftest removes the LANGFUSE_* keys), and the Langfuse client is replaced by a fake
where a test needs to see what would be sent."""
import io
import json
import logging
from types import SimpleNamespace

import pytest
import structlog
from langfuse.span_filter import is_langfuse_span
from tenacity import wait_none

from conftest import anthropic_message, api_error
from researchops.llm.gateway import LLMGateway
from researchops.observability import tracing
from researchops.observability.logging import json_formatter, setup_logging


@pytest.fixture
def json_log():
    """A `logging` logger whose lines are written as JSON into a string buffer."""
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(json_formatter())
    logger = logging.getLogger("test.json")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield logger, buf
    logger.removeHandler(handler)
    structlog.contextvars.clear_contextvars()


def test_json_log_line_carries_run_id(json_log):
    # The plan's acceptance test: one JSON log line that contains run_id.
    logger, buf = json_log
    structlog.contextvars.bind_contextvars(run_id="abc12345")
    logger.info("verify c1: supported", extra={"agent": "verifier", "tokens_in": 42})

    [line] = buf.getvalue().splitlines()
    rec = json.loads(line)                     # it IS one JSON object
    assert rec["run_id"] == "abc12345"         # bound once, added by merge_contextvars
    assert rec["event"] == "verify c1: supported"
    assert (rec["level"], rec["logger"]) == ("info", "test.json")
    assert (rec["agent"], rec["tokens_in"]) == ("verifier", 42)   # extra= fields become keys
    assert "timestamp" in rec


async def test_run_id_reaches_lines_logged_inside_parallel_tasks(json_log):
    # asyncio tasks copy the context they start from, so parallel researchers / verify calls
    # get the run_id without passing it around.
    import asyncio
    logger, buf = json_log

    async def worker(i):
        await asyncio.sleep(0)          # let the tasks interleave
        logger.info("task %d", i)
    structlog.contextvars.bind_contextvars(run_id="r1")
    await asyncio.gather(*(worker(i) for i in range(3)))
    lines = [json.loads(x) for x in buf.getvalue().splitlines()]
    assert len(lines) == 3 and {x["run_id"] for x in lines} == {"r1"}


def test_traceback_is_one_json_field(json_log):
    logger, buf = json_log
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logger.exception("run failed")
    rec = json.loads(buf.getvalue())
    assert rec["event"] == "run failed" and "RuntimeError: boom" in rec["exception"]


def test_s4_1_setup_logging_renders_structlog_events_as_json(capsys):
    # S4.1 as written: structlog events (log.info("run_started", question_len=...)) print as JSON.
    root = logging.getLogger()
    saved = [(h, h.formatter) for h in root.handlers]     # pytest's own handlers: restore after
    try:
        setup_logging()
        structlog.contextvars.bind_contextvars(run_id="w7run")
        structlog.get_logger().info("run_started", question_len=27)
        rec = json.loads(capsys.readouterr().out.strip())
        assert (rec["event"], rec["run_id"], rec["question_len"], rec["level"]) == \
            ("run_started", "w7run", 27, "info")
    finally:
        for h, f in saved:
            h.setFormatter(f)
        structlog.reset_defaults()
        structlog.contextvars.clear_contextvars()


# --- S4.1b: Langfuse -----------------------------------------------------------------------

class FakeLangfuse:
    """Records what would be attached to the current generation; can be told to fail."""
    def __init__(self, fail=False):
        self.generations, self.fail = [], fail

    def update_current_generation(self, **kw):
        if self.fail:
            raise RuntimeError("langfuse down")
        self.generations.append(kw)


def usage(i=42, o=7):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_read_input_tokens=None,
                           cache_creation_input_tokens=None)


def test_record_generation_attaches_model_tokens_and_names_it(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "get_client", lambda: fake)
    tracing.record_generation(model="claude-haiku-5-5", agent="verifier", task="verify", usage=usage())
    [g] = fake.generations
    assert g["name"] == "verifier/verify" and g["model"] == "claude-haiku-5-5"
    assert g["metadata"] == {"agent": "verifier", "task": "verify", "stop_reason": None}
    assert "level" not in g                            # a normal answer is not a warning
    assert g["usage_details"] == {"input": 42, "output": 7, "cache_read_input_tokens": 0,
                                  "cache_creation_input_tokens": 0}
    assert "cost_details" not in g                     # W5 adds prices
    tracing.record_generation(model="m", agent="a", task="t", usage=usage(), cost=0.5)
    assert fake.generations[1]["cost_details"] == {"total": 0.5}


def test_name_generation_names_an_attempt_before_it_runs(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "get_client", lambda: fake)
    tracing.name_generation(model="claude-haiku-5-5", agent="verifier", task="verify")
    assert fake.generations == [{"name": "verifier/verify", "model": "claude-haiku-5-5",
                                 "metadata": {"agent": "verifier", "task": "verify", "wait_ms": 0}}]
    tracing.name_generation(model="m", agent="verifier", task="verify", wait_ms=11839.6)
    assert fake.generations[1]["metadata"]["wait_ms"] == 11840


def test_cut_off_answer_is_a_warning_generation_with_its_stop_reason(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setattr(tracing, "get_client", lambda: fake)
    tracing.record_generation(model="m", agent="analyst", task="analyse", usage=usage(),
                              stop_reason="max_tokens")
    [g] = fake.generations
    assert g["metadata"]["stop_reason"] == "max_tokens"
    assert (g["level"], g["status_message"]) == ("WARNING", "cut off at max_tokens")


def test_tracing_never_breaks_a_run(monkeypatch):
    monkeypatch.setattr(tracing, "get_client", lambda: FakeLangfuse(fail=True))
    tracing.record_generation(model="m", agent="a", task="t", usage=usage())   # no exception
    tracing.name_generation(model="m", agent="a", task="t")                     # no exception


async def test_gateway_passes_wait_and_stop_reason_to_the_generation(mock_anthropic, monkeypatch):
    # 5 calls, 4 slots, 0.1 s each: the 5th attempt queued ~0.1 s; that wait reaches
    # name_generation, and each response's stop_reason reaches record_generation.
    import asyncio
    named, recorded = [], []
    monkeypatch.setattr("researchops.llm.gateway.name_generation", lambda **kw: named.append(kw))
    monkeypatch.setattr("researchops.llm.gateway.record_generation", lambda **kw: recorded.append(kw))
    mock = mock_anthropic(anthropic_message("half", stop_reason="max_tokens"), delay=0.1)
    gw = LLMGateway(client=mock.client)
    await asyncio.gather(*(gw.complete(task="analyse", agent="analyst", system="s", user=str(i))
                           for i in range(5)))
    waits = sorted(kw["wait_ms"] for kw in named)
    assert all(w < 50 for w in waits[:4]) and waits[4] >= 80
    assert [kw["stop_reason"] for kw in recorded] == ["max_tokens"] * 5


async def test_gateway_records_one_generation_per_successful_call(mock_anthropic, monkeypatch):
    # A 529 then a 200: one provider call with a retry inside -> ONE generation, for the
    # attempt that succeeded, with the gateway's agent/task and the response's tokens.
    seen = []
    monkeypatch.setattr("researchops.llm.gateway.record_generation", lambda **kw: seen.append(kw))
    monkeypatch.setattr(LLMGateway, "RETRY_WAIT", wait_none())
    mock = mock_anthropic([api_error(529, "overloaded_error"),
                           anthropic_message("ok", input_tokens=42, output_tokens=7)])
    gw = LLMGateway(client=mock.client)
    await gw.complete(task="summarise", agent="researcher", system="s", user="u")
    assert len(mock.requests) == 2
    [g] = seen              # the failed attempt raised before record_generation: not recorded
    assert (g["model"], g["agent"], g["task"]) == ("claude-haiku-5-5", "researcher", "summarise")
    assert (g["usage"].input_tokens, g["usage"].output_tokens) == (42, 7)


def test_init_tracing_without_keys_is_off_and_quiet(caplog):
    with caplog.at_level("INFO", logger="researchops.observability.tracing"):
        assert tracing.init_tracing(None, None, "https://cloud.langfuse.com") is False
    assert "tracing: off" in caplog.text
    assert logging.getLogger("langfuse").level == logging.ERROR   # no warning on every call


def test_init_tracing_with_keys_creates_the_client_and_never_logs_keys(monkeypatch, caplog):
    made = []
    monkeypatch.setattr(tracing, "Langfuse", lambda **kw: made.append(kw))
    with caplog.at_level("INFO", logger="researchops.observability.tracing"):
        on = tracing.init_tracing("pk-lf-test", "sk-lf-test", "https://us.cloud.langfuse.com")
    assert on is True
    assert made == [{"public_key": "pk-lf-test", "secret_key": "sk-lf-test",
                     "base_url": "https://us.cloud.langfuse.com",
                     "should_export_span": is_langfuse_span}]      # not the SDK's duplicate spans
    assert "tracing: on, sending traces to https://us.cloud.langfuse.com" in caplog.text
    assert "pk-lf-test" not in caplog.text and "sk-lf-test" not in caplog.text
