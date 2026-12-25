# src/researchops/graph/build.py  (Week 3 shape: writer -> fact-check -> revise once -> finalize)
from functools import partial

from langgraph.graph import END, START, StateGraph

from researchops.agents.analyst_writer import analyst, writer
from researchops.agents.planner import planner
from researchops.agents.researcher import fan_out, researcher
from researchops.agents.verifier import after_verify, extract_claims, finalize, revise, verify
from researchops.graph.deps import Deps
from researchops.graph.state import ResearchState

# Week 7 adds CHECKPOINT_TYPES for the Postgres checkpointer.

RECURSION_LIMIT = 30   # hard stop on runaway loops (max graph steps per run)


def build_graph(deps: Deps, checkpointer=None):
    g = StateGraph(ResearchState)
    for name, fn in [("planner", planner), ("researcher", researcher), ("analyst", analyst),
                     ("writer", writer), ("extract_claims", extract_claims),
                     ("verify", verify), ("revise", revise), ("finalize", finalize)]:
        g.add_node(name, partial(fn, deps=deps))   # deps are bound, not stored in state

    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", fan_out, ["researcher"])   # map: N researchers
    g.add_edge("researcher", "analyst")                           # reduce: waits for ALL
    g.add_edge("analyst", "writer")
    g.add_edge("writer", "extract_claims")
    g.add_edge("extract_claims", "verify")
    g.add_conditional_edges("verify", after_verify, {"revise": "revise", "finalize": "finalize"})
    g.add_edge("revise", "extract_claims")      # re-check the revised draft (max 1 loop)
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)  # Week 7 passes a Postgres checkpointer
