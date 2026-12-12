"""T1.4: the baseline workflow (queries -> search -> write) with FakeGateway + FakeSearch. No API calls."""
from fakes import FakeGateway, FakeSearch
from researchops.pipeline.baseline import baseline, sources_section
from researchops.tools.search import Source

QUESTION = "How do mRNA vaccines work?"


def make_gateway(queries=("q1", "q2", "q3")):
    # FakeGateway looks up structured answers by schema name ("SearchQueries").
    return FakeGateway(texts={"write": "mRNA teaches cells to make a protein [1]."},
                       structured={"SearchQueries": {"queries": list(queries)}})


async def test_baseline_returns_report_and_stats():
    text, stats = await baseline(QUESTION, make_gateway(), search_client=FakeSearch())
    assert text.startswith("mRNA teaches cells to make a protein [1].\n\n## Sources\n")
    assert set(stats) == {"seconds", "sources", "in_tokens", "out_tokens", "stop_reason"}
    assert stats["sources"] == 6              # 3 queries x 2 fake results, all distinct URLs
    assert (stats["in_tokens"], stats["out_tokens"]) == (10, 10)   # from the write call
    assert stats["stop_reason"] == "end_turn"
    assert stats["seconds"] >= 0


async def test_baseline_calls_plan_then_write():
    gw = make_gateway()
    await baseline(QUESTION, gw, search_client=FakeSearch())
    # calls are (task, agent, user); order matters: queries first, report second.
    assert [(task, agent) for task, agent, _ in gw.calls] == [("plan", "baseline"), ("write", "baseline")]
    assert gw.calls[0][2] == QUESTION         # the planner sees the raw question


async def test_writer_gets_question_and_numbered_sources():
    gw, search = make_gateway(), FakeSearch()
    await baseline(QUESTION, gw, search_client=search)
    write_prompt = gw.calls[1][2]
    assert f"Question: {QUESTION}" in write_prompt
    assert "[1] q1 0 (https://example.org/" in write_prompt   # numbered, titled, with URL
    assert "[6]" in write_prompt and "[7]" not in write_prompt


async def test_code_caps_queries_at_three():
    # The prompt asks for 3, but code enforces it: a 5-query answer only searches the first 3.
    search = FakeSearch()
    await baseline(QUESTION, make_gateway(["a", "b", "c", "d", "e"]), search_client=search)
    assert sorted(search.queries) == ["a", "b", "c"]


async def test_report_ends_with_code_written_sources_matching_prompt_numbers():
    # D3: the [n] -> URL list is added by code, numbered exactly as the writer saw it.
    gw = make_gateway()
    text, _ = await baseline(QUESTION, gw, search_client=FakeSearch())
    write_prompt = gw.calls[1][2]
    body, sources = text.split("\n\n## Sources\n\n")
    entries = sources.split("\n\n")
    assert len(entries) == 6
    for n, entry in enumerate(entries, 1):
        assert entry.startswith(f"[{n}] ") and "(https://example.org/" in entry
        assert entry in write_prompt          # same "[n] title (url)" line the writer was given
    assert text.count("## Sources") == 1


def test_sources_section_handles_no_sources_and_missing_title():
    assert sources_section([]) == "\n\n## Sources\n\n(no sources found)"
    out = sources_section([Source(url="https://a.org", title="", content="x")])
    assert out.endswith("[1] https://a.org (https://a.org)")   # falls back to the URL
