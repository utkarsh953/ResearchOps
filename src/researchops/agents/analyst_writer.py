# src/researchops/agents/analyst_writer.py  (Week 2; writer streams in Week 6)
import logging

from langgraph.config import get_stream_writer

from researchops.graph.deps import Deps, node
from researchops.graph.sources import SourceRegistry
from researchops.graph.state import ResearchState

log = logging.getLogger(__name__)

# D4: last sentence not in S2.5b. In Pass A the analyst stopped at max_tokens=1500 in 5 of 5
# runs, so the writer always got a cut-off analysis. Prompt and limit now agree.
ANALYST_SYSTEM = """Merge the research findings into key points. Flag every place where
sources disagree. Refer to sources by their number [n] from the numbered source list.
Be concise: at most 12 key points, one or two sentences each, then list where sources disagree."""
ANALYST_MAX_TOKENS = 2500         # S2.5b: 1500

# Last sentence not in S2.5b (D3): code appends the numbered source list to the report.
WRITER_SYSTEM = """Write a clear research report in Markdown with headings.
Every factual sentence must end with citations like [2] or [1][3] using ONLY the numbered
sources given. Do not add facts that are not in the sources. If sources disagree, say so.
Do not write a list of sources at the end; it is added for you."""


@node
async def analyst(state: ResearchState, deps: Deps) -> dict:
    reg = SourceRegistry.from_findings(state["findings"])
    ok = [f for f in state["findings"] if not f.error]
    gaps = [f.subtask_id for f in state["findings"] if f.error]
    log.info("analyst: %d findings ok, failed %s; %d sources (from %d before URL dedupe)",
             len(ok), gaps or "none", len(reg.sources), sum(len(f.sources) for f in state["findings"]))
    r = await deps.gw.complete(
        task="analyse", agent="analyst", system=ANALYST_SYSTEM,
        max_tokens=ANALYST_MAX_TOKENS,
        user=(f"Question: {state['question']}\n\nFindings:\n"
              + "\n\n".join(f"## {f.subtask_id}\n{f.summary}" for f in ok)
              + (f"\n\nMissing subtasks (failed): {gaps}" if gaps else "")
              + f"\n\nNumbered sources:\n{reg.format()}"))
    return {"sources": reg.as_list(), "analysis": r.text}


@node
async def writer(state: ResearchState, deps: Deps) -> dict:
    emit = get_stream_writer()
    emit({"type": "progress", "stage": "writing"})
    reg = SourceRegistry(state["sources"])
    # Week 6: switch to deps.gw.stream(..., on_text=lambda text: emit({"type": "token", "text": text}))
    r = await deps.gw.complete(
        task="write", agent="writer", system=WRITER_SYSTEM, max_tokens=3000,
        user=(f"Question: {state['question']}\n\nAnalysis:\n{state['analysis']}"
              f"\n\nNumbered sources:\n{reg.format()}"))
    return {"draft": r.text}
