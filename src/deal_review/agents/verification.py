"""A3 Evidence Verification: deterministic, no model (PDR section 8, point 4).

For every piece of evidence it proves two things: the quote is word for word in the cited chunk,
and the value as written is in the quote and converts to the value A2 reported. It never repairs
anything. A failure becomes a typed `RetryRequest` back to A2, with the closest real text when
there is one (fuzzy matching is used for that suggestion only, never to pass a quote).
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from deal_review.domain.models import (
    MIN_QUOTE_CHARS,
    AgentMessage,
    Chunk,
    Evidence,
    ExtractedTerm,
)
from deal_review.domain.normalize import normalize, normalize_text_for_match
from deal_review.domain.taxonomy import TERMS_BY_KEY

CLOSEST_MIN_SCORE = 60.0  # below this the "closest text" is noise and is not offered


@dataclass
class EvidenceCheck:
    reason: str | None  # None = passed
    closest_text: str | None = None


def _closest(quote: str, chunk_texts: list[str]) -> str | None:
    best, best_score = None, 0.0
    for text in chunk_texts:
        al = fuzz.partial_ratio_alignment(quote, text)
        if al and al.score > best_score:
            best, best_score = text[al.dest_start : al.dest_end], al.score
    return best if best and best_score >= CLOSEST_MIN_SCORE else None


def check_evidence(
    term: ExtractedTerm, ev: Evidence, chunks: dict[str, Chunk], norm_text: dict[str, str]
) -> tuple[Evidence, EvidenceCheck]:
    """Return the evidence with its flags set, and what (if anything) is wrong with it."""
    quote = normalize_text_for_match(ev.quote)
    ev = ev.model_copy(update={"verified": False, "value_in_quote": False, "found_in_chunk": None})
    spec = TERMS_BY_KEY[term.key]
    cited = norm_text.get(ev.chunk_id)

    if cited is None or quote not in cited:
        elsewhere = next((cid for cid, t in norm_text.items() if quote in t and cid != ev.chunk_id), None)
        if elsewhere:
            ev.found_in_chunk = elsewhere
            return ev, EvidenceCheck("quote_in_other_chunk", norm_text[elsewhere])
        pool = [cited] if cited is not None else list(norm_text.values())
        return ev, EvidenceCheck("quote_not_in_chunk", _closest(quote, pool))
    ev.verified = True

    needs_value = not term.derived and spec.type != "clause"
    value_text = ev.value_text or term.value_text
    # a conflict carries a value per place; where A2 gave none, the quote alone is checked
    if term.status == "conflicting" and not ev.value_text:
        needs_value = False
    if needs_value and term.status in ("found", "conflicting"):
        if not value_text or normalize_text_for_match(value_text).lower() not in quote.lower():
            return ev, EvidenceCheck("value_not_in_quote")
        ev.value_in_quote = True
        n = normalize(spec, value_text)
        claimed = term.normalized_value if term.status == "found" and ev.value_text is None else n.value
        if not n.consistent or n.value != claimed:
            ev.value_in_quote = False
            return ev, EvidenceCheck("value_mismatch")
    else:
        if len(quote) < MIN_QUOTE_CHARS:
            return ev, EvidenceCheck("quote_too_short")
        ev.value_in_quote = bool(value_text and value_text.lower() in quote.lower())
    return ev, EvidenceCheck(None)


def verify_terms(
    terms: list[ExtractedTerm], chunks: list[Chunk], check_pass: int, next_msg: int
) -> tuple[list[ExtractedTerm], list[AgentMessage]]:
    """Check every term. Returns the terms with evidence flags set, and one RetryRequest per failing term."""
    by_id = {c.chunk_id: c for c in chunks}
    norm_text = {c.chunk_id: normalize_text_for_match(c.text) for c in chunks}
    out: list[ExtractedTerm] = []
    messages: list[AgentMessage] = []
    for term in terms:
        checked: list[Evidence] = []
        first_bad: tuple[Evidence, EvidenceCheck] | None = None
        for ev in term.evidence:
            new_ev, res = check_evidence(term, ev, by_id, norm_text)
            checked.append(new_ev)
            if res.reason and first_bad is None:
                first_bad = (new_ev, res)
        out.append(term.model_copy(update={"evidence": checked}))
        if term.status in ("found", "conflicting") and not term.evidence and not term.derived:
            first_bad = (Evidence(chunk_id="-", page=0, quote="-"), EvidenceCheck("no_evidence"))
        # a term A2 says is missing has nothing to prove; a failing "TBD" quote is only flagged
        if first_bad and term.status != "missing":
            ev, res = first_bad
            messages.append(
                AgentMessage(
                    msg_id=f"M-{next_msg + len(messages):02d}",
                    kind="RetryRequest",
                    sender="verification",
                    recipient="extraction",
                    subject_ref=term.term_id,
                    payload={
                        "check_pass": check_pass,
                        "reason": res.reason,
                        "previous_value_text": ev.value_text or term.value_text,
                        "previous_quote": ev.quote if ev.chunk_id != "-" else None,
                        "closest_text": res.closest_text,
                    },
                )
            )
    return out, messages


def term_is_verified(term: ExtractedTerm) -> bool:
    """True when every piece of evidence passed. A found term with no evidence at all is not verified."""
    if term.status in ("found", "conflicting") and not term.evidence and not term.derived:
        return False
    return all(e.verified and (e.value_in_quote or term.derived or not e.value_text) for e in term.evidence)
