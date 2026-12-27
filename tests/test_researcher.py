"""T2.2: planner -> fan_out (one Send per subtask) -> parallel researchers, with fakes.
Graph used here: START -> planner -> researcher x N -> END (the analyst arrives in T2.3)."""
from functools import partial

from langgraph.graph import END, START, StateGraph

from fakes import FakeGateway, FakeSearch, fake_embed
from researchops.agents.planner import planner
from researchops.agents.researcher import fan_out, researcher
from researchops.graph.deps import Deps
from researchops.graph.state import ResearchState

QUESTION = "How do mRNA vaccines work?"
SUBTASKS = {"t1": "alpha question", "t2": "beta question", "t3": "gamma question"}
PLAN = {"subtasks": [{"id": i, "question": q, "why": "needed"} for i, q in SUBTASKS.items()]}


def research_graph(gw, search):
    deps = Deps(gw=gw, embed=fake_embed, search_client=search)
    g = StateGraph(ResearchState)
    g.add_node("planner", partial(planner, deps=deps))
    g.add_node("researcher", partial(researcher, deps=deps))
    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", fan_out, ["researcher"])   # map: N researchers
    g.add_edge("researcher", END)
    return g.compile()


def gateway(**kw):
    return FakeGateway(texts={"summarise": "- a fact (https://example.org/x)"},
                       structured={"Plan": PLAN}, **kw)


async def run(gw, search):
    return await research_graph(gw, search).ainvoke(
        {"question": QUESTION, "findings": [], "notes": []})


def by_id(out):
    return {f.subtask_id: f for f in out["findings"]}


async def test_failing_search_marks_only_that_subtask_and_run_finishes():
    # Acceptance (T2.2). search_many logs the failure and returns [], so the researcher
    # reports "no sources found" for t2 only.
    out = await run(gateway(), FakeSearch(fail_on={"beta question"}))
    f = by_id(out)
    assert sorted(f) == ["t1", "t2", "t3"]                  # the run finished, all 3 reported
    assert f["t2"].error == "no sources found" and f["t2"].sources == []
    for ok in ("t1", "t3"):
        assert f[ok].error is None
        assert f[ok].summary == "- a fact (https://example.org/x)"
        assert len(f[ok].sources) == 2                      # FakeSearch gives 2 per query


async def test_one_researcher_per_subtask_each_searching_its_own_question():
    search = FakeSearch()
    await run(gateway(), search)
    assert sorted(search.queries) == sorted(SUBTASKS.values())


async def test_llm_failure_is_isolated_to_its_subtask():
    # Covers the `except Exception` branch: here the summarise call itself raises.
    out = await run(gateway(fail_on=["gamma question"]), FakeSearch())
    f = by_id(out)
    assert f["t3"].error == "RuntimeError: fake LLM failure" and f["t3"].summary == ""
    assert f["t1"].error is None and f["t2"].error is None


async def test_researcher_call_gets_its_question_and_numbered_sources():
    gw = gateway()
    await run(gw, FakeSearch())
    research_calls = [c for c in gw.calls if c[0] == "summarise"]
    assert {agent for _, agent, _ in research_calls} == {"researcher"}
    assert len(research_calls) == 3
    t1_prompt = next(user for _, _, user in research_calls if "alpha question" in user)
    assert t1_prompt.startswith("Question: alpha question\n\nSources:\n[1] alpha question 0 (")
    assert "beta question" not in t1_prompt                 # each researcher sees only its own


async def test_progress_event_per_subtask():
    events = [e async for e in research_graph(gateway(), FakeSearch()).astream(
        {"question": QUESTION, "findings": [], "notes": []}, stream_mode="custom")]
    research = sorted(e["subtask"] for e in events if e["stage"] == "research")
    assert research == ["t1", "t2", "t3"]
    assert events[0] == {"type": "progress", "stage": "planning"}   # planner runs first


async def test_researchers_run_in_parallel():
    # A slow search that records how many searches are running at the same moment.
    import asyncio

    class SlowSearch(FakeSearch):
        in_flight = peak = 0

        async def search(self, query, max_results=5, **kw):
            SlowSearch.in_flight += 1
            SlowSearch.peak = max(SlowSearch.peak, SlowSearch.in_flight)
            await asyncio.sleep(0.05)
            SlowSearch.in_flight -= 1
            return await super().search(query, max_results, **kw)

    await run(gateway(), SlowSearch())
    assert SlowSearch.peak == 3          # all 3 researchers were searching at once


async def test_researcher_prompt_and_limit_agree():
    # D4 (option C): at most 8 one-sentence bullets, one URL each, max_tokens 1200 (S2.3: 800).
    from researchops.agents.researcher import RESEARCHER_MAX_TOKENS
    from researchops.prompts.loader import load_prompt
    RESEARCHER_SYSTEM = load_prompt("researcher").text
    gw = gateway()
    await run(gw, FakeSearch())
    assert RESEARCHER_MAX_TOKENS == 1200
    assert {mt for agent, mt in gw.max_tokens if agent == "researcher"} == {1200}
    assert "at most 8 bullet" in RESEARCHER_SYSTEM and "one sentence each" in RESEARCHER_SYSTEM
    assert "one most relevant source URL" in RESEARCHER_SYSTEM
