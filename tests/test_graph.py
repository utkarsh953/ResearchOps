"""T2.3 + T3.5: the whole graph end to end with fakes: planner -> researcher x N -> analyst ->
writer -> extract_claims -> verify -> (revise once) -> finalize. No API calls."""
from fakes import FACT_CHECK_OK, FakeGateway, FakeSearch, fake_embed
from researchops.graph.build import RECURSION_LIMIT, build_graph
from researchops.graph.deps import Deps

QUESTION = "How do mRNA vaccines work?"
SUBTASKS = {"t1": "alpha question", "t2": "beta question", "t3": "gamma question"}
PLAN = {"subtasks": [{"id": i, "question": q, "why": "needed"} for i, q in SUBTASKS.items()]}


def gateway():
    return FakeGateway(texts={"summarise": "- a fact (https://example.org/x)",
                              "analyse": "Key point A [1]. Sources disagree on B [2][3].",
                              "write": "# Report\nA is true [1]."},
                       structured={"Plan": PLAN, **FACT_CHECK_OK})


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


async def test_calls_run_in_order_plan_research_analyse_write_check():
    gw = gateway()
    await run(gw, FakeSearch())
    assert [(task, agent) for task, agent, _ in gw.calls] == \
        [("plan", "planner")] + [("summarise", "researcher")] * 3 + \
        [("analyse", "analyst"), ("write", "writer"), ("extract", "verifier")] + \
        [("verify", "verifier")] * 2       # all claims supported -> no revise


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
    assert [e.get("stage", e["type"]) for e in events] == \
        ["planning"] + ["research"] * 3 + ["writing", "done"]


async def test_analyst_prompt_and_limit_agree():
    # D4: at most 12 key points + a disagreements list, max_tokens 2500 (S2.5b: 1500).
    from researchops.agents.analyst_writer import ANALYST_MAX_TOKENS
    from researchops.prompts.loader import load_prompt
    ANALYST_SYSTEM = load_prompt("analyst").text
    gw = gateway()
    await run(gw, FakeSearch())
    assert ANALYST_MAX_TOKENS == 2500
    assert ("analyst", 2500) in gw.max_tokens and ("writer", 3000) in gw.max_tokens
    assert "at most 12 key points" in ANALYST_SYSTEM and "where sources disagree" in ANALYST_SYSTEM


# --- T3.5: revise once, then finalize ----------------------------------------------------

def failing_gateway(failing=("c1", "c2")):
    """Like gateway(), but the verifier says not_found for the claims in `failing`."""
    ok = FACT_CHECK_OK["Verdict"]

    def verdict(user):
        cid = user.split("\n\nClaim ")[1].split(":")[0]
        return {"claim_id": cid, "label": "not_found"} if cid in failing else ok
    gw = gateway()
    gw.structured["Verdict"] = verdict
    gw.texts["write"] = "# Report\nA is true [1]."
    return gw


async def test_every_verdict_fails_one_revise_pass_and_extraction_twice():
    gw = failing_gateway()
    out = await run(gw, FakeSearch())
    tasks = [t for t, _, _ in gw.calls]
    assert tasks.count("extract") == 2                    # draft, then the revised draft
    assert tasks.count("verify") == 4                     # 2 claims x 2 rounds
    assert [a for t, a, _ in gw.calls if t == "write"] == ["writer", "writer"]   # write + 1 revise
    assert out["revisions"] == 1                          # the 2nd round failed too: still only 1
    # the order: ... write, extract, verify x2, REVISE (write), extract, verify x2, (finalize)
    assert tasks[5:] == ["write", "extract", "verify", "verify", "write", "extract", "verify", "verify"]
    assert out["report"].endswith("| c2 | The sky is blue. | not_found | [1] |")


async def test_revise_gets_only_the_problem_claims():
    gw = failing_gateway(failing=("c2",))
    await run(gw, FakeSearch())
    revise_user = [u for t, _, u in gw.calls if t == "write"][1]
    assert revise_user.startswith("Report:\n# Report\nA is true [1].\n\nProblem claims:\n")
    assert revise_user.endswith("Problem claims:\n- (not_found) The sky is blue.")   # not c1


async def test_all_supported_means_no_revise():
    gw = gateway()
    out = await run(gw, FakeSearch())
    assert [t for t, _, _ in gw.calls].count("extract") == 1
    assert out.get("revisions", 0) == 0
    assert out["report"].startswith(out["draft"])
    assert out["report"].index("## Sources") < out["report"].index("## Verification")
