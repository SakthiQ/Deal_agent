"""A second look at terms the first extraction pass called missing but a policy rule needs.

A free model often drops a term it could have found (borrower type, a reporting deadline). This pass
asks once, for only those terms, and keeps an answer only if its quote checks out against the document.
A term that is still not found stays missing, and the evidence round and the rules handle it as before.
"""

from __future__ import annotations

from agents.extraction import ExtractionAgent, _fill, _term_lines, build_terms, derive_tenor
from agents.prompts import load_prompt
from agents.verification import term_is_verified, verify_terms
from backend.domain.extraction_io import ExtractionOutput
from backend.domain.models import ExtractedTerm, Policy
from backend.domain.policy import names_in
from backend.domain.taxonomy import TERMS_BY_KEY


def terms_needed_by(policy: Policy) -> set[str]:
    """Every term key a rule requires or tests in its applies_if."""
    keys: set[str] = set()
    for rule in policy.rules:
        keys |= set(rule.requires)
        if rule.applies_if:
            keys |= names_in(rule.applies_if)
    return keys & set(TERMS_BY_KEY)


def recover_missing(
    agent: ExtractionAgent, terms: list[ExtractedTerm], needed: set[str]
) -> list[ExtractedTerm]:
    wanted = [t for t in terms if t.status == "missing" and t.key in needed]
    if not wanted:
        return terms
    specs = [TERMS_BY_KEY[t.key] for t in wanted]
    _, template = load_prompt("extraction.recover")
    prompt = _fill(template, terms=_term_lines(specs), chunks=agent.document_text)
    try:
        out = agent.llm.invoke(prompt, ExtractionOutput, purpose="extract.recover")
    except Exception as exc:  # noqa: BLE001 - a bonus pass: losing it must not lose the first one
        agent.record_failure("extraction.recover", exc)
        return terms
    found = [t for t in build_terms(out.terms, specs, agent.by_id) if t.status != "missing"]
    checked, bad = verify_terms(found, agent.chunks, 0, 1)
    failed = {m.subject_ref for m in bad}
    kept = {t.term_id: t for t in checked if t.term_id not in failed and term_is_verified(t)}
    return derive_tenor([kept.get(t.term_id, t) for t in terms])
