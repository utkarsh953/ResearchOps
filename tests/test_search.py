"""T1.3: parallel search, isolated failures, URL dedupe. FakeSearch only: no Tavily calls."""
import asyncio
import logging

from fakes import FakeSearch
from researchops.tools.search import Source, format_sources, search, search_many, sources_section


class CountingSearch(FakeSearch):
    """FakeSearch that records how many searches are in flight at the same moment."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.in_flight = self.max_in_flight = 0

    async def search(self, query, max_results=5, **kw):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0.01)   # yield to the event loop, like a real network wait
            return await super().search(query, max_results, **kw)
        finally:
            self.in_flight -= 1


async def test_queries_run_in_parallel():
    fake = CountingSearch()
    await search_many(["a", "b", "c"], client=fake)
    # Sequential code would peak at 1; gather() starts all three before any finishes.
    assert fake.max_in_flight == 3


async def test_all_queries_run_and_results_are_combined():
    fake = FakeSearch()
    sources = await search_many(["a", "b", "c"], client=fake)
    assert sorted(fake.queries) == ["a", "b", "c"]
    assert len(sources) == 6                     # 3 queries x 2 results each
    assert all(isinstance(s, Source) for s in sources)


async def test_one_failing_query_does_not_sink_the_others(caplog):
    fake = FakeSearch(fail_on={"b"})
    with caplog.at_level(logging.WARNING, logger="researchops.tools.search"):
        sources = await search_many(["a", "b", "c"], client=fake)
    assert len(sources) == 4                     # results from "a" and "c" only
    assert {s.title.split()[0] for s in sources} == {"a", "c"}
    assert "search failed for 'b'" in caplog.text   # the failure is visible, not silent


async def test_all_queries_failing_returns_empty_list():
    sources = await search_many(["a", "b"], client=FakeSearch(fail_on={"a", "b"}))
    assert sources == []


async def test_duplicate_urls_are_removed():
    # The same query twice returns the same 2 URLs twice; we keep each URL once.
    sources = await search_many(["same", "same"], client=FakeSearch())
    assert len(sources) == 2
    assert len({s.url for s in sources}) == 2


async def test_search_tolerates_missing_title_and_content():
    class SparseClient:
        async def search(self, query, max_results=5, **kw):
            return {"results": [{"url": "https://example.org/x"}]}

    [s] = await search("q", client=SparseClient())
    assert s == Source(url="https://example.org/x", title="", content="")


async def test_search_passes_k_as_max_results():
    class RecordingClient:
        async def search(self, query, max_results=5, **kw):
            self.max_results = max_results
            return {"results": []}

    client = RecordingClient()
    assert await search("q", k=3, client=client) == []
    assert client.max_results == 3


def test_format_sources_numbers_from_one():
    sources = [Source(url="https://a.org", title="A", content="alpha"),
               Source(url="https://b.org", title="B", content="beta")]
    assert format_sources(sources) == "[1] A (https://a.org)\nalpha\n\n[2] B (https://b.org)\nbeta"
    assert format_sources(sources, start=5).startswith("[5] A")


def test_sources_section_handles_no_sources_and_missing_title():
    assert sources_section([]) == "\n\n## Sources\n\n(no sources found)"
    out = sources_section([Source(url="https://a.org", title="", content="x")])
    assert out.endswith("[1] https://a.org (https://a.org)")   # falls back to the URL
