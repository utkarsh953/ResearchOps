# src/researchops/graph/build.py  (Week 2 shape: ends at the writer)
from functools import partial

from langgraph.graph import END, START, StateGraph

from researchops.agents.analyst_writer import analyst, writer
from researchops.agents.planner import planner
from researchops.agents.researcher import fan_out, researcher
from researchops.graph.deps import Deps
from researchops.graph.state import ResearchState

# Week 3 adds: extract_claims -> verify -> (revise -> extract_claims) -> finalize, from
# researchops.agents.verifier. Week 7 adds CHECKPOINT_TYPES for the Postgres checkpointer.

RECURSION_LIMIT = 30   # hard stop on runaway loops (max graph steps per run)


def build_graph(deps: Deps, checkpointer=None):
    g = StateGraph(ResearchState)
    for name, fn in [("planner", planner), ("researcher", researcher), ("analyst", analyst),
                     ("writer", writer)]:
        g.add_node(name, partial(fn, deps=deps))   # deps are bound, not stored in state

    g.add_edge(START, "planner")
    g.add_conditional_edges("planner", fan_out, ["researcher"])   # map: N researchers
    g.add_edge("researcher", "analyst")                           # reduce: waits for ALL
    g.add_edge("analyst", "writer")
    g.add_edge("writer", END)                                # Week 3: -> extract_claims
    return g.compile(checkpointer=checkpointer)  # Week 7 passes a Postgres checkpointer
