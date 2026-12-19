# src/researchops/tools/search.py
import asyncio
import logging

from pydantic import BaseModel
from tavily import AsyncTavilyClient

from researchops.config import get_settings

log = logging.getLogger(__name__)


class Source(BaseModel):
    url: str
    title: str
    content: str


_client: AsyncTavilyClient | None = None


def tavily() -> AsyncTavilyClient:
    global _client
    if _client is None:
        _client = AsyncTavilyClient(api_key=get_settings().tavily_api_key)
    return _client


async def search(query: str, k: int = 5, client=None) -> list[Source]:
    res = await asyncio.wait_for((client or tavily()).search(query, max_results=k), timeout=20)
    return [Source(url=r["url"], title=r.get("title", ""), content=r.get("content", ""))
            for r in res.get("results", [])]


async def search_many(queries: list[str], k: int = 5, client=None) -> list[Source]:
    """All queries run at the same time: total time ~ the slowest one, not the sum."""
    results = await asyncio.gather(*(search(q, k, client) for q in queries),
                                   return_exceptions=True)   # one failure != all fail
    sources: list[Source] = []
    for q, r in zip(queries, results, strict=True):
        if isinstance(r, Exception):
            log.warning("search failed for %r: %r", q, r)
            continue
        sources.extend(r)
    return list({s.url: s for s in sources}.values())       # dedupe by URL


def format_sources(sources: list[Source], start: int = 1) -> str:
    return "\n\n".join(f"[{i}] {s.title} ({s.url})\n{s.content}"
                       for i, s in enumerate(sources, start))


def sources_section(sources: list[Source]) -> str:
    # Not in S1.3 (D3): code, not the model, writes the [n] -> URL list, numbered like
    # format_sources() / SourceRegistry. Deterministic, no tokens, no invented URLs.
    if not sources:
        return "\n\n## Sources\n\n(no sources found)"
    lines = "\n\n".join(f"[{i}] {s.title or s.url} ({s.url})" for i, s in enumerate(sources, 1))
    return f"\n\n## Sources\n\n{lines}"
