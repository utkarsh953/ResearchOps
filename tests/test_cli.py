"""T1.4: `researchops ask` end to end with fakes. Runs in conftest's temp dir, so runs/ is throwaway."""
import json
from pathlib import Path

from typer.testing import CliRunner

from fakes import FakeGateway, FakeSearch
from researchops.cli import app


def test_ask_prints_report_and_saves_run_files(monkeypatch):
    # Swap the two places that would create real (paid) clients.
    fake_gw = FakeGateway(texts={"write": "# Report\nmRNA works like this [1]."},
                          structured={"SearchQueries": {"queries": ["a", "b", "c"]}})
    monkeypatch.setattr("researchops.llm.gateway.LLMGateway", lambda: fake_gw)
    monkeypatch.setattr("researchops.tools.search.tavily", lambda: FakeSearch())

    result = CliRunner().invoke(app, ["ask", "How do mRNA vaccines work?"])

    assert result.exit_code == 0, result.output   # also proves `ask` is a subcommand (callback fix)
    assert "mRNA works like this [1]." in result.output
    [md] = Path("runs").glob("*.md")
    assert md.read_text(encoding="utf-8") == "# Report\nmRNA works like this [1]."
    stats = json.loads(md.with_suffix(".json").read_text())
    assert stats["sources"] == 6
