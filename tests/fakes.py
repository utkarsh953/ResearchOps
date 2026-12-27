# tests/fakes.py  (Week 1, grows with the project) — no API calls, no cost
import asyncio
import re
import zlib

import numpy as np

from researchops.llm.gateway import LLMResult


class FakeGateway:
    """Drop-in replacement for LLMGateway in tests.
    texts:      task -> reply text            (for complete / stream)
    structured: schema name -> dict, or a function(user_text) -> dict
    fail_on:    text snippets; a call whose user text contains one raises RuntimeError
    delay:      seconds each structured call waits (Week 3: lets parallel calls overlap)"""

    def __init__(self, texts=None, structured=None, fail_on=(), delay=0.0):
        self.texts, self.structured, self.calls = texts or {}, structured or {}, []
        self.fail_on, self.delay = tuple(fail_on), delay
        self.in_flight = self.peak_in_flight = 0   # most structured calls running at once
        self.usage = []          # same shape as LLMGateway.usage (D5)
        self.max_tokens = []     # (agent, max_tokens) per call, to check each agent's limit
        self.systems = []        # T4.5: (agent, task, system prompt) per call

    def _maybe_fail(self, user):
        if any(snippet in user for snippet in self.fail_on):
            raise RuntimeError("fake LLM failure")

    def _result(self, task, agent="fake"):
        self.usage.append({"agent": agent, "task": task, "model": "fake", "in": 10, "out": 10,
                           "ms": 1, "wait_ms": 0, "stop": "end_turn"})
        text = self.texts.get(task, f"fake {task}")
        return LLMResult(text=text, model="fake", input_tokens=10, output_tokens=10,
                         latency_ms=1.0, stop_reason="end_turn")

    async def complete(self, *, task, agent, system, user, max_tokens=1024, cached_context=None):
        self.calls.append((task, agent, user))
        self.systems.append((agent, task, system))
        self.max_tokens.append((agent, max_tokens))
        self._maybe_fail(user)
        return self._result(task, agent)

    async def complete_structured(self, *, task, agent, system, user, schema, **kw):
        self.calls.append((task, agent, user))
        self.systems.append((agent, task, system))
        self.max_tokens.append((agent, kw.get("max_tokens", 1024)))
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.in_flight -= 1
        self._maybe_fail(user)
        self._result(task, agent)    # record usage like a real structured call
        value = self.structured[schema.__name__]
        return schema.model_validate(value(user) if callable(value) else value)


class FakeSearch:
    """Stands in for AsyncTavilyClient. fail_on: queries that raise."""
    def __init__(self, fail_on=()):
        self.fail_on, self.queries = set(fail_on), []

    async def search(self, query, max_results=5, **kw):
        self.queries.append(query)
        if query in self.fail_on:
            raise TimeoutError("search timed out")
        return {"results": [{"url": f"https://example.org/{abs(hash(query))}/{i}",
                             "title": f"{query} {i}",
                             "content": f"{query} fact number {i}. The sky is blue."}
                            for i in range(2)]}


def fake_embed(texts, dim: int = 512) -> np.ndarray:
    """Week 3: a tiny bag-of-words stand-in for fastembed (no model download).
    Each word adds 1 to one slot, so texts that share words point the same way.
    crc32, not hash(): Python's hash() changes between runs, crc32 never does."""
    texts = list(texts)
    vecs = np.zeros((len(texts), dim))
    for row, text in enumerate(texts):
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vecs[row, zlib.crc32(word.encode()) % dim] += 1
    return vecs


# Week 3: fake fact-check answers for graph-level tests. FakeSearch content always contains
# "The sky is blue.", so this quote really is in chunk S1#1 and survives quote_is_real.
FACT_CHECK_OK = {
    "Claims": {"claims": [{"id": "c1", "text": "A is true.", "cited_sources": [1]},
                          {"id": "c2", "text": "The sky is blue.", "cited_sources": [1]}]},
    "Verdict": {"claim_id": "x", "label": "supported", "evidence_chunk_id": "S1#1",
                "quote": "The sky is blue."},
}
