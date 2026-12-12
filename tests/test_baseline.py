"""T1.4: the baseline workflow (queries -> search -> write) with FakeGateway + FakeSearch. No API calls."""
from fakes import FakeGateway, FakeSearch
from researchops.pipeline.baseline import baseline

QUESTION = "How do mRNA vaccines work?"


def make_gateway(queries=("q1", "q2", "q3")):
    # FakeGateway looks up structured answers by schema name ("SearchQueries").
    return FakeGateway(texts={"write": "mRNA teaches cells to make a protein [1]."},
                       structured={"SearchQueries": {"queries": list(queries)}})


async def test_baseline_returns_report_and_stats():
    text, stats = await baseline(QUESTION, make_gateway(), search_client=FakeSearch())
    assert text == "mRNA teaches cells to make a protein [1]."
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
