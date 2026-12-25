# src/researchops/cli.py  (from Week 2 it runs the graph; Week 1's baseline() stays for T2.6)
import asyncio
import json
import logging
import time
import uuid
from collections import Counter
from pathlib import Path

import typer

app = typer.Typer(help="ResearchOps command line")


@app.callback()
def main():
    """ResearchOps command line."""
    # Not in S1.5: with only one command, Typer would make `ask` the whole program, so
    # `researchops ask "..."` would fail. An (empty) callback keeps `ask` a subcommand.


async def run_graph(question: str, run_id: str, gw) -> tuple[dict, list[dict]]:
    """Returns (final state, one verdict count per verify round).
    T3.6: astream instead of ainvoke. The second verify OVERWRITES state["verdicts"], so the
    before-revision verdicts would be lost; streaming lets the CLI keep each round without
    changing the graph. "updates" = what each node returned, as it finishes; "values" = the
    whole state after each step, so the last one is what ainvoke would have returned."""
    from researchops.graph.build import RECURSION_LIMIT, build_graph
    from researchops.graph.deps import Deps
    from researchops.tools.chunks import fastembed_embedder
    graph = build_graph(Deps(gw=gw, embed=fastembed_embedder()))
    final, rounds = {}, []
    async for mode, chunk in graph.astream(
            {"run_id": run_id, "question": question, "findings": [], "notes": []},
            config={"recursion_limit": RECURSION_LIMIT}, stream_mode=["updates", "values"]):
        if mode == "values":
            final = chunk
        elif "verify" in chunk:                        # {"verify": {"verdicts": [...]}}
            rounds.append(verify_round((chunk["verify"] or {}).get("verdicts", [])))
    return final, rounds


def verify_round(verdicts: list) -> dict:
    """T3.6: one round's counts and its unsupported-claim rate = (contradicted + not_found) / claims."""
    n = Counter(v.label for v in verdicts)
    rate = round((n["contradicted"] + n["not_found"]) / len(verdicts), 3) if verdicts else 0.0
    return {"claims": len(verdicts), "supported": n["supported"], "contradicted": n["contradicted"],
            "not_found": n["not_found"], "unsupported_rate": rate}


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


_OUR_HANDLER = "researchops"     # tag on the handlers setup_logging adds, so it can replace them


def setup_logging(verbose: bool, log_file: Path | None = None) -> logging.FileHandler | None:
    """Not in the plan. Two outputs (T3.5):
    - stderr: every step and LLM call with -v, otherwise only WARNINGs (the report stays on stdout);
    - log_file: ALWAYS everything at INFO, so a run can be read back afterwards.
    HTTP libraries stay at WARNING so their per-request lines don't drown ours."""
    fmt = logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)-28s %(message)s",
                            datefmt="%H:%M:%S")
    root = logging.getLogger()
    for h in [h for h in root.handlers if h.get_name() == _OUR_HANDLER]:
        root.removeHandler(h)          # a second ask() in the same process doesn't log twice
        h.close()
    root.setLevel(logging.INFO)
    screen = logging.StreamHandler()   # stderr
    screen.setLevel(logging.INFO if verbose else logging.WARNING)
    handlers: list[logging.Handler] = [screen]
    file = None
    if log_file is not None:
        file = logging.FileHandler(log_file, encoding="utf-8")
        file.setLevel(logging.INFO)
        handlers.append(file)
    for h in handlers:
        h.set_name(_OUR_HANDLER)
        h.setFormatter(fmt)
        root.addHandler(h)
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "fastembed", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return file


@app.command()
def ask(question: str,
        verbose: bool = typer.Option(False, "--verbose", "-v", help="Show each step as it runs.")):
    """researchops ask "How do mRNA vaccines work?" [-v]   (full log always in runs/<id>.log)"""
    run_id = uuid.uuid4().hex[:8]
    Path("runs").mkdir(exist_ok=True)
    log_path = Path(f"runs/{run_id}.log")
    log_file = setup_logging(verbose, log_path)
    log = logging.getLogger("researchops.cli")
    from researchops.config import get_settings
    from researchops.llm.gateway import LLMGateway
    s = get_settings()
    log.info("run %s started: %r", run_id, question)
    log.info("models: smart=%s fast=%s, thinking %s, max %d LLM calls in flight",
             s.model_smart, s.model_fast, "on" if s.llm_thinking else "off", s.llm_max_concurrency)
    try:
        gw = LLMGateway()
        t0 = time.perf_counter()
        final, rounds = asyncio.run(run_graph(question, run_id, gw))
        seconds = round(time.perf_counter() - t0, 2)
        # T3.5: finalize built the whole report: draft + notes + sources (D3) + Verification table.
        text = final["report"]
        usage = usage_summary(gw.usage)
        questions = {t.id: t.question for t in final["plan"].subtasks}
        verdict_of = {v.claim_id: v for v in final.get("verdicts", [])}
        stats = {"question": question, "seconds": seconds,
                 "sources": len(final["sources"]), "subtasks": len(final["plan"].subtasks),
                 "failed_subtasks": [f.subtask_id for f in final["findings"] if f.error],
                 "revisions": final.get("revisions", 0),
                 "verdicts": dict(Counter(v.label for v in final.get("verdicts", []))),
                 # T3.6: the rate before revision (round 1) and after (last round; the same
                 # round when there was no revise). "After" counts the claims re-extracted from
                 # the revised report, so it's a rate per report, not per claim.
                 "verify_rounds": rounds,
                 "unsupported_before": rounds[0]["unsupported_rate"] if rounds else None,
                 "unsupported_after": rounds[-1]["unsupported_rate"] if rounds else None,
                 "claims_unchecked": final.get("claims_unchecked", 0),     # D10: beyond MAX_CLAIMS
                 "usage": usage,
                 # D5: what each researcher found, so a cut-off summary can be seen, not just counted.
                 "findings": [{"subtask_id": f.subtask_id, "question": questions.get(f.subtask_id),
                               "error": f.error, "sources": len(f.sources), "summary": f.summary}
                              for f in sorted(final["findings"], key=lambda f: f.subtask_id)],
                 # T3.5: every final claim with its verdict (the same rows as the report's table).
                 "claims": [{"id": c.id, "text": c.text, "cited_sources": c.cited_sources,
                             **(verdict_of[c.id].model_dump(exclude={"claim_id"})
                                if c.id in verdict_of else {"label": "not_found"})}
                            for c in final.get("claims", [])]}
        Path(f"runs/{run_id}.md").write_text(text, encoding="utf-8")
        Path(f"runs/{run_id}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
        log.info("run %s finished in %.2fs: %d LLM calls, %d in / %d out tokens, %d cut off",
                 run_id, seconds, usage["calls"], usage["in_tokens"], usage["out_tokens"],
                 len(usage["cut_offs"]))
        for agent, a in usage["by_agent"].items():
            log.info("  %-10s %2d calls  %6d in  %5d out  %d cut off",
                     agent, a["calls"], a["in"], a["out"], a["cut_off"])
        for i, r in enumerate(rounds, 1):
            log.info("  verify round %d: %d claims, %d supported, %d contradicted, %d not_found "
                     "-> unsupported %.1f%%", i, r["claims"], r["supported"], r["contradicted"],
                     r["not_found"], 100 * r["unsupported_rate"])
        log.info("final verdicts %s after %d revision(s), %d claims unchecked; saved runs/%s.md and .json",
                 stats["verdicts"], stats["revisions"], stats["claims_unchecked"], run_id)
    except Exception:
        log.exception("run %s failed", run_id)     # the traceback goes into the log file too
        raise
    finally:
        if log_file is not None:
            logging.getLogger().removeHandler(log_file)
            log_file.close()
    short = {k: stats[k] for k in ("seconds", "sources", "subtasks", "failed_subtasks",
                                   "revisions", "verdicts")}
    short |= {"unsupported": " -> ".join(f"{100 * r['unsupported_rate']:.1f}%" for r in rounds),
              "claims_unchecked": stats["claims_unchecked"],
              "in_tokens": usage["in_tokens"], "out_tokens": usage["out_tokens"],
              "cut_offs": len(usage["cut_offs"])}
    typer.echo(f"{text}\n\n---\n{short}\n(saved runs/{run_id}.md, details in .json, "
               f"full log in .log)")
