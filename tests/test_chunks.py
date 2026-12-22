"""T3.3: chunking, top-k retrieval with fake_embed (no model download), registry chunks."""
from fakes import fake_embed
from researchops.graph.sources import SourceRegistry
from researchops.tools.chunks import Chunk, chunk_text, top_k
from researchops.tools.search import Source

# --- chunk_text -------------------------------------------------------------------------

def test_short_text_is_one_chunk():
    assert chunk_text("A short page.") == ["A short page."]
    assert chunk_text("x" * 800) == ["x" * 800]          # exactly `size` still fits in one


def test_empty_or_blank_text_has_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("   \n\t ") == []


def test_long_text_chunks_overlap_and_cover_everything():
    text = "".join(f"{i:04d} " for i in range(500))      # 2,500 chars, every position unique
    chunks = chunk_text(text, size=800, overlap=150)

    assert len(chunks) == 4                               # starts at 0, 650, 1300, 1950
    assert all(len(c) <= 800 for c in chunks)
    for a, b in zip(chunks, chunks[1:], strict=False):
        assert a[-150:] == b[:150]                        # the boundary text is in both
    # Glue the chunks back together without the overlaps: we get the original text.
    assert chunks[0] + "".join(c[150:] for c in chunks[1:]) == text


def test_fact_on_a_boundary_is_whole_in_one_chunk():
    fact = "Moderna's vaccine was 94.1% effective"            # 37 chars
    text = "a" * 780 + fact + "b" * 1000                       # the fact crosses position 800
    chunks = chunk_text(text)
    assert fact not in chunks[0]                               # cut in the first chunk...
    assert fact in chunks[1]                                   # ...but whole in the next


# --- top_k ------------------------------------------------------------------------------

def chunk(cid, text):
    return Chunk(chunk_id=cid, source_id=int(cid[1]), url=f"https://example.org/{cid}", text=text)


HAND_MADE = [
    chunk("S1#1", "The weather in Paris was sunny and warm all week."),
    chunk("S2#1", "mRNA vaccines teach cells to make a spike protein that trains the immune system."),
    chunk("S3#1", "Claude Haiku 5.5 costs 0.10 dollars per million input tokens."),
    chunk("S4#1", "The football match ended in a draw after extra time."),
]


def test_the_right_chunk_ranks_first():
    best = top_k("mRNA vaccines make cells produce a spike protein", HAND_MADE, fake_embed, k=3)
    assert best[0].chunk_id == "S2#1"

    best = top_k("How much does Haiku 5.5 cost per million tokens?", HAND_MADE, fake_embed, k=3)
    assert best[0].chunk_id == "S3#1"


def test_top_k_returns_at_most_k():
    assert len(top_k("vaccines", HAND_MADE, fake_embed, k=2)) == 2
    assert len(top_k("vaccines", HAND_MADE, fake_embed, k=10)) == 4    # fewer chunks than k


def test_no_chunks_returns_empty():
    assert top_k("anything", [], fake_embed) == []


# --- SourceRegistry.chunks --------------------------------------------------------------

def test_registry_chunks_get_source_and_chunk_ids():
    reg = SourceRegistry([
        Source(url="https://a.org", title="A", content="x" * 1000),    # 2 chunks
        Source(url="https://b.org", title="B", content="short page"),  # 1 chunk
        Source(url="https://c.org", title="C", content=""),            # none
    ])
    chunks = reg.chunks()
    assert [(c.chunk_id, c.source_id, c.url) for c in chunks] == [
        ("S1#1", 1, "https://a.org"), ("S1#2", 1, "https://a.org"), ("S2#1", 2, "https://b.org")]
