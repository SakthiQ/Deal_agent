"""A3 Evidence Verification: deterministic, no model (PDR section 8, point 4).

For every piece of evidence it proves two things: the quote is word for word in the cited chunk,
and the value as written is in the quote and converts to the value A2 reported. It never repairs
anything. A failure becomes a typed `RetryRequest` back to A2, with the closest real text when
there is one (fuzzy matching is used for that suggestion only, never to pass a quote).

It also looks for what A2 did not mention: another clause that gives a key figure a different value.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from backend.domain.models import (
    MIN_QUOTE_CHARS,
    AgentMessage,
    Chunk,
    Evidence,
    ExtractedTerm,
)
from backend.domain.normalize import find_value, normalize, normalize_text_for_match, same_value
from backend.domain.taxonomy import TERMS_BY_KEY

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
        if not value_text or not find_value(value_text, quote):
            return ev, EvidenceCheck("value_not_in_quote")
        ev.value_in_quote = True
        n = normalize(spec, value_text)
        claimed = term.normalized_value if term.status == "found" and ev.value_text is None else n.value
        if not n.consistent or n.value != claimed or _unreported(term, ev):
            ev.value_in_quote = False
            return ev, EvidenceCheck("value_mismatch")
    else:
        if len(quote) < MIN_QUOTE_CHARS:
            return ev, EvidenceCheck("quote_too_short")
        ev.value_in_quote = bool(value_text and find_value(value_text, quote))
    return ev, EvidenceCheck(None)


def _unreported(term: ExtractedTerm, ev: Evidence) -> bool:
    """The quote gives a second value the term does not mention: "3.75 to 1.00 until June 2027 and 5.50 to
    1.00 thereafter" reported as plain 3.75. Only for terms that may step up or down."""
    spec = TERMS_BY_KEY[term.key]
    if not spec.schedule_allowed or term.status != "found":
        return False
    told = [term.normalized_value, *(s.normalized_value for s in term.schedule or [])]
    return any(not any(same_value(spec, r, v) for v in told) for r in normalize(spec, ev.quote).readings)


# How an agreement names the figures a rule tests, right before stating them. Only terms where this wording is
# specific enough: "principal amount of" also introduces fees and thresholds, so the loan amount is not here.
_NAMED = {
    "margin": re.compile(r"\bmargin\b", re.I),
    "max_leverage_ratio": re.compile(r"\bleverage ratio\b", re.I),
    "min_dscr": re.compile(r"\b(?:debt service|fixed charge) coverage ratio\b|\bdscr\b", re.I),
    "tenor_months": re.compile(r"\b(?:term|tenor) of the (?:loan|facility)\b", re.I),
}
_REACH = 120  # characters after the name in which its value is expected


def _stated_differently(
    term: ExtractedTerm, chunks: list[Chunk], norm_text: dict[str, str]
) -> Evidence | None:
    """A clause A2 did not cite that names this figure and gives it none of the values A2 reported."""
    name, spec = _NAMED.get(term.key), TERMS_BY_KEY[term.key]
    if name is None:
        return None
    told = [term.normalized_value, *(s.normalized_value for s in term.schedule or [])]
    cited = {e.chunk_id for e in term.evidence}
    for c in chunks:
        text = norm_text[c.chunk_id]
        for m in [] if c.chunk_id in cited else name.finditer(text):
            said = text[m.start() : m.end() + _REACH]
            said = re.split(r"(?<=[a-z)])\.\s|;", said)[0]  # to the end of the sentence
            n = normalize(spec, said)
            if n.consistent and not any(same_value(spec, n.value, v) for v in told):
                return Evidence(
                    chunk_id=c.chunk_id,
                    page=c.page,
                    section=f"{c.section} {c.section_title}".strip() if c.section else None,
                    clause=c.clause,
                    quote=said,
                    value_text=said,
                    verified=True,
                    value_in_quote=True,
                    located_by_code=True,
                )
    return None


def _check_steps(term: ExtractedTerm, evidence: list[Evidence], norm_text: dict[str, str]) -> ExtractedTerm:
    """Mark each step of a schedule that a cited, verified clause states."""
    if not term.schedule:
        return term
    spec = TERMS_BY_KEY[term.key]
    cited = [norm_text[e.chunk_id] for e in evidence if e.verified]
    steps = []
    for s in term.schedule:
        n = normalize(spec, s.value_text)
        ok = n.consistent and any(find_value(s.value_text, text) for text in cited)
        steps.append(s.model_copy(update={"verified": ok}))
    return term.model_copy(update={"schedule": steps})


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
        term = _check_steps(term.model_copy(update={"evidence": checked}), checked, norm_text)
        other = None
        if term.status == "found" and not term.derived and term_is_verified(term):
            other = _stated_differently(term, chunks, norm_text)
        if other:
            mine = [e.model_copy(update={"value_text": e.value_text or term.value_text}) for e in checked]
            term = term.model_copy(
                update={"status": "conflicting", "normalized_value": None, "evidence": [*mine, other]}
            )
        out.append(term)
        if first_bad is None and any(not s.verified for s in term.schedule or []):
            first_bad = (checked[0], EvidenceCheck("value_not_in_quote")) if checked else None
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
    """True when the evidence proves the term, by the same tests A3 sends it back on: every quote is real,
    states the value (or, for a clause, is long enough to mean something), and every step of a schedule is
    stated too. A found term with no evidence at all is not verified."""
    if term.status in ("found", "conflicting") and not term.evidence and not term.derived:
        return False
    by_value = term.status == "found" and not term.derived and TERMS_BY_KEY[term.key].type != "clause"
    return all(
        e.verified and (e.value_in_quote if by_value else len(e.quote) >= MIN_QUOTE_CHARS)
        for e in term.evidence
    ) and all(s.verified for s in term.schedule or [])
