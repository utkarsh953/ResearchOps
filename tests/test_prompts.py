"""T4.5 (S4.6): prompts load from versioned files; each has a tag name@vN#hash."""
import re

import pytest

from researchops.prompts import loader
from researchops.prompts.loader import ACTIVE, Prompt, active_tags, load_prompt


@pytest.fixture
def fresh_cache():
    # load_prompt is lru_cached: clear before and after a test that changes ACTIVE.
    load_prompt.cache_clear()
    yield
    load_prompt.cache_clear()


def test_every_active_prompt_loads_from_its_file():
    assert set(ACTIVE) == {"planner", "researcher", "analyst", "writer", "extract", "verify", "revise"}
    for name, version in ACTIVE.items():
        p = load_prompt(name)
        assert (p.name, p.version) == (name, version)
        assert p.text and p.text == p.text.strip()          # no stray blank lines from the file
        assert p.text == (loader.PROMPT_DIR / f"{name}.v{version}.md").read_text(encoding="utf-8").strip()


def test_active_tags_name_the_version_and_a_6_char_hash():
    tags = active_tags()
    assert len(tags) == len(ACTIVE)
    assert all(re.fullmatch(r"[a-z]+@v\d+#[0-9a-f]{6}", t) for t in tags), tags
    assert [t.split("@")[0] for t in tags] == list(ACTIVE)   # same order as ACTIVE


def test_the_hash_catches_an_edit_without_a_version_bump():
    a = Prompt("planner", 1, "Plan the research.")
    assert a.tag == Prompt("planner", 1, "Plan the research.").tag       # same text, same tag
    edited = Prompt("planner", 1, "Plan the research!")
    assert edited.tag.split("#")[0] == a.tag.split("#")[0] == "planner@v1"
    assert edited.tag != a.tag                                        # one character -> new hash


def test_a_missing_version_file_fails_loudly(monkeypatch, fresh_cache):
    monkeypatch.setitem(ACTIVE, "planner", 99)
    with pytest.raises(FileNotFoundError, match=r"planner\.v99\.md"):
        load_prompt("planner")
    with pytest.raises(KeyError):
        load_prompt("no_such_prompt")
