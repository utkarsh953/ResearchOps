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


async def run_graph(question: str, run_id: str, gw) -> dict:
    from researchops.graph.build import RECURSION_LIMIT, build_graph
    from researchops.graph.deps import Deps
    from researchops.tools.chunks import fastembed_embedder
    graph = build_graph(Deps(gw=gw, embed=fastembed_embedder()))
    return await graph.ainvoke({"run_id": run_id, "question": question, "findings": [], "notes": []},
                               config={"recursion_limit": RECURSION_LIMIT})


def usage_summary(usage: list[dict]) -> dict:
    """Not in the plan (D5): totals over every LLM call in the run, per agent, and each
    call that was cut off (stop_reason "max_tokens")."""
    by_agent: dict[str, dict] = {}
    for u in usage:
        a = by_agent.setdefault(u["agent"], {"calls": 0, "in": 0, "out": 0, "cut_off": 0})
        a["calls"] += 1
        a["in"] += u["in"]
        a["out"] += u["out"]
        a["cut_off"] += u["stop"] == "max_tokens"
    return {"calls": len(usage), "in_tokens": sum(u["in"] for u in usage),
            "out_tokens": sum(u["out"] for u in usage), "by_agent": by_agent,
            "cut_offs": [f"{u['agent']}/{u['task']} out={u['out']}" for u in usage
                         if u["stop"] == "max_tokens"],
            "models": sorted({u["model"] for u in usage})}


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
    from researchops.llm.gateway import LLMGateway
    from researchops.tools.search import sources_section
    run_id = uuid.uuid4().hex[:8]
    gw = LLMGateway()
    t0 = time.perf_counter()
    final = asyncio.run(run_graph(question, run_id, gw))
    # D3: code appends the numbered [n] -> URL list, the same numbering the writer saw.
    text = final["draft"] + sources_section(final["sources"])
    usage = usage_summary(gw.usage)
    questions = {t.id: t.question for t in final["plan"].subtasks}
    stats = {"question": question, "seconds": round(time.perf_counter() - t0, 2),
             "sources": len(final["sources"]), "subtasks": len(final["plan"].subtasks),
             "failed_subtasks": [f.subtask_id for f in final["findings"] if f.error],
             "usage": usage,
             # D5: what each researcher found, so a cut-off summary can be seen, not just counted.
             "findings": [{"subtask_id": f.subtask_id, "question": questions.get(f.subtask_id),
                           "error": f.error, "sources": len(f.sources), "summary": f.summary}
                          for f in sorted(final["findings"], key=lambda f: f.subtask_id)]}
    Path("runs").mkdir(exist_ok=True)
    Path(f"runs/{run_id}.md").write_text(text, encoding="utf-8")
    Path(f"runs/{run_id}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    short = {k: stats[k] for k in ("seconds", "sources", "subtasks", "failed_subtasks")}
    short |= {"in_tokens": usage["in_tokens"], "out_tokens": usage["out_tokens"],
              "cut_offs": len(usage["cut_offs"])}
    typer.echo(f"{text}\n\n---\n{short}  (saved runs/{run_id}.md, details in .json)")
