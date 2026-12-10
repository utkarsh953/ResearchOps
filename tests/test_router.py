"""T1.2: the router picks [primary, fallback] by task, so model names stay out of agent code."""
import pytest

from researchops.config import get_settings
from researchops.llm.router import models_for


@pytest.fixture
def distinct_models(monkeypatch):
    # Different names so we can tell smart from fast (a real .env may set both to the same model).
    monkeypatch.setenv("MODEL_SMART", "smart-model")
    monkeypatch.setenv("MODEL_FAST", "fast-model")
    get_settings.cache_clear()


@pytest.mark.parametrize("task", ["plan", "analyse", "write", "judge", "verify_hard"])
def test_smart_tasks_use_smart_model_first(distinct_models, task):
    assert models_for(task) == ["smart-model", "fast-model"]


@pytest.mark.parametrize("task", ["summarise", "extract", "verify"])
def test_fast_tasks_use_fast_model_first(distinct_models, task):
    assert models_for(task) == ["fast-model", "smart-model"]
