"""Shared test fixtures. Tests never call paid APIs and never read the real .env."""
import json

import httpx2
import pytest
from anthropic import AsyncAnthropic

from researchops.config import get_settings


@pytest.fixture(autouse=True)
def fake_env(monkeypatch, tmp_path):
    # Run each test in an empty temp dir: Settings reads ".env" relative to the cwd,
    # so the real .env (keys, model overrides) can't leak into tests.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")
    monkeypatch.setenv("TAVILY_API_KEY", "test-tavily")
    for var in ("MODEL_SMART", "MODEL_FAST", "LLM_THINKING"):
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()   # get_settings() is lru_cached; reset so each test reads fresh env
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


class MockAnthropic:
    """A real AsyncAnthropic client whose HTTP layer is replaced by a canned response.
    The SDK's own request building and response parsing still run; only the network is faked.
    `requests` records the JSON body of each request so tests can check what was sent."""

    def __init__(self, body: dict):
        self.requests: list[dict] = []

        def handler(request: httpx2.Request) -> httpx2.Response:
            self.requests.append(json.loads(request.content))
            return httpx2.Response(200, json=body)

        self.client = AsyncAnthropic(
            api_key="test-anthropic",
            max_retries=0,   # a test failure should fail at once, not retry
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        )


@pytest.fixture
def mock_anthropic():
    """Usage: mock = mock_anthropic(anthropic_message("hi")); LLMGateway(client=mock.client)"""
    return MockAnthropic
