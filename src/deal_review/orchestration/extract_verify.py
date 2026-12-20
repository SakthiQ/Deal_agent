"""The first bounded loop (architecture 5.8): A2 extracts, A3 verifies, A3 sends bad terms back.

At most MAX_EXTRACTION_RETRIES retries, each for only the terms that failed. What still fails after
that is kept, flagged unverified, and left for A4 and A6 to escalate. Day 3 puts the same steps
into LangGraph nodes; the logic here is the logic they call.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from deal_review.agents.extraction import ExtractionAgent, derive_tenor
from deal_review.agents.verification import term_is_verified, verify_terms
from deal_review.domain.models import AgentMessage, Chunk, ExtractedTerm
from deal_review.domain.state import MAX_EXTRACTION_RETRIES
from deal_review.infrastructure.llm import StructuredLLM


@dataclass
class ExtractVerifyResult:
    terms: list[ExtractedTerm]
    messages: list[AgentMessage] = field(default_factory=list)
    retries_used: int = 0
    unverified: list[str] = field(default_factory=list)  # term IDs still failing after the last pass


def extract_and_verify(llm: StructuredLLM, chunks: list[Chunk]) -> ExtractVerifyResult:
    agent = ExtractionAgent(llm, chunks)
    terms = agent.extract_all()
    messages: list[AgentMessage] = []
    check_pass = 1
    terms, new = verify_terms(terms, chunks, check_pass, len(messages) + 1)
    messages += new
    retries = 0
    while new and retries < MAX_EXTRACTION_RETRIES:
        retries += 1
        redone = {t.term_id: t for t in agent.retry(new)}
        terms = derive_tenor([redone.get(t.term_id, t) for t in terms])
        check_pass += 1
        terms, new = verify_terms(terms, chunks, check_pass, len(messages) + 1)
        messages += new
    failing = {m.subject_ref for m in new}
    unverified = [
        t.term_id
        for t in terms
        if t.term_id in failing or (t.status != "missing" and not term_is_verified(t))
    ]
    return ExtractVerifyResult(terms, messages, retries, sorted(set(unverified)))
