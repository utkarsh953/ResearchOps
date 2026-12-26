"""T3.2 claim extraction, T3.4 verification and T3.5 revise/finalize with FakeGateway (no API calls). The @node
wrapper reads the graph config, so each test runs its node in a one-node graph: START -> node -> END."""
import re
from functools import partial

import pytest
from langgraph.graph import END, START, StateGraph

from fakes import FakeGateway, fake_embed
from researchops.agents.verifier import (
    EXTRACT_MAX_TOKENS,
    VERIFY_MAX_TOKENS,
    after_verify,
    extract_claims,
    finalize,
    quote_is_real,
    verification_table,
    verify,
)
from researchops.graph.deps import MAX_CLAIMS, Deps
from researchops.graph.state import Claim, ResearchState, Verdict
from researchops.tools.chunks import Chunk
from researchops.tools.search import Source

DRAFT = "# Report\n\nHaiku 5.5 costs $0.10 per 1M input tokens [3]. It is fast [1][2]."


def claims_of(n):
    return {"claims": [{"id": f"c{i}", "text": f"fact {i}", "cited_sources": [i % 3 + 1]}
                       for i in range(1, n + 1)]}


def one_node_graph(gw, fn=extract_claims):
    g = StateGraph(ResearchState)
    g.add_node(fn.__name__, partial(fn, deps=Deps(gw=gw, embed=fake_embed)))
    g.add_edge(START, fn.__name__)
    g.add_edge(fn.__name__, END)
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


async def test_claims_are_capped_at_max_claims(caplog):
    gw = FakeGateway(structured={"Claims": claims_of(55)})
    with caplog.at_level("WARNING"):
        out = await one_node_graph(gw).ainvoke({"draft": DRAFT})

    assert MAX_CLAIMS == 40
    assert [c.id for c in out["claims"]] == [f"c{i}" for i in range(1, 41)]   # the first 40, in order
    # T3.6 (D10): the 15 cut claims are counted and a WARNING says they stay unchecked.
    assert out["claims_unchecked"] == 15
    assert "15 claims stay in the report unchecked" in caplog.text


async def test_exactly_max_claims_is_unchanged(caplog):
    gw = FakeGateway(structured={"Claims": claims_of(MAX_CLAIMS)})
    with caplog.at_level("WARNING"):
        out = await one_node_graph(gw).ainvoke({"draft": DRAFT})
    assert len(out["claims"]) == MAX_CLAIMS
    assert out["claims_unchecked"] == 0 and "unchecked" not in caplog.text


async def test_code_numbers_claims_c1_to_cn_whatever_ids_the_model_returns(caplog):
    # T4.1 audit: ids come back as "1", "2", "2" (format changed, one repeated). Code renumbers
    # them in order, so each claim keeps its own verdict and table row.
    gw = FakeGateway(structured={"Claims": {"claims": [
        {"id": "1", "text": "A."}, {"id": "2", "text": "B."}, {"id": "2", "text": "C."}]}})
    with caplog.at_level("INFO"):
        out = await one_node_graph(gw).ainvoke({"draft": DRAFT})
    assert [(c.id, c.text) for c in out["claims"]] == [("c1", "A."), ("c2", "B."), ("c3", "C.")]
    assert "renumbered the model's claim ids 1, 2, 2 to c1..c3" in caplog.text


async def test_ids_already_c1_to_cn_are_kept_without_a_log_line(caplog):
    gw = FakeGateway(structured={"Claims": claims_of(3)})
    with caplog.at_level("INFO"):
        out = await one_node_graph(gw).ainvoke({"draft": DRAFT})
    assert [c.id for c in out["claims"]] == ["c1", "c2", "c3"] and "renumbered" not in caplog.text


# --- T3.4: quote_is_real ----------------------------------------------------------------

CHUNKS = {"S1#1": Chunk(chunk_id="S1#1", source_id=1, url="https://a.org",
                        text="Claude Haiku 5.5 costs $0.10 per million input tokens."),
          "S2#1": Chunk(chunk_id="S2#1", source_id=2, url="https://b.org",
                        text="The weather in Paris was sunny.")}


def verdict(label, chunk_id=None, quote=None):
    return Verdict(claim_id="c1", label=label, evidence_chunk_id=chunk_id, quote=quote)


@pytest.mark.parametrize("v, ok", [
    (verdict("supported", "S1#1", "costs $0.10 per million"), True),          # exact words
    (verdict("supported", "S1#1", "COSTS   $0.10\nper million"), True),       # case/spaces ignored
    (verdict("contradicted", "S1#1", "costs $0.10 per million"), True),
    (verdict("supported", "S1#1", "costs $0.05 per million"), False),         # made-up quote
    (verdict("supported", "S2#1", "costs $0.10 per million"), False),         # real, wrong chunk
    (verdict("supported", "S9#9", "costs $0.10 per million"), False),         # chunk doesn't exist
    (verdict("supported", None, "costs $0.10 per million"), False),           # no chunk id
    (verdict("supported", "S1#1", ""), False),                                # empty quote
    (verdict("not_found"), True),                                             # needs no quote
])
def test_quote_is_real(v, ok):
    assert quote_is_real(v, CHUNKS) is ok


# --- T3.4: the verify node --------------------------------------------------------------

SOURCES = [Source(url="https://a.org", title="A", content=CHUNKS["S1#1"].text),
           Source(url="https://b.org", title="B", content=CHUNKS["S2#1"].text)]


def claims(n):
    return [Claim(id=f"c{i}", text=f"Haiku 5.5 costs $0.10 fact {i}") for i in range(1, n + 1)]


def verifier_says(**by_claim):
    """Fake verifier: claim id -> verdict dict, read from the 'Claim cN:' line of the prompt."""
    def answer(user):
        cid = re.search(r"Claim (c\d+):", user).group(1)
        return {"claim_id": "model-wrote-this", **by_claim[cid]}
    return answer


async def run_verify(gw, n):
    return await one_node_graph(gw, verify).ainvoke({"sources": SOURCES, "claims": claims(n)})


async def test_real_quote_stays_supported_and_code_sets_claim_id():
    gw = FakeGateway(structured={"Verdict": verifier_says(
        c1={"label": "supported", "evidence_chunk_id": "S1#1", "quote": "costs $0.10 per million"})})
    [v] = (await run_verify(gw, 1))["verdicts"]
    assert (v.claim_id, v.label, v.evidence_chunk_id) == ("c1", "supported", "S1#1")

    [(task, agent, user)] = gw.calls
    assert (task, agent) == ("verify", "verifier")
    assert "[S1#1] (https://a.org)" in user and "[S2#1] (https://b.org)" in user   # the whole pack
    assert "Most similar chunks: S1#1, S2#1" in user                               # top_k hints
    assert gw.max_tokens == [("verifier", VERIFY_MAX_TOKENS)]


async def test_made_up_quote_is_downgraded_to_not_found(caplog):
    gw = FakeGateway(structured={"Verdict": verifier_says(
        c1={"label": "supported", "evidence_chunk_id": "S1#1", "quote": "costs $0.01 per million"})})
    with caplog.at_level("INFO"):
        [v] = (await run_verify(gw, 1))["verdicts"]
    assert (v.claim_id, v.label, v.quote, v.evidence_chunk_id) == ("c1", "not_found", None, None)
    # The log keeps the rejected quote and the chunk it named, to tell a fake from a near-miss.
    assert "rejected quote: 'costs $0.01 per million'" in caplog.text
    assert "chunk S1#1 text: '" in caplog.text


async def test_missing_chunk_id_is_handled(caplog):
    gw = FakeGateway(structured={"Verdict": verifier_says(
        c1={"label": "contradicted", "evidence_chunk_id": "S9#9", "quote": "costs $0.10"},
        c2={"label": "supported", "quote": "costs $0.10"})})                  # no chunk id at all
    with caplog.at_level("INFO"):
        verdicts = (await run_verify(gw, 2))["verdicts"]
    assert [(v.claim_id, v.label) for v in verdicts] == [("c1", "not_found"), ("c2", "not_found")]
    assert "chunk S9#9 text: '(no such chunk)'" in caplog.text and "chunk None text:" in caplog.text


async def test_a_failed_call_marks_only_that_claim_not_found():      # D8
    good = {"label": "supported", "evidence_chunk_id": "S1#1", "quote": "costs $0.10"}
    gw = FakeGateway(structured={"Verdict": verifier_says(c1=good, c3=good)},
                     fail_on=["Claim c2:"])
    verdicts = (await run_verify(gw, 3))["verdicts"]
    assert [(v.claim_id, v.label) for v in verdicts] == [
        ("c1", "supported"), ("c2", "not_found"), ("c3", "supported")]   # order = claim order


async def test_verdicts_run_in_parallel():
    good = {"label": "supported", "evidence_chunk_id": "S1#1", "quote": "costs $0.10"}
    gw = FakeGateway(structured={"Verdict": verifier_says(**{f"c{i}": good for i in range(1, 6)})},
                     delay=0.05)
    verdicts = (await run_verify(gw, 5))["verdicts"]
    assert len(verdicts) == 5
    assert gw.peak_in_flight == 5      # all 5 calls were waiting at the same time, not one by one


# --- T3.5: after_verify, the Verification table, finalize --------------------------------

def verdicts(*labels):
    return [Verdict(claim_id=f"c{i}", label=lab) for i, lab in enumerate(labels, 1)]


@pytest.mark.parametrize("labels, revisions, nxt", [
    (("supported", "not_found"), 0, "revise"),          # a problem, not revised yet
    (("supported", "contradicted"), 0, "revise"),
    (("supported", "not_found"), 1, "finalize"),        # a problem, but the 1 revision is used
    (("supported", "supported"), 0, "finalize"),        # nothing to fix
    ((), 0, "finalize"),                                # no claims at all
])
def test_after_verify(labels, revisions, nxt):
    assert after_verify({"verdicts": verdicts(*labels), "revisions": revisions}) == nxt


def test_verification_table_rows_and_escaping():
    cs = [Claim(id="c1", text="Haiku costs $0.10 | per 1M\ntokens.", cited_sources=[1, 3]),
          Claim(id="c2", text="Paris is sunny.")]
    vs = [Verdict(claim_id="c1", label="supported", evidence_chunk_id="S1#1", quote="costs $0.10")]
    table = verification_table(cs, vs)
    assert "2 claims checked against the sources: 1 not_found, 1 supported." in table
    assert "| c1 | Haiku costs $0.10 \\| per 1M tokens. | supported (S1#1) | [1][3] |" in table
    assert table.endswith("| c2 | Paris is sunny. | not_found | - |")    # no verdict -> not_found
    assert "not checked" not in table                                     # nothing was cut


def test_verification_table_says_how_many_claims_were_not_checked():
    # T3.6 (D10): the note sits in the summary line ABOVE the table, so the report still ends
    # with the table's last row (T3.5).
    table = verification_table([Claim(id="c1", text="Paris is sunny.")], [], unchecked=3)
    assert ("1 claims checked against the sources: 1 not_found. "
            "3 more claims in the report were not checked (limit 40).") in table
    assert table.endswith("| c1 | Paris is sunny. | not_found | - |")


async def test_finalize_report_order_ends_with_table_and_emits_done():
    state = {"draft": "# Report\nHaiku is cheap [1].", "sources": SOURCES, "notes": ["t2 failed"],
             "claims": [Claim(id="c1", text="Haiku is cheap.", cited_sources=[1])],
             "verdicts": [Verdict(claim_id="c1", label="supported", evidence_chunk_id="S1#1",
                                  quote="costs $0.10")]}
    graph = one_node_graph(FakeGateway(), finalize)
    events = [e async for e in graph.astream(state, stream_mode="custom")]
    report = (await graph.ainvoke(state))["report"]

    parts = ["# Report\nHaiku is cheap [1].", "## Notes\n\n- t2 failed", "## Sources\n\n[1] A",
             "## Verification"]
    assert [report.index(p) for p in parts] == sorted(report.index(p) for p in parts)   # in order
    assert report.endswith("| c1 | Haiku is cheap. | supported (S1#1) | [1] |")
    assert events == [{"type": "done"}]
