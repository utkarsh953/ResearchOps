# src/researchops/pipeline/baseline.py  (Week 1: a workflow, not yet an agent)
import time

from pydantic import BaseModel, Field

from researchops.tools.search import format_sources, search_many, sources_section


class SearchQueries(BaseModel):
    queries: list[str] = Field(description="3 different web search queries")


async def baseline(question: str, gw, search_client=None) -> tuple[str, dict]:
    t0 = time.perf_counter()
    q = await gw.complete_structured(task="plan", agent="baseline", schema=SearchQueries,
                                     system="Write 3 different web search queries.", user=question)
    sources = await search_many(q.queries[:3], client=search_client)
    report = await gw.complete(
        task="write", agent="baseline", max_tokens=2500,
        system="Write a report in Markdown. Cite sources as [n]. Use only the sources. "
               "Do not write a list of sources at the end; it is added for you.",
        user=f"Question: {question}\n\nSources:\n{format_sources(sources)}")
    stats = {"seconds": round(time.perf_counter() - t0, 2), "sources": len(sources),
             "in_tokens": report.input_tokens, "out_tokens": report.output_tokens,
             "stop_reason": report.stop_reason}
    return report.text + sources_section(sources), stats
