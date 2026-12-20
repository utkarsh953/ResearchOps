# src/researchops/llm/gateway.py  (Week 2: + retries and a concurrency cap, S2.4)
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import TypeVar

import anthropic
from anthropic import AsyncAnthropic, Omit, omit
from pydantic import BaseModel
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_random_exponential

from researchops.config import get_settings
from researchops.llm.router import Task, models_for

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


def _log_call(agent, task, model, tokens_in, tokens_out, ms, stop) -> None:
    # Not in the plan: one line per LLM call, shown with `researchops ask -v`. Never the
    # prompt or the key, only sizes. A cut-off answer is a WARNING so it always shows.
    level = logging.WARNING if stop == "max_tokens" else logging.INFO
    log.log(level, "LLM %s/%s model=%s in=%d out=%d %.0fms stop=%s",
            agent, task, model, tokens_in, tokens_out, ms, stop)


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
    latency_ms: float
    stop_reason: str | None    # "max_tokens" means the answer was cut off!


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

    async def _call_with_retries(self, model: str, call, *, label: str = ""):
        # S2.4 without the circuit breaker lines (T2.5, optional): breaker.before_call(),
        # on_failure() in an `except RETRYABLE`, on_success() after the loop.
        async for attempt in AsyncRetrying(
                retry=retry_if_exception_type(RETRYABLE),
                wait=self.RETRY_WAIT,
                stop=stop_after_attempt(MAX_ATTEMPTS), reraise=True,
                before_sleep=lambda rs: _log_retry(label, rs)):
            with attempt:
                async with self._slots:        # W2: cap calls in flight
                    resp = await call(model)
        return resp

    async def complete(self, *, task: Task, agent: str, system: str, user: str,
                       max_tokens: int = 1024) -> LLMResult:
        model = models_for(task)[0]
        start = time.perf_counter()
        resp = await self._call_with_retries(model, lambda m: self.client.messages.create(
            model=m, max_tokens=max_tokens, system=system, thinking=thinking_for(m),
            messages=[{"role": "user", "content": user}]), label=f"{agent}/{task}")
        result = LLMResult(text="".join(b.text for b in resp.content if b.type == "text"),
                           model=model, input_tokens=resp.usage.input_tokens,
                           output_tokens=resp.usage.output_tokens,
                           latency_ms=(time.perf_counter() - start) * 1000,
                           stop_reason=resp.stop_reason)
        _log_call(agent, task, result.model, result.input_tokens, result.output_tokens,
                  result.latency_ms, result.stop_reason)
        return result

    async def complete_structured(self, *, task: Task, agent: str, system: str, user: str,
                                  schema: type[T], max_tokens: int = 1024) -> T:
        """Structured output: the API constrains the answer to the JSON Schema of `schema`,
        and the SDK validates it into a Pydantic object."""
        model = models_for(task)[0]
        start = time.perf_counter()
        resp = await self._call_with_retries(model, lambda m: self.client.messages.parse(
            model=m, max_tokens=max_tokens, system=system, thinking=thinking_for(m),
            messages=[{"role": "user", "content": user}], output_format=schema),
            label=f"{agent}/{task}")
        _log_call(agent, task, model, resp.usage.input_tokens, resp.usage.output_tokens,
                  (time.perf_counter() - start) * 1000, resp.stop_reason)
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise ValueError(f"No complete structured output (stop_reason={resp.stop_reason})")
        return resp.parsed_output
