# src/researchops/agents/planner.py  (Week 2)
import logging

from langgraph.config import get_stream_writer

from researchops.graph.deps import MAX_SUBTASKS, Deps, node
from researchops.graph.state import Plan, ResearchState

log = logging.getLogger(__name__)

PLANNER_SYSTEM = """You plan web research. Split the user's question into 3-5 subtasks that
do not overlap and together answer it fully. Each subtask must be answerable by web search.
If the question rests on a false premise, include a subtask that checks the premise."""


@node
async def planner(state: ResearchState, deps: Deps) -> dict:
    get_stream_writer()({"type": "progress", "stage": "planning"})
    plan = await deps.gw.complete_structured(
        task="plan", agent="planner", system=PLANNER_SYSTEM, user=state["question"],
        schema=Plan, max_tokens=1200)
    if len(plan.subtasks) > MAX_SUBTASKS:
        log.info("planner: model gave %d subtasks, cut to %d", len(plan.subtasks), MAX_SUBTASKS)
    plan.subtasks = plan.subtasks[:MAX_SUBTASKS]     # the prompt asks; the code enforces
    for t in plan.subtasks:
        log.info("planner:   %s  %s", t.id, t.question)
    return {"plan": plan}
