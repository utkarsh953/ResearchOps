"""T2.1: the reducers in ResearchState. Only a real LangGraph run applies them, so we build a
tiny graph where two nodes run in parallel and both write `findings` (and `notes`)."""
from langgraph.graph import END, START, StateGraph

from researchops.graph.state import Finding, ResearchState


def finding(sid):
    return Finding(subtask_id=sid, summary=f"summary {sid}", sources=[])


async def node_a(state):
    return {"findings": [finding("t1")], "notes": ["note from a"]}


async def node_b(state):
    return {"findings": [finding("t2")], "notes": ["note from b"]}


def parallel_graph():
    g = StateGraph(ResearchState)
    g.add_node("a", node_a)
    g.add_node("b", node_b)
    g.add_edge(START, "a")            # two edges out of START: a and b run in the same step
    g.add_edge(START, "b")
    g.add_edge("a", END)
    g.add_edge("b", END)
    return g.compile()


async def test_findings_from_parallel_nodes_are_merged_not_overwritten():
    out = await parallel_graph().ainvoke({"question": "q", "findings": [], "notes": []})
    assert sorted(f.subtask_id for f in out["findings"]) == ["t1", "t2"]   # both kept


async def test_notes_are_merged_too():
    out = await parallel_graph().ainvoke({"question": "q", "findings": [], "notes": []})
    assert sorted(out["notes"]) == ["note from a", "note from b"]


async def test_reducer_adds_to_existing_findings():
    # operator.add appends to what is already in state, it doesn't replace it.
    out = await parallel_graph().ainvoke({"question": "q", "findings": [finding("t0")], "notes": []})
    assert sorted(f.subtask_id for f in out["findings"]) == ["t0", "t1", "t2"]
