# src/researchops/graph/deps.py
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import wraps

from langgraph.config import get_config

from researchops.llm.gateway import LLMGateway

log = logging.getLogger(__name__)

# Week 3 adds back (S2.5): `from researchops.tools.chunks import Embedder` and the
# `embed: Embedder` field. tools/chunks.py doesn't exist until then.

MAX_SUBTASKS = 5
MAX_CLAIMS = 40
MAX_REVISIONS = 1


class RunCancelled(Exception):
    """Raised between steps when the user cancelled the run (Week 7)."""


async def _never_cancelled() -> bool:
    return False


@dataclass
class Deps:
    """Things nodes need that must NOT live in graph state (clients aren't serialisable)."""
    gw: LLMGateway
    search_client: object | None = None            # None = real Tavily client
    fetch: Callable[[str], Awaitable[str]] | None = None   # None = no full-page fetch
    is_cancelled: Callable[[], Awaitable[bool]] = field(default=_never_cancelled)
    # Week 6 adds: redis: object | None = None  (caches; None = no caching)


def node(fn):
    """Wrap every graph node: check for cancellation before doing any work (Week 7)."""
    @wraps(fn)
    async def wrapper(state, deps: Deps):
        if await deps.is_cancelled():
            raise RunCancelled()
        # Not in S2.5: log which graph step runs which node, and how long it took (-v).
        step = get_config()["metadata"].get("langgraph_step")
        who = fn.__name__ + (f" ({state['subtask'].id})" if "subtask" in state else "")
        log.info("step %s ▶ %s", step, who)
        t0 = time.perf_counter()
        out = await fn(state, deps)
        log.info("step %s ✔ %s %.2fs, wrote %s", step, who, time.perf_counter() - t0, sorted(out))
        return out
    return wrapper
