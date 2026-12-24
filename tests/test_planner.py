"""T2.1: the planner node with FakeGateway. get_stream_writer() only works inside a running
graph, so each test runs the planner in a one-node graph: START -> planner -> END."""
from functools import partial

from langgraph.graph import END, START, StateGraph

from fakes import FakeGateway, fake_embed
from researchops.agents.planner import planner
from researchops.graph.deps import MAX_SUBTASKS, Deps
from researchops.graph.state import ResearchState

QUESTION = "How do mRNA vaccines work?"


def plan_of(n):
    return {"subtasks": [{"id": f"t{i}", "question": f"sub-question {i}", "why": "needed"}
                         for i in range(1, n + 1)]}


def one_node_graph(gw):
    g = StateGraph(ResearchState)
    g.add_node("planner", partial(planner, deps=Deps(gw=gw, embed=fake_embed)))   # deps bound, as in S2.5
    g.add_edge(START, "planner")
    g.add_edge("planner", END)
    return g.compile()


async def test_plan_of_six_is_cut_to_five():
    gw = FakeGateway(structured={"Plan": plan_of(6)})
    out = await one_node_graph(gw).ainvoke({"question": QUESTION})
    assert MAX_SUBTASKS == 5
    assert [t.id for t in out["plan"].subtasks] == ["t1", "t2", "t3", "t4", "t5"]


async def test_small_plan_is_unchanged():
    gw = FakeGateway(structured={"Plan": plan_of(3)})
    out = await one_node_graph(gw).ainvoke({"question": QUESTION})
    assert [t.id for t in out["plan"].subtasks] == ["t1", "t2", "t3"]


async def test_planner_makes_one_plan_call_with_the_question():
    gw = FakeGateway(structured={"Plan": plan_of(4)})
    await one_node_graph(gw).ainvoke({"question": QUESTION})
    assert gw.calls == [("plan", "planner", QUESTION)]


async def test_planner_emits_a_progress_event():
    gw = FakeGateway(structured={"Plan": plan_of(3)})
    events = [chunk async for chunk in
              one_node_graph(gw).astream({"question": QUESTION}, stream_mode="custom")]
    assert events == [{"type": "progress", "stage": "planning"}]
