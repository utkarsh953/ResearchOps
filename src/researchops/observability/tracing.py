# src/researchops/observability/tracing.py  (Week 4)
# Langfuse reads LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY / LANGFUSE_HOST from the
# environment. Without keys, @observe still runs your code; nothing is exported.
# (Here: init_tracing() passes them from Settings, and langfuse 5.3 calls the host LANGFUSE_BASE_URL.)
import contextlib
import logging

from langfuse import Langfuse, get_client, observe, propagate_attributes  # noqa: F401  (re-exported)
from langfuse.span_filter import is_langfuse_span

log = logging.getLogger(__name__)


def name_generation(*, model: str, agent: str, task: str, wait_ms: float = 0.0) -> None:
    """Not in S4.1b: name the current generation "agent/task" when the attempt STARTS, so an
    attempt that fails (and is retried) shows as e.g. "verifier/verify" (ERROR), not "llm_call".
    wait_ms: how long this attempt queued for a concurrency slot before it was sent. The
    generation's own duration is the model's time only, so the queueing goes in metadata."""
    with contextlib.suppress(Exception):
        get_client().update_current_generation(
            name=f"{agent}/{task}", model=model,
            metadata={"agent": agent, "task": task, "wait_ms": round(wait_ms)})


def record_generation(*, model: str, agent: str, task: str, usage, cost: float | None = None,
                      stop_reason: str | None = None) -> None:
    """Attach model, tokens and cost to the current Langfuse generation.
    Not in S4.1b: stop_reason goes in metadata, and a cut-off answer (stop_reason "max_tokens")
    makes the generation a WARNING, so cut-offs stand out in Langfuse as they do in the log.
    (Metadata updates add keys: agent, task and wait_ms from name_generation stay.)"""
    cut_off = stop_reason == "max_tokens"
    with contextlib.suppress(Exception):   # tracing must never break a run
        get_client().update_current_generation(
            # Not in S4.1b: name each generation "agent/task", so the trace reads
            # "verifier/verify" instead of 75 boxes all called "llm_call".
            name=f"{agent}/{task}",
            model=model,
            metadata={"agent": agent, "task": task, "stop_reason": stop_reason},
            **({"level": "WARNING", "status_message": "cut off at max_tokens"} if cut_off else {}),
            usage_details={
                "input": usage.input_tokens,
                "output": usage.output_tokens,
                "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None) or 0,
                "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None) or 0,
            },
            # Not in S4.1b: cost is optional until W5 adds the price table (llm/pricing.py).
            **({"cost_details": {"total": cost}} if cost is not None else {}),
        )


def init_tracing(public_key: str | None, secret_key: str | None, base_url: str) -> bool:
    """Not in S4.1b. Settings read .env WITHOUT exporting it, so Langfuse can't see the keys
    in the environment: create the client from Settings instead; get_client() then returns it.
    Without keys: tracing off, nothing leaves the machine, and Langfuse's per-call warning
    ("initialized without public_key") is silenced. Returns whether traces are exported."""
    if public_key and secret_key:
        # should_export_span: only spans made by the Langfuse SDK (our research_run and the
        # agent/task generations). The Anthropic SDK (2.18+) makes its own OpenTelemetry span per
        # request ("anthropic.messages.create", metadata only, no prompts), and Langfuse's default
        # filter exports every gen_ai span, so each LLM call showed up twice and its cost counted
        # twice (first real trace, run 8e74ee5d).
        Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url,
                 should_export_span=is_langfuse_span)
        log.info("tracing: on, sending traces to %s", base_url)      # never the keys
        return True
    logging.getLogger("langfuse").setLevel(logging.ERROR)
    Langfuse(tracing_enabled=False)
    log.info("tracing: off (no LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY in .env)")
    return False


def flush_tracing() -> None:
    """Not in S4.1b: send what's buffered before a short-lived process (the CLI) exits."""
    with contextlib.suppress(Exception):
        get_client().flush()
