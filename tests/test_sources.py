"""T2.3: SourceRegistry (Week 2 part of S3.1): one stable numbering for the whole run."""
from researchops.graph.sources import SourceRegistry
from researchops.graph.state import Finding
from researchops.tools.search import Source


def src(name):
    return Source(url=f"https://{name}.org", title=name.upper(), content=f"{name} text")


def finding(sid, *names, error=None):
    return Finding(subtask_id=sid, summary="s", sources=[src(n) for n in names], error=error)


def test_numbering_starts_at_1_and_follows_subtask_order():
    # Findings arrive in any order; numbering is by subtask id, so it's repeatable.
    reg = SourceRegistry.from_findings([finding("t2", "c"), finding("t1", "a", "b")])
    assert [(i, s.url) for i, s in reg.sources.items()] == \
        [(1, "https://a.org"), (2, "https://b.org"), (3, "https://c.org")]


def test_same_url_in_two_findings_gets_one_number():
    reg = SourceRegistry.from_findings([finding("t1", "a", "b"), finding("t2", "b", "c")])
    assert len(reg.sources) == 3
    assert reg.add(src("b")) == 2                # adding again returns the existing number


def test_as_list_and_format_use_the_same_numbers():
    reg = SourceRegistry.from_findings([finding("t1", "a", "b")])
    assert [s.url for s in reg.as_list()] == ["https://a.org", "https://b.org"]
    assert reg.format() == "[1] A (https://a.org)\na text\n\n[2] B (https://b.org)\nb text"
    assert reg.format([2]) == "[2] B (https://b.org)\nb text"


def test_rebuilt_from_state_list_keeps_numbering():
    # The analyst stores reg.as_list() in state; the writer rebuilds the registry from it.
    reg = SourceRegistry.from_findings([finding("t2", "c"), finding("t1", "a", "b")])
    assert SourceRegistry(reg.as_list()).format() == reg.format()


def test_failed_findings_add_no_sources():
    reg = SourceRegistry.from_findings([finding("t1", "a"), finding("t2", error="no sources found")])
    assert len(reg.sources) == 1
