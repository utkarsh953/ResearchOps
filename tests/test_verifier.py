"""T3.2: claim extraction with FakeGateway (no API calls). The @node wrapper reads the graph
config, so each test runs extract_claims in a one-node graph: START -> extract_claims -> END."""
from functools import partial

from langgraph.graph import END, START, StateGraph

from fakes import FakeGateway
from researchops.agents.verifier import EXTRACT_MAX_TOKENS, extract_claims
from researchops.graph.deps import MAX_CLAIMS, Deps
from researchops.graph.state import ResearchState

DRAFT = "# Report\n\nHaiku 5.5 costs $0.10 per 1M input tokens [3]. It is fast [1][2]."


def claims_of(n):
    return {"claims": [{"id": f"c{i}", "text": f"fact {i}", "cited_sources": [i % 3 + 1]}
                       for i in range(1, n + 1)]}


def one_node_graph(gw):
    g = StateGraph(ResearchState)
    g.add_node("extract_claims", partial(extract_claims, deps=Deps(gw=gw)))
    g.add_edge(START, "extract_claims")
    g.add_edge("extract_claims", END)
    return g.compile()


async def test_claims_come_back_with_their_citations():
    gw = FakeGateway(structured={"Claims": {"claims": [
        {"id": "c1", "text": "Haiku 5.5 costs $0.10 per 1M input tokens.", "cited_sources": [3]},
        {"id": "c2", "text": "Haiku 5.5 is fast.", "cited_sources": [1, 2]},
        {"id": "c3", "text": "Haiku 5.5 is a Claude model."},       # no citation -> []
    ]}})
    out = await one_node_graph(gw).ainvoke({"draft": DRAFT})

    assert [(c.id, c.cited_sources) for c in out["claims"]] == [("c1", [3]), ("c2", [1, 2]), ("c3", [])]
    assert gw.calls == [("extract", "verifier", DRAFT)]     # one call, the draft is the input
    assert gw.max_tokens == [("verifier", EXTRACT_MAX_TOKENS)]


async def test_claims_are_capped_at_max_claims():
    gw = FakeGateway(structured={"Claims": claims_of(55)})
    out = await one_node_graph(gw).ainvoke({"draft": DRAFT})

    assert MAX_CLAIMS == 40
    assert [c.id for c in out["claims"]] == [f"c{i}" for i in range(1, 41)]   # the first 40, in order


async def test_exactly_max_claims_is_unchanged():
    gw = FakeGateway(structured={"Claims": claims_of(MAX_CLAIMS)})
    out = await one_node_graph(gw).ainvoke({"draft": DRAFT})
    assert len(out["claims"]) == MAX_CLAIMS
