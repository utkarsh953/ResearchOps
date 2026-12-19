# src/researchops/cli.py  (from Week 2 it runs the graph; Week 1's baseline() stays for T2.6)
import asyncio
import json
import logging
import time
import uuid
from pathlib import Path

import typer

app = typer.Typer(help="ResearchOps command line")


@app.callback()
def main():
    """ResearchOps command line."""
    # Not in S1.5: with only one command, Typer would make `ask` the whole program, so
    # `researchops ask "..."` would fail. An (empty) callback keeps `ask` a subcommand.


async def run_graph(question: str, run_id: str) -> dict:
    from researchops.graph.build import RECURSION_LIMIT, build_graph
    from researchops.graph.deps import Deps
    from researchops.llm.gateway import LLMGateway
    graph = build_graph(Deps(gw=LLMGateway()))
    return await graph.ainvoke({"run_id": run_id, "question": question, "findings": [], "notes": []},
                               config={"recursion_limit": RECURSION_LIMIT})


def setup_logging(verbose: bool) -> None:
    # Not in the plan: `-v` shows each graph step and LLM call on stderr (the report stays on
    # stdout). HTTP libraries stay at WARNING so their per-request lines don't drown ours.
    fmt = "%(asctime)s.%(msecs)03d %(levelname)-7s %(name)-28s %(message)s"
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format=fmt,
                        datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@app.command()
def ask(question: str,
        verbose: bool = typer.Option(False, "--verbose", "-v", help="Show each step as it runs.")):
    """researchops ask "How do mRNA vaccines work?" [-v]"""
    setup_logging(verbose)
    from researchops.tools.search import sources_section
    run_id = uuid.uuid4().hex[:8]
    t0 = time.perf_counter()
    final = asyncio.run(run_graph(question, run_id))
    # D3: code appends the numbered [n] -> URL list, the same numbering the writer saw.
    text = final["draft"] + sources_section(final["sources"])
    # Token totals and cut-off detection arrive in T2.6 (gateway usage tally).
    stats = {"seconds": round(time.perf_counter() - t0, 2), "sources": len(final["sources"]),
             "subtasks": len(final["plan"].subtasks),
             "failed_subtasks": [f.subtask_id for f in final["findings"] if f.error]}
    Path("runs").mkdir(exist_ok=True)
    Path(f"runs/{run_id}.md").write_text(text, encoding="utf-8")
    Path(f"runs/{run_id}.json").write_text(json.dumps(stats, indent=2))
    typer.echo(f"{text}\n\n---\n{stats}  (saved runs/{run_id}.md)")
