# src/researchops/llm/gateway.py  (Week 2: + retries, concurrency cap (S2.4), breaker + fallback (S2.6);
#                                   Week 4: + one Langfuse generation per provider call (S4.1b))
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

import anthropic
from anthropic import AsyncAnthropic, Omit, omit
from pydantic import BaseModel
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_random_exponential

from researchops.config import get_settings
from researchops.llm.breaker import CircuitBreaker, CircuitOpen
from researchops.llm.router import Task, models_for
from researchops.observability.tracing import name_generation, observe, record_generation

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)

# W2: what we retry. InternalServerError covers 500/503/529 (overloaded);
# APIConnectionError covers network errors and timeouts.
# 400 (BadRequestError) and 401 are NOT retried: they are our bugs.
RETRYABLE = (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError)
MAX_ATTEMPTS = 4

# Not in S1.1 (D2). Each model has its own "thinking off" switch; the wrong one is a 400 error
# (Sonnet 5.5 rejects "disabled"). Model details live here, never in agent code.
_THINKING_OFF: dict[str, dict] = {
    "claude-haiku-5-5": {"type": "disabled"},          # valid at effort high or below (default: medium)
    "claude-sonnet-5-5": {"type": "between_tools"},    # Sonnet 5.5's off switch
}


def thinking_for(model: str) -> dict | Omit:
    """The `thinking` request field for `model`. `omit` = send nothing (the model's default),
    used when thinking is enabled in settings, or for a model we have no off switch for."""
    if get_settings().llm_thinking:
        return omit
    return _THINKING_OFF.get(model, omit)


def _log_call(agent, task, model, tokens_in, tokens_out, ms, stop, wait_ms=0.0) -> None:
    # Not in the plan: one line per LLM call, shown with `researchops ask -v`. Never the
    # prompt or the key, only sizes. A cut-off answer is a WARNING so it always shows.
    level = logging.WARNING if stop == "max_tokens" else logging.INFO
    # Week 4 (D11): the same numbers as `extra` fields, so they become keys in the JSON log
    # (filter by agent, sum tokens). The text log shows only the message, as before.
    # ms = the model's time for the attempt that answered; wait = time spent queueing for one of
    # the llm_max_concurrency slots (T4.1 fix: before, ms included the wait, e.g. 8-30 s verify calls).
    log.log(level, "LLM %s/%s model=%s in=%d out=%d %.0fms wait=%.0fms stop=%s",
            agent, task, model, tokens_in, tokens_out, ms, wait_ms, stop,
            extra={"agent": agent, "task": task, "model": model, "tokens_in": tokens_in,
                   "tokens_out": tokens_out, "ms": round(ms), "wait_ms": round(wait_ms), "stop": stop})


def _log_retry(label, retry_state) -> None:
    # Not in the plan: each retry is a WARNING, so it shows even without -v.
    err = retry_state.outcome.exception()
    log.warning("retrying %s after %s (attempt %d of %d, waiting %.1fs)", label,
                type(err).__name__, retry_state.attempt_number, MAX_ATTEMPTS,
                retry_state.next_action.sleep)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float          # the model's time only (T4.1 fix), not the wait for a slot
    stop_reason: str | None    # "max_tokens" means the answer was cut off!
    wait_ms: float = 0.0       # not in the plan (T4.1): time queued for a concurrency slot


class LLMGateway:
    # Not inline as in S2.4: a class attribute, so tests can swap in wait_none() (no sleeping).
    RETRY_WAIT = wait_random_exponential(multiplier=1, max=20)  # backoff + jitter

    def __init__(self, client: AsyncAnthropic | None = None):
        s = get_settings()
        # max_retries=0: the SDK would retry twice by default, out of sight. Retries now
        # happen only in _call_with_retries (visible, counted, tested).
        self.client = client or AsyncAnthropic(api_key=s.anthropic_api_key, timeout=s.llm_timeout_s,
                                               max_retries=0)
        self._slots = asyncio.Semaphore(s.llm_max_concurrency)   # W2: cap calls in flight
        self._breakers: dict[str, CircuitBreaker] = {}             # T2.5: one per model
        # Not in the plan (D5): one entry per successful call, so a run can report its total
        # tokens and every cut-off. Counts only, no prices: W5's cost tracking replaces it.
        self.usage: list[dict] = []

    # ---------- public API ----------
    async def complete(self, *, task: Task, agent: str, system: str, user: str,
                       max_tokens: int = 1024) -> LLMResult:
        async def call(model: str):
            return await self.client.messages.create(
                model=model, max_tokens=max_tokens, system=system, thinking=thinking_for(model),
                messages=[{"role": "user", "content": user}])
        resp, model, ms, wait_ms = await self._run(task, agent, call)
        result = LLMResult(text="".join(b.text for b in resp.content if b.type == "text"),
                           model=model, input_tokens=resp.usage.input_tokens,
                           output_tokens=resp.usage.output_tokens, latency_ms=ms,
                           stop_reason=resp.stop_reason, wait_ms=wait_ms)
        self._record(agent, task, model, result.input_tokens, result.output_tokens, ms,
                     result.stop_reason, wait_ms)
        return result

    async def complete_structured(self, *, task: Task, agent: str, system: str, user: str,
                                  schema: type[T], max_tokens: int = 1024) -> T:
        """Structured output: the API constrains the answer to the JSON Schema of `schema`,
        and the SDK validates it into a Pydantic object."""
        async def call(model: str):
            return await self.client.messages.parse(
                model=model, max_tokens=max_tokens, system=system, thinking=thinking_for(model),
                messages=[{"role": "user", "content": user}], output_format=schema)
        resp, model, ms, wait_ms = await self._run(task, agent, call)
        self._record(agent, task, model, resp.usage.input_tokens, resp.usage.output_tokens, ms,
                     resp.stop_reason, wait_ms)
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise ValueError(f"No complete structured output (stop_reason={resp.stop_reason})")
        return resp.parsed_output

    # ---------- internals ----------
    def _record(self, agent, task, model, tokens_in, tokens_out, ms, stop, wait_ms=0.0) -> None:
        _log_call(agent, task, model, tokens_in, tokens_out, ms, stop, wait_ms)
        self.usage.append({"agent": agent, "task": task, "model": model, "in": tokens_in,
                           "out": tokens_out, "ms": round(ms), "wait_ms": round(wait_ms), "stop": stop})

    def _breaker(self, model: str) -> CircuitBreaker:
        return self._breakers.setdefault(model, CircuitBreaker())

    async def _run(self, task: Task, agent: str, call: Callable[[str], Awaitable]):
        """Try the primary model, then the fallback (W2). Each try: breaker -> retries.
        Week 2 part of S5.2b: W5 adds the budget (reserve/settle) and cost; W4 adds @observe."""
        last_error: Exception | None = None
        # Not in S5.2b: dedupe, so [haiku, haiku] (both settings on one model) is tried once,
        # not twice in a row against a model that just failed.
        models = list(dict.fromkeys(models_for(task)))
        for i, model in enumerate(models):
            try:
                resp, ms, wait_ms = await self._call_with_retries(model, call, agent=agent, task=task)
            except (CircuitOpen, *RETRYABLE) as e:
                last_error = e
                if i + 1 < len(models):   # not in the plan: say so when we switch models
                    log.warning("%s/%s: %s failed (%s), falling back to %s",
                                agent, task, model, type(e).__name__, models[i + 1])
                continue          # provider trouble: try the fallback model
            # any other exception (400 etc.) is not caught: our bug, don't hide it
            return resp, model, ms, wait_ms
        raise last_error  # every model failed

    async def _call_with_retries(self, model: str, call, *, agent: str = "", task: str = ""):
        """Returns (response, ms, wait_ms). T4.1 fix (not in the plan): ms is timed INSIDE the
        slot, so it is the model's time for the attempt that answered; wait_ms is the time spent
        queueing for a slot (all attempts). Retry backoff sleeps are in neither."""
        label = f"{agent}/{task}"
        breaker = self._breaker(model)
        breaker.before_call()   # raises CircuitOpen immediately if the model is failing
        waited = ms = 0.0
        try:
            async for attempt in AsyncRetrying(
                    retry=retry_if_exception_type(RETRYABLE),
                    wait=self.RETRY_WAIT,
                    stop=stop_after_attempt(MAX_ATTEMPTS), reraise=True,
                    before_sleep=lambda rs: _log_retry(label, rs)):
                with attempt:
                    queued = time.perf_counter()
                    async with self._slots:        # W2: cap calls in flight
                        started = time.perf_counter()
                        waited += started - queued
                        resp = await self._send(model, call, agent=agent, task=task,
                                                wait_ms=(started - queued) * 1000)
                        ms = (time.perf_counter() - started) * 1000
        except RETRYABLE:
            was = breaker.state
            breaker.on_failure()
            if breaker.state == "open" and was != "open":   # not in the plan: log the switch
                log.warning("circuit OPEN for %s after %d failed calls; skipping it for %.0fs",
                            model, breaker.failures, breaker.reset_after)
            raise
        breaker.on_success()
        return resp, ms, waited * 1000

    # W4 (S4.1b): "decorate the method that makes the provider call". It runs inside the slot,
    # so a generation measures the model's time, not the queue (T4.1 fix), and each HTTP attempt
    # is its own generation: a retried call shows one ERROR generation, then the one that
    # answered. Prompts and answers are NOT sent (capture_input/output=False), only what
    # record_generation attaches. Without keys this is a no-op wrapper.
    @observe(name="llm_call", as_type="generation", capture_input=False, capture_output=False)
    async def _send(self, model: str, call, *, agent: str, task: str, wait_ms: float = 0.0):
        name_generation(model=model, agent=agent, task=task, wait_ms=wait_ms)
        resp = await call(model)
        record_generation(model=model, agent=agent, task=task, usage=resp.usage,    # cost: W5
                          stop_reason=resp.stop_reason)
        return resp
