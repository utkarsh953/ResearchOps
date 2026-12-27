# src/researchops/prompts/loader.py  (Week 4: prompt versioning)
# Prompts live in files named <name>.v<N>.md, e.g. prompts/planner.v2.md.
# ACTIVE pins which version runs. Changing a prompt = new file + bump ACTIVE + run evals.
import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROMPT_DIR = Path(__file__).parent
ACTIVE = {"planner": 1, "researcher": 1, "analyst": 1, "writer": 1,
          "extract": 1, "verify": 1, "revise": 1}


@dataclass(frozen=True)
class Prompt:
    name: str
    version: int
    text: str

    @property
    def tag(self) -> str:      # e.g. "planner@v2#3fa1c0" -> goes into traces and eval reports
        return f"{self.name}@v{self.version}#{hashlib.sha256(self.text.encode()).hexdigest()[:6]}"


@lru_cache
def load_prompt(name: str) -> Prompt:
    v = ACTIVE[name]
    return Prompt(name, v, (PROMPT_DIR / f"{name}.v{v}.md").read_text(encoding="utf-8").strip())


def active_tags() -> list[str]:
    return [load_prompt(n).tag for n in ACTIVE]
