"""Shared test fixtures. Tests never call paid APIs and never read the real .env."""
import asyncio
import json
import logging

import httpx2
import pytest
from anthropic import AsyncAnthropic

from fakes import fake_embed
from researchops.config import get_settings


@pytest.fixture(autouse=True)
def fake_env(monkeypatch, tmp_path):
    # Run each test in an empty temp dir: Settings reads ".env" relative to the cwd,
    # so the real .env (keys, model overrides) can't leak into tests.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")
    monkeypatch.setenv("TAVILY_API_KEY", "test-tavily")
    for var in ("MODEL_SMART", "MODEL_FAST", "LLM_THINKING", "LANGFUSE_PUBLIC_KEY",
                "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL", "LANGFUSE_HOST"):
        monkeypatch.delenv(var, raising=False)
    # Week 4: no Langfuse keys -> tracing is off (nothing exported). Silence its per-call
    # "initialized without public_key" warning, as init_tracing() does in the CLI.
    logging.getLogger("langfuse").setLevel(logging.ERROR)
    get_settings.cache_clear()   # get_settings() is lru_cached; reset so each test reads fresh env
    # Week 3: code that asks for the real embedder (e.g. the CLI) gets fake_embed instead,
    # so no test ever downloads or loads the fastembed model.
    monkeypatch.setattr("researchops.tools.chunks.fastembed_embedder", lambda: fake_embed)
    yield
    get_settings.cache_clear()


def anthropic_message(text: str, *, model: str = "claude-test", stop_reason: str = "end_turn",
                      input_tokens: int = 12, output_tokens: int = 5) -> dict:
    """A Messages API response body, shaped like the real JSON the API returns."""
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": model,
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens},
    }


def api_error(status: int, err_type: str = "api_error") -> tuple[int, dict]:
    """An error response, shaped like the API's: (status, {"type": "error", "error": {...}})."""
    return status, {"type": "error", "error": {"type": err_type, "message": f"fake {status}"}}


class MockAnthropic:
    """A real AsyncAnthropic client whose HTTP layer is replaced by canned responses.
    The SDK's own request building and response parsing still run; only the network is faked.
    `responses` is one body or a list played in order (the last one repeats); or pass
    by_model={model: body-or-list} to answer each model differently. Each item is a
    body (status 200), a (status, body) pair, or an exception to raise (e.g. a network error).
    `delay` makes each response wait, to test concurrency. `requests` records each JSON body,
    `peak` the most requests in flight at once."""

    def __init__(self, responses=None, delay: float = 0.0, by_model: dict | None = None):
        # by_model={model: responses} answers each model differently (T2.5 fallback tests);
        # each model plays its own list in order.
        per_model = by_model if by_model is not None else {None: responses}
        self.responses = {m: r if isinstance(r, list) else [r] for m, r in per_model.items()}
        self.requests: list[dict] = []
        self.in_flight = self.peak = 0

        def next_item(model: str):
            key = model if model in self.responses else None
            seq = self.responses[key]
            n = sum(1 for r in self.requests if key is None or r["model"] == key)
            return seq[min(n, len(seq) - 1)]

        async def handler(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            item = next_item(body["model"])
            self.requests.append(body)
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            try:
                if delay:
                    await asyncio.sleep(delay)
            finally:
                self.in_flight -= 1
            if isinstance(item, Exception):
                raise item
            status, body = item if isinstance(item, tuple) else (200, item)
            return httpx2.Response(status, json=body)

        self.client = AsyncAnthropic(
            api_key="test-anthropic",
            max_retries=0,   # the SDK must not retry; only the gateway's own loop does
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )


@pytest.fixture
def mock_anthropic():
    """Usage: mock = mock_anthropic(anthropic_message("hi")); LLMGateway(client=mock.client)"""
    return MockAnthropic
