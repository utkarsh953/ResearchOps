# src/researchops/llm/gateway.py  (Week 1 version: one door, nothing fancy yet)
import time
from dataclasses import dataclass
from typing import TypeVar

from anthropic import AsyncAnthropic
from pydantic import BaseModel

from researchops.config import get_settings
from researchops.llm.router import Task, models_for

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    stop_reason: str | None    # "max_tokens" means the answer was cut off!


class LLMGateway:
    def __init__(self, client: AsyncAnthropic | None = None):
        s = get_settings()
        # The SDK retries twice by default; in Week 2 we take retries over ourselves.
        self.client = client or AsyncAnthropic(api_key=s.anthropic_api_key, timeout=s.llm_timeout_s)

    async def complete(self, *, task: Task, agent: str, system: str, user: str,
                       max_tokens: int = 1024) -> LLMResult:
        model = models_for(task)[0]
        start = time.perf_counter()
        resp = await self.client.messages.create(
            model=model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}])
        return LLMResult(text="".join(b.text for b in resp.content if b.type == "text"),
                         model=model, input_tokens=resp.usage.input_tokens,
                         output_tokens=resp.usage.output_tokens,
                         latency_ms=(time.perf_counter() - start) * 1000,
                         stop_reason=resp.stop_reason)

    async def complete_structured(self, *, task: Task, agent: str, system: str, user: str,
                                  schema: type[T], max_tokens: int = 1024) -> T:
        """Structured output: the API constrains the answer to the JSON Schema of `schema`,
        and the SDK validates it into a Pydantic object."""
        resp = await self.client.messages.parse(
            model=models_for(task)[0], max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}], output_format=schema)
        if resp.stop_reason == "max_tokens" or resp.parsed_output is None:
            raise ValueError(f"No complete structured output (stop_reason={resp.stop_reason})")
        return resp.parsed_output
