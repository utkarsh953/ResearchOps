# src/researchops/agents/planner.py  (Week 2)
import logging

from langgraph.config import get_stream_writer

from researchops.graph.deps import MAX_SUBTASKS, Deps, node
from researchops.graph.state import Plan, ResearchState
from researchops.prompts.loader import load_prompt

log = logging.getLogger(__name__)

# Prompt text: prompts/planner.v1.md (T4.5).


@node
async def planner(state: ResearchState, deps: Deps) -> dict:
    get_stream_writer()({"type": "progress", "stage": "planning"})
    plan = await deps.gw.complete_structured(
        task="plan", agent="planner", system=load_prompt("planner").text, user=state["question"],
        schema=Plan, max_tokens=1200)
    if len(plan.subtasks) > MAX_SUBTASKS:
        log.info("planner: model gave %d subtasks, cut to %d", len(plan.subtasks), MAX_SUBTASKS)
    plan.subtasks = plan.subtasks[:MAX_SUBTASKS]     # the prompt asks; the code enforces
    for t in plan.subtasks:
        log.info("planner:   %s  %s", t.id, t.question)
    return {"plan": plan}
