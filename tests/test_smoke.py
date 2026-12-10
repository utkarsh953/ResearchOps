"""T1.1 smoke tests: the package imports, config works, async tests run. No network, no real keys."""
import pytest
from pydantic import ValidationError

from researchops.config import Settings, get_settings

# fake_env (fake keys, no real .env) is an autouse fixture in conftest.py


def test_package_imports():
    import researchops

    assert researchops.__doc__


def test_settings_from_env_with_defaults(fake_env):
    s = Settings(_env_file=None)   # _env_file=None: ignore .env, use only env vars
    assert s.anthropic_api_key == "test-anthropic"
    assert s.tavily_api_key == "test-tavily"
    assert s.model_smart == "claude-sonnet-5-5"
    assert s.model_fast == "claude-haiku-5-5"
    assert s.llm_max_concurrency == 4


def test_missing_key_fails_fast(monkeypatch):
    # A missing required key must fail at startup, not halfway through a run.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "test-tavily")
    with pytest.raises(ValidationError, match="anthropic_api_key"):
        Settings(_env_file=None)


def test_get_settings_is_cached(fake_env):
    assert get_settings() is get_settings()


async def test_async_tests_run():
    # Passes only if asyncio_mode = "auto" is configured (no @pytest.mark.asyncio needed).
    import asyncio

    await asyncio.sleep(0)
