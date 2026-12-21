"""T2.3: `researchops ask` runs the GRAPH end to end with fakes. Runs in conftest's temp dir,
so runs/ is throwaway."""
import json
from pathlib import Path

from typer.testing import CliRunner

from fakes import FakeGateway, FakeSearch
from researchops.cli import app

PLAN = {"subtasks": [{"id": f"t{i}", "question": f"sub-question {i}", "why": "needed"}
                     for i in (1, 2, 3)]}


def test_ask_runs_the_graph_and_saves_run_files(monkeypatch):
    fake_gw = FakeGateway(texts={"write": "# Report\nmRNA works like this [1]."},
                          structured={"Plan": PLAN})
    # Swap the two places that would create real (paid) clients.
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())

    # Invoked with "ask": proves the Week 1 @app.callback() still keeps `ask` a subcommand.
    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])

    assert result.exit_code == 0, result.output
    assert "mRNA works like this [1]." in result.output
    # The graph ran, not baseline(): planner, 3 researchers, analyst, writer.
    assert [task for task, _, _ in fake_gw.calls] == ["plan"] + ["summarise"] * 3 + ["analyse", "write"]

    [md] = Path("runs").glob("*.md")
    saved = md.read_text(encoding="utf-8")
    assert saved.startswith("# Report\nmRNA works like this [1].\n\n## Sources\n\n[1] ")
    assert saved.count("https://example.org/") == 6     # 3 subtasks x 2 fake results (D3 list)
    stats = json.loads(md.with_suffix(".json").read_text())
    assert stats["question"] == "How do mRNA vaccines work?"
    assert stats["sources"] == 6 and stats["subtasks"] == 3 and stats["failed_subtasks"] == []
    assert stats["seconds"] >= 0
    # T2.6 / D5: totals over ALL calls, per agent, and the findings themselves.
    u = stats["usage"]
    assert u["calls"] == 6 and (u["in_tokens"], u["out_tokens"]) == (60, 60)   # FakeGateway: 10/10
    assert {a: v["calls"] for a, v in u["by_agent"].items()} == \
        {"planner": 1, "researcher": 3, "analyst": 1, "writer": 1}
    assert u["cut_offs"] == []
    assert [f["subtask_id"] for f in stats["findings"]] == ["t1", "t2", "t3"]
    assert stats["findings"][0] == {"subtask_id": "t1", "question": "sub-question 1", "error": None,
                                    "sources": 2, "summary": "fake summarise"}
    assert "'cut_offs': 0" in result.output       # short summary on screen, details in .json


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
    fake_gw = FakeGateway(texts={"write": "# Report"}, structured={"Plan": PLAN})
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
