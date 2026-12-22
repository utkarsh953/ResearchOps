# src/researchops/agents/verifier.py  (Week 3: T3.2 extract claims; T3.4 verify; T3.5 revise, finalize)
import logging

from pydantic import BaseModel

from researchops.graph.deps import MAX_CLAIMS, Deps, node
from researchops.graph.state import Claim, ResearchState

log = logging.getLogger(__name__)


class Claims(BaseModel):
    claims: list[Claim]


EXTRACT_SYSTEM = """Split the report into atomic factual claims.
Rules: one fact per claim; replace pronouns with names so each claim stands alone;
keep numbers, dates and units exactly; skip opinions and transitions;
keep the [n] citation numbers the sentence had in cited_sources."""
EXTRACT_MAX_TOKENS = 4000


@node
async def extract_claims(state: ResearchState, deps: Deps) -> dict:
    out = await deps.gw.complete_structured(
        task="extract", agent="verifier", system=EXTRACT_SYSTEM, user=state["draft"],
        schema=Claims, max_tokens=EXTRACT_MAX_TOKENS)
    # Not in S3.2: log the count, and say so when code cut the list.
    if len(out.claims) > MAX_CLAIMS:
        log.info("extract_claims: model returned %d claims, cut to %d", len(out.claims), MAX_CLAIMS)
    else:
        log.info("extract_claims: %d claims", len(out.claims))
    return {"claims": out.claims[:MAX_CLAIMS]}   # code enforces the limit, not the prompt
