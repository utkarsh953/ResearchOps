# src/researchops/graph/state.py
import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field

from researchops.tools.search import Source


class Subtask(BaseModel):
    id: str = Field(description="Short id like 't1'")
    question: str = Field(description="A focused question answerable by web search")
    why: str = Field(description="Why this subtask is needed for the main question")


class Plan(BaseModel):
    subtasks: list[Subtask] = Field(description="3 to 5 non-overlapping subtasks")


class Finding(BaseModel):
    subtask_id: str
    summary: str
    sources: list[Source]          # what this researcher read
    error: str | None = None       # set when this subtask failed (graceful degradation)


class Claim(BaseModel):
    id: str
    text: str = Field(description="One self-contained factual statement")
    cited_sources: list[int] = Field(default_factory=list)


class Verdict(BaseModel):
    claim_id: str
    label: Literal["supported", "contradicted", "not_found"]
    evidence_chunk_id: str | None = None
    quote: str | None = Field(default=None, description="Exact words copied from the evidence")


class ResearchState(TypedDict, total=False):
    run_id: str
    question: str
    plan: Plan
    # Reducer: parallel researchers each return [Finding]; LangGraph ADDS the lists
    # instead of letting the last writer overwrite the others.
    findings: Annotated[list[Finding], operator.add]
    sources: list[Source]          # numbered list for the whole run: id = position + 1
    analysis: str
    draft: str
    claims: list[Claim]
    claims_unchecked: int          # T3.6 (D10): claims the extractor found beyond MAX_CLAIMS
    verdicts: list[Verdict]
    revisions: int                 # Week 3: how many revise passes so far (max 1)
    report: str
    notes: Annotated[list[str], operator.add]   # e.g. "limited by budget"
