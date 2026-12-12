# src/researchops/cli.py  (Week 1 version; from Week 2 it runs the graph)
import asyncio
import json
import uuid
from pathlib import Path

import typer

app = typer.Typer(help="ResearchOps command line")


@app.callback()
def main():
    """ResearchOps command line."""
    # Not in S1.5: with only one command, Typer would make `ask` the whole program, so
    # `researchops ask "..."` would fail. An (empty) callback keeps `ask` a subcommand.


@app.command()
def ask(question: str):
    """researchops ask "How do mRNA vaccines work?" """
    from researchops.llm.gateway import LLMGateway
    from researchops.pipeline.baseline import baseline
    text, stats = asyncio.run(baseline(question, LLMGateway()))
    run_id = uuid.uuid4().hex[:8]
    Path("runs").mkdir(exist_ok=True)
    Path(f"runs/{run_id}.md").write_text(text, encoding="utf-8")
    Path(f"runs/{run_id}.json").write_text(json.dumps(stats, indent=2))
    typer.echo(f"{text}\n\n---\n{stats}  (saved runs/{run_id}.md)")
