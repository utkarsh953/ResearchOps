# src/researchops/graph/deps.py
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import wraps

from researchops.llm.gateway import LLMGateway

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
        return await fn(state, deps)
    return wrapper
