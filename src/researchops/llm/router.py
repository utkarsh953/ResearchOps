# src/researchops/llm/router.py
from typing import Literal

from researchops.config import get_settings

Task = Literal["plan", "summarise", "analyse", "extract", "verify", "verify_hard", "write", "judge"]

# Week 1: a fixed map. Week 5: you tune it with evals (and add a cascade).
_SMART_TASKS = {"plan", "analyse", "write", "judge", "verify_hard"}   # verify_hard: W5 cascade


def models_for(task: Task) -> list[str]:
    """Primary model first, fallback second (used if the primary is failing)."""
    s = get_settings()
    if task in _SMART_TASKS:
        return [s.model_smart, s.model_fast]
    return [s.model_fast, s.model_smart]
