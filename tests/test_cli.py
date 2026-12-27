"""T2.3: `researchops ask` runs the GRAPH end to end with fakes. Runs in conftest's temp dir,
so runs/ is throwaway."""
import json
import logging
from pathlib import Path

from typer.testing import CliRunner

from fakes import FACT_CHECK_OK, FakeGateway, FakeSearch
from researchops.cli import app
from researchops.observability import tracing
from researchops.prompts.loader import ACTIVE, active_tags, load_prompt

PLAN = {"subtasks": [{"id": f"t{i}", "question": f"sub-question {i}", "why": "needed"}
                     for i in (1, 2, 3)]}


def test_ask_runs_the_graph_and_saves_run_files(monkeypatch):
    fake_gw = FakeGateway(texts={"write": "# Report\nmRNA works like this [1]."},
                          structured={"Plan": PLAN, **FACT_CHECK_OK})
    # Swap the two places that would create real (paid) clients.
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())
    seen = {}       # T4.5: what traced_run hands Langfuse (tracing is off in tests, so record it)
    real_propagate = tracing.propagate_attributes

    def spy(**kw):
        seen.update(kw)
        return real_propagate(**kw)
    monkeypatch.setattr(tracing, "propagate_attributes", spy)

    # Invoked with "ask": proves the Week 1 @app.callback() still keeps `ask` a subcommand.
    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])

    assert result.exit_code == 0, result.output
    assert "mRNA works like this [1]." in result.output
    # The graph ran, not baseline(): planner, 3 researchers, analyst, writer, then the fact-check
    # (2 claims, both supported -> no revise).
    assert [task for task, _, _ in fake_gw.calls] == \
        ["plan"] + ["summarise"] * 3 + ["analyse", "write", "extract", "verify", "verify"]

    [md] = Path("runs").glob("*.md")
    saved = md.read_text(encoding="utf-8")
    assert saved.startswith("# Report\nmRNA works like this [1].\n\n## Sources\n\n[1] ")
    assert saved.count("https://example.org/") == 6     # 3 subtasks x 2 fake results (D3 list)
    # T3.5: the report ENDS with the Verification table, after the sources.
    assert saved.index("## Sources") < saved.index("## Verification")
    assert saved.endswith("| c2 | The sky is blue. | supported (S1#1) | [1] |")
    stats = json.loads(md.with_suffix(".json").read_text())
    assert stats["question"] == "How do mRNA vaccines work?"
    # T4.5 (S4.6): the run row names the exact prompts; the trace carries them as tags too.
    assert stats["prompt_versions"] == active_tags() and len(active_tags()) == 7
    assert seen["tags"][-7:] == active_tags() and "claude-haiku-5-5" in seen["tags"]
    assert seen["session_id"] == md.stem
    assert stats["sources"] == 6 and stats["subtasks"] == 3 and stats["failed_subtasks"] == []
    assert stats["seconds"] >= 0
    # T2.6 / D5: totals over ALL calls, per agent, and the findings themselves.
    u = stats["usage"]
    assert u["calls"] == 9 and (u["in_tokens"], u["out_tokens"]) == (90, 90)   # FakeGateway: 10/10
    assert {a: v["calls"] for a, v in u["by_agent"].items()} == \
        {"planner": 1, "researcher": 3, "analyst": 1, "writer": 1, "verifier": 3}
    assert u["cut_offs"] == []
    assert [f["subtask_id"] for f in stats["findings"]] == ["t1", "t2", "t3"]
    assert stats["findings"][0] == {"subtask_id": "t1", "question": "sub-question 1", "error": None,
                                    "sources": 2, "summary": "fake summarise"}
    assert "'cut_offs': 0" in result.output       # short summary on screen, details in .json
    # T3.5: claims with their verdicts, in the .json too.
    assert stats["revisions"] == 0 and stats["verdicts"] == {"supported": 2}
    assert stats["claims"][1] == {"id": "c2", "text": "The sky is blue.", "cited_sources": [1],
                                  "label": "supported", "evidence_chunk_id": "S1#1",
                                  "quote": "The sky is blue."}
    # T3.6: one verify round (no revise), so the rate before = the rate after.
    assert stats["verify_rounds"] == [{"claims": 2, "supported": 2, "contradicted": 0, "not_found": 0,
                                       "unsupported_rate": 0.0}]
    assert stats["unsupported_before"] == stats["unsupported_after"] == 0.0
    assert stats["claims_unchecked"] == 0
    assert "'unsupported': '0.0%'" in result.output


def test_both_verify_rounds_are_saved_when_the_report_is_revised(monkeypatch):
    # T3.6: round 1 says c2 is not_found -> revise -> round 2 checks the revised report, where
    # everything is supported. The 2nd verify overwrites state["verdicts"]; the stats keep both.
    rounds_seen = {"n": 0}
    ok = FACT_CHECK_OK["Verdict"]

    def verdict(user):
        rounds_seen["n"] += 1                   # calls 1-2 = round 1, calls 3-4 = round 2
        cid = user.split("\n\nClaim ")[1].split(":")[0]
        if rounds_seen["n"] <= 2 and cid == "c2":
            return {"claim_id": cid, "label": "not_found"}
        return ok
    fake_gw = FakeGateway(texts={"write": "# Report\nA is true [1]."},
                          structured={"Plan": PLAN, **FACT_CHECK_OK, "Verdict": verdict})
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())

    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])

    assert result.exit_code == 0, result.output
    [js] = Path("runs").glob("*.json")
    stats = json.loads(js.read_text())
    assert stats["revisions"] == 1
    assert [(r["supported"], r["not_found"]) for r in stats["verify_rounds"]] == [(1, 1), (2, 0)]
    assert (stats["unsupported_before"], stats["unsupported_after"]) == (0.5, 0.0)
    assert stats["verdicts"] == {"supported": 2}           # the final verdicts = the last round
    assert "'unsupported': '50.0% -> 0.0%'" in result.output
    log = next(Path("runs").glob("*.log")).read_text(encoding="utf-8")
    assert "verify round 1: 2 claims, 1 supported, 0 contradicted, 1 not_found -> unsupported 50.0%" in log
    assert "verify round 2: 2 claims, 2 supported" in log
    # T4.5: this run uses all 7 prompts (revise included); each agent sent its file's text.
    sent = {(agent, task): system for agent, task, system in fake_gw.systems if task != "write"}
    assert sent[("planner", "plan")] == load_prompt("planner").text
    assert sent[("verifier", "verify")] == load_prompt("verify").text
    assert {system for *_, system in fake_gw.systems} == {load_prompt(n).text for n in ACTIVE}


def test_usage_summary_totals_and_cut_offs():
    from researchops.cli import usage_summary
    usage = [{"agent": "researcher", "task": "summarise", "model": "m1", "in": 100, "out": 800,
              "ms": 1, "stop": "max_tokens"},
             {"agent": "researcher", "task": "summarise", "model": "m1", "in": 50, "out": 300,
              "ms": 1, "stop": "end_turn"},
             {"agent": "writer", "task": "write", "model": "m2", "in": 1000, "out": 1500,
              "ms": 1, "stop": "end_turn"}]
    s = usage_summary(usage)
    assert (s["calls"], s["in_tokens"], s["out_tokens"]) == (3, 1150, 2600)
    assert s["by_agent"]["researcher"] == {"calls": 2, "in": 150, "out": 1100, "cut_off": 1}
    assert s["cut_offs"] == ["researcher/summarise out=800"]
    assert s["models"] == ["m1", "m2"]


def test_verbose_flag_logs_each_step(monkeypatch, caplog):
    fake_gw = FakeGateway(texts={"write": "# Report"}, structured={"Plan": PLAN, **FACT_CHECK_OK})
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())
    with caplog.at_level("INFO"):
        result = CliRunner().invoke(app, ["ask", "-v", "How do mRNA vaccines work?"])
    assert result.exit_code == 0, result.output
    log = caplog.text
    for line in ("step 1 ▶ planner", "fan_out: sending 3 researchers in parallel: t1, t2, t3",
                 "step 2 ▶ researcher (t1)", "researcher t2: search found 2 sources",
                 "analyst: 3 findings ok, failed none; 6 sources", "step 4 ✔ writer"):
        assert line in log


def test_log_file_has_the_whole_run_even_without_verbose(monkeypatch):
    # T3.5: runs/<id>.log always gets every step at INFO; -v only changes what stderr shows.
    fake_gw = FakeGateway(texts={"write": "# Report"}, structured={"Plan": PLAN, **FACT_CHECK_OK})
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())
    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])
    assert result.exit_code == 0, result.output
    [log_path] = Path("runs").glob("*.log")
    log = log_path.read_text(encoding="utf-8")
    for line in ("started: 'How do mRNA vaccines work?'", "models: smart=",
                 "step 1 ▶ planner", "fan_out: sending 3 researchers", "step 4 ✔ writer",
                 "extract_claims: draft of 8 chars -> 2 claims", "claim c2 cites [1]: The sky is blue.",
                 "verify: 2 claims, 6 sources -> 6 chunks", "verify c1: supported in S1#1, quote checked",
                 "after_verify: 0 of 2 claims not supported", "-> finalize",
                 "finalize: report", "finished in", "final verdicts {'supported': 2}"):
        assert line in log, line
    assert "test-anthropic" not in log and "test-tavily" not in log     # never the keys


def test_jsonl_log_has_the_same_run_with_run_id_on_every_line(monkeypatch):
    # T4.1 (option A): runs/<id>.log stays readable text; runs/<id>.jsonl has the same records
    # as JSON, each with this run's run_id, and the LLM-call lines carry their numbers as fields.
    fake_gw = FakeGateway(texts={"write": "# Report"}, structured={"Plan": PLAN, **FACT_CHECK_OK})
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())
    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])
    assert result.exit_code == 0, result.output

    [jsonl] = Path("runs").glob("*.jsonl")
    run_id = jsonl.stem
    lines = [json.loads(x) for x in jsonl.read_text(encoding="utf-8").splitlines()]
    text_lines = jsonl.with_suffix(".log").read_text(encoding="utf-8").splitlines()
    assert len(lines) == len(text_lines)                  # the same records, two formats
    assert all(x["run_id"] == run_id for x in lines)      # also from parallel researchers
    assert not any("message" in x or "asctime" in x for x in lines)   # no text-formatter leftovers
    assert '"event": "step 1 ▶ planner"' in jsonl.read_text(encoding="utf-8")   # UTF-8, not \\u25b6
    events = [x["event"] for x in lines]
    assert any(e.startswith("researcher t2: search found") for e in events)
    assert any("verify c1: supported in S1#1" in e for e in events)      # indented in the text log
    started = next(x for x in lines if x.get("event_name") == "run_started")
    assert started["question_len"] == len("How do mRNA vaccines work?")
    assert started["prompt_versions"] == active_tags()          # T4.5: a list field in the JSON
    finished = next(x for x in lines if x.get("event_name") == "run_finished")
    assert finished["llm_calls"] == 9 and finished["revisions"] == 0
    assert any(e.startswith("tracing: off") for e in events)      # no keys in tests
    raw = jsonl.read_text(encoding="utf-8")
    assert "test-anthropic" not in raw and "test-tavily" not in raw     # never the keys


def test_gateway_call_lines_carry_fields_in_json(mock_anthropic, monkeypatch, tmp_path):
    # The gateway's per-call line: readable message in .log, numbers as JSON keys in .jsonl.
    from conftest import anthropic_message
    from researchops.cli import setup_logging
    from researchops.llm.gateway import LLMGateway
    files = setup_logging(False, tmp_path / "x.log", tmp_path / "x.jsonl")
    try:
        gw = LLMGateway(client=mock_anthropic(anthropic_message("ok", input_tokens=42, output_tokens=7)).client)
        import asyncio
        asyncio.run(gw.complete(task="write", agent="writer", system="s", user="u"))
    finally:
        for h in files:
            logging.getLogger().removeHandler(h)
            h.close()
    [rec] = [json.loads(x) for x in (tmp_path / "x.jsonl").read_text().splitlines()]
    assert {k: rec[k] for k in ("agent", "task", "tokens_in", "tokens_out", "stop")} == \
        {"agent": "writer", "task": "write", "tokens_in": 42, "tokens_out": 7, "stop": "end_turn"}
    assert "LLM writer/write model=" in (tmp_path / "x.log").read_text()
