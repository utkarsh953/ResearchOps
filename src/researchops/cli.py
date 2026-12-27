# src/researchops/cli.py  (from Week 2 it runs the graph; Week 1's baseline() stays for T2.6)
import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections import Counter
from pathlib import Path

import structlog
import typer

from researchops.observability.logging import json_formatter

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


async def traced_run(run_id: str, user_id: str, question: str, gw, tags: list[str]):
    """S4.1b: the whole run is one Langfuse trace (a span named "research_run"), grouped by
    session_id=run_id; every LLM call inside becomes a generation under it.
    Not in S4.1b: capture_input/output=False, because the inputs include the gateway object and
    the output is the whole state (all sources, claims, the report). Only the question goes."""
    from researchops.observability.tracing import get_client, observe, propagate_attributes

    @observe(name="research_run", capture_input=False, capture_output=False)
    async def _run():
        with contextlib.suppress(Exception):          # tracing must never break a run
            get_client().update_current_span(input={"question": question})
        with propagate_attributes(session_id=run_id, user_id=user_id, tags=tags):
            return await run_graph(question, run_id, gw)
    return await _run()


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


def setup_logging(verbose: bool, log_file: Path | None = None,
                  json_file: Path | None = None) -> list[logging.FileHandler]:
    """Not in the plan. Three outputs (T3.5, T4.1):
    - stderr: every step and LLM call with -v, otherwise only WARNINGs (the report stays on stdout);
    - log_file: ALWAYS everything at INFO as readable text, so a run can be read back afterwards;
    - json_file (W4, D11): the SAME records, one JSON object per line, each with run_id
      (S4.1's format: for filtering and tools; W7/W9 ship these lines to CloudWatch).
    HTTP libraries stay at WARNING so their per-request lines don't drown ours.
    Returns the file handlers, for the caller to close."""
    fmt = logging.Formatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(name)-28s %(message)s",
                            datefmt="%H:%M:%S")
    root = logging.getLogger()
    for h in [h for h in root.handlers if h.get_name() == _OUR_HANDLER]:
        root.removeHandler(h)          # a second ask() in the same process doesn't log twice
        h.close()
    root.setLevel(logging.INFO)
    screen = logging.StreamHandler()   # stderr
    screen.setLevel(logging.INFO if verbose else logging.WARNING)
    files: list[logging.FileHandler] = []
    if log_file is not None:
        files.append(logging.FileHandler(log_file, encoding="utf-8"))
        files[-1].setFormatter(fmt)
    if json_file is not None:
        files.append(logging.FileHandler(json_file, encoding="utf-8"))
        files[-1].setFormatter(json_formatter())
    screen.setFormatter(fmt)
    for h in files:
        h.setLevel(logging.INFO)
    for h in [screen, *files]:
        h.set_name(_OUR_HANDLER)
        root.addHandler(h)
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "fastembed", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return files


@app.command()
def ask(question: str,
        verbose: bool = typer.Option(False, "--verbose", "-v", help="Show each step as it runs.")):
    """researchops ask "How do mRNA vaccines work?" [-v]   (full log always in runs/<id>.log)"""
    run_id = uuid.uuid4().hex[:8]
    Path("runs").mkdir(exist_ok=True)
    log_files = setup_logging(verbose, Path(f"runs/{run_id}.log"), Path(f"runs/{run_id}.jsonl"))
    # S4.1: bind run_id once; from here every log line (JSON file) carries it, including lines
    # from parallel researchers and verify calls, which inherit this context.
    structlog.contextvars.bind_contextvars(run_id=run_id)
    log = logging.getLogger("researchops.cli")
    from researchops.config import get_settings
    from researchops.llm.gateway import LLMGateway
    from researchops.observability.tracing import flush_tracing, init_tracing
    from researchops.prompts.loader import active_tags
    s = get_settings()
    prompts = active_tags()      # T4.5 (S4.6): e.g. "planner@v1#850b54", one per active prompt
    log.info("run %s started: %r", run_id, question,
             extra={"event_name": "run_started", "question_len": len(question),
                    "prompt_versions": prompts})
    log.info("models: smart=%s fast=%s, thinking %s, max %d LLM calls in flight",
             s.model_smart, s.model_fast, "on" if s.llm_thinking else "off", s.llm_max_concurrency)
    log.info("prompts: %s", ", ".join(prompts))
    init_tracing(s.langfuse_public_key, s.langfuse_secret_key, s.langfuse_base_url)
    try:
        gw = LLMGateway()
        t0 = time.perf_counter()
        # S4.6: prompt tags on the trace; not in S4.6: the model names too (kept from T4.1), so
        # Langfuse can filter runs by model as well as by prompt version.
        tags = sorted({s.model_smart, s.model_fast}) + prompts
        final, rounds = asyncio.run(traced_run(run_id, "cli", question, gw, tags))
        seconds = round(time.perf_counter() - t0, 2)
        # T3.5: finalize built the whole report: draft + notes + sources (D3) + Verification table.
        text = final["report"]
        usage = usage_summary(gw.usage)
        questions = {t.id: t.question for t in final["plan"].subtasks}
        verdict_of = {v.claim_id: v for v in final.get("verdicts", [])}
        stats = {"question": question, "prompt_versions": prompts, "seconds": seconds,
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
                 len(usage["cut_offs"]),
                 extra={"event_name": "run_finished", "seconds": seconds, "llm_calls": usage["calls"],
                        "tokens_in": usage["in_tokens"], "tokens_out": usage["out_tokens"],
                        "revisions": stats["revisions"], "unsupported_after": stats["unsupported_after"]})
        for agent, a in usage["by_agent"].items():
            log.info("  %-10s %2d calls  %6d in  %5d out  %d cut off",
                     agent, a["calls"], a["in"], a["out"], a["cut_off"])
        for i, r in enumerate(rounds, 1):
            log.info("  verify round %d: %d claims, %d supported, %d contradicted, %d not_found "
                     "-> unsupported %.1f%%", i, r["claims"], r["supported"], r["contradicted"],
                     r["not_found"], 100 * r["unsupported_rate"])
        log.info("final verdicts %s after %d revision(s), %d claims unchecked; saved runs/%s.md, .json, "
                 ".log and .jsonl",
                 stats["verdicts"], stats["revisions"], stats["claims_unchecked"], run_id)
    except Exception:
        log.exception("run %s failed", run_id)     # the traceback goes into the log file too
        raise
    finally:
        flush_tracing()                  # W4: send the trace before the process exits
        structlog.contextvars.clear_contextvars()
        for h in log_files:
            logging.getLogger().removeHandler(h)
            h.close()
    short = {k: stats[k] for k in ("seconds", "sources", "subtasks", "failed_subtasks",
                                   "revisions", "verdicts")}
    short |= {"unsupported": " -> ".join(f"{100 * r['unsupported_rate']:.1f}%" for r in rounds),
              "claims_unchecked": stats["claims_unchecked"],
              "in_tokens": usage["in_tokens"], "out_tokens": usage["out_tokens"],
              "cut_offs": len(usage["cut_offs"])}
    typer.echo(f"{text}\n\n---\n{short}\n(saved runs/{run_id}.md, details in .json, "
               f"full log in .log, JSON log in .jsonl)")
