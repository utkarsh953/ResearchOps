"""T2.3: the whole Week 2 graph end to end with fakes:
planner -> researcher x N -> analyst -> writer. No API calls."""
from fakes import FakeGateway, FakeSearch, fake_embed
from researchops.graph.build import RECURSION_LIMIT, build_graph
from researchops.graph.deps import Deps

QUESTION = "How do mRNA vaccines work?"
SUBTASKS = {"t1": "alpha question", "t2": "beta question", "t3": "gamma question"}
PLAN = {"subtasks": [{"id": i, "question": q, "why": "needed"} for i, q in SUBTASKS.items()]}


def gateway():
    return FakeGateway(texts={"summarise": "- a fact (https://example.org/x)",
                              "analyse": "Key point A [1]. Sources disagree on B [2][3].",
                              "write": "# Report\nA is true [1]."},
                       structured={"Plan": PLAN})


async def run(gw, search):
    return await build_graph(Deps(gw=gw, embed=fake_embed, search_client=search)).ainvoke(
        {"run_id": "test", "question": QUESTION, "findings": [], "notes": []},
        config={"recursion_limit": RECURSION_LIMIT})


def prompt(gw, task):
    [user] = [u for t, _, u in gw.calls if t == task]
    return user


async def test_whole_graph_runs_end_to_end():
    out = await run(gateway(), FakeSearch())
    assert [t.id for t in out["plan"].subtasks] == ["t1", "t2", "t3"]
    assert sorted(f.subtask_id for f in out["findings"]) == ["t1", "t2", "t3"]
    assert len(out["sources"]) == 6                     # 3 subtasks x 2 fake results, numbered once
    assert out["analysis"] == "Key point A [1]. Sources disagree on B [2][3]."
    assert out["draft"] == "# Report\nA is true [1]."


async def test_calls_run_in_order_plan_research_analyse_write():
    gw = gateway()
    await run(gw, FakeSearch())
    assert [(task, agent) for task, agent, _ in gw.calls] == \
        [("plan", "planner")] + [("summarise", "researcher")] * 3 + \
        [("analyse", "analyst"), ("write", "writer")]


async def test_analyst_gets_all_summaries_and_numbered_sources():
    gw = gateway()
    await run(gw, FakeSearch())
    user = prompt(gw, "analyse")
    assert user.startswith(f"Question: {QUESTION}\n\nFindings:\n## t1\n")
    assert all(f"## {sid}" in user for sid in SUBTASKS)
    assert "Missing subtasks" not in user
    assert "Numbered sources:\n[1] alpha question 0 (" in user and "[6] gamma question 1 (" in user


async def test_failed_subtask_is_reported_to_analyst_as_gap_and_run_finishes():
    gw = gateway()
    out = await run(gw, FakeSearch(fail_on={"beta question"}))
    user = prompt(gw, "analyse")
    assert "Missing subtasks (failed): ['t2']" in user
    assert "## t2" not in user                          # no empty summary for the failed one
    assert len(out["sources"]) == 4 and out["draft"]    # still writes from t1 + t3


async def test_writer_gets_question_analysis_and_same_numbered_sources():
    gw = gateway()
    await run(gw, FakeSearch())
    analyst_sources = prompt(gw, "analyse").split("Numbered sources:\n")[1]
    user = prompt(gw, "write")
    assert user.startswith(f"Question: {QUESTION}\n\nAnalysis:\nKey point A [1].")
    assert user.split("Numbered sources:\n")[1] == analyst_sources   # [n] means the same thing


async def test_progress_events_cover_every_stage():
    events = [e async for e in build_graph(Deps(gw=gateway(), embed=fake_embed, search_client=FakeSearch())).astream(
        {"question": QUESTION, "findings": [], "notes": []}, stream_mode="custom")]
    assert [e["stage"] for e in events] == ["planning"] + ["research"] * 3 + ["writing"]


async def test_analyst_prompt_and_limit_agree():
    # D4: at most 12 key points + a disagreements list, max_tokens 2500 (S2.5b: 1500).
    from researchops.agents.analyst_writer import ANALYST_MAX_TOKENS, ANALYST_SYSTEM
    gw = gateway()
    await run(gw, FakeSearch())
    assert ANALYST_MAX_TOKENS == 2500
    assert ("analyst", 2500) in gw.max_tokens and ("writer", 3000) in gw.max_tokens
    assert "at most 12 key points" in ANALYST_SYSTEM and "where sources disagree" in ANALYST_SYSTEM
