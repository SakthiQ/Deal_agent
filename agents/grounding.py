"""Find the clause that states a value the model reported without a usable quote.

On a long agreement the model often reads a value correctly but gives no quote, or quotes the clause
next door. Asking it again costs a whole-document call and often fails the same way. The value is
copied from the document, so code can look for it. This only proposes evidence: the quote is cut from
the document, marked `located_by_code`, and still goes through A3 like any other.

It is deliberately strict: "5%" or "New York" can appear in clauses about something else, so a clause counts
only if it also uses the term's own vocabulary. For numbers and dates, more than MAX_HITS such clauses means
"not located".
"""

from __future__ import annotations

import re

from agents.verification import check_evidence
from backend.domain.models import MAX_QUOTE_CHARS, MIN_QUOTE_CHARS, Chunk, Evidence, ExtractedTerm
from backend.domain.normalize import find_value, normalize_text_for_match
from backend.domain.taxonomy import TERMS_BY_KEY, TermSpec

MAX_HITS = 3
_NUMERIC = {"money", "percent", "ratio", "duration", "duration_days", "date"}
_MIN_VALUE_CHARS = 4  # "5%" or "USD" alone is too short to search for


def _has_cue(spec: TermSpec, text: str) -> bool:
    low = text.lower()
    return any(re.search(r"(?<!\w)" + re.escape(cue), low) for cue in spec.cues)


def _window(chunk: Chunk, norm: str, start: int, length: int) -> str:
    """At most MAX_QUOTE_CHARS of the clause, containing the value, cut at word boundaries."""
    if len(chunk.text) <= MAX_QUOTE_CHARS:
        return chunk.text
    if start + length <= MAX_QUOTE_CHARS:
        cut = norm[:MAX_QUOTE_CHARS]
        end = cut.rfind(" ")
        return cut[:end] if end >= start + length else cut
    left = max(0, start - (MAX_QUOTE_CHARS - length) // 2)
    left = norm.find(" ", left, start) + 1 or start  # next word start; the value itself if there is none
    cut = norm[left : left + MAX_QUOTE_CHARS]
    end = cut.rfind(" ")
    return cut[:end] if left + end >= start + length else cut


def locate(spec: TermSpec, value_text: str, chunks: list[Chunk]) -> list[Evidence]:
    """The clauses that state this value for this term, or [] when that cannot be told."""
    needle = normalize_text_for_match(value_text).lower()
    if not _MIN_VALUE_CHARS <= len(needle) <= MAX_QUOTE_CHARS:
        return []
    hits: list[tuple[Chunk, str, int]] = []
    for c in chunks:
        norm = normalize_text_for_match(c.text)
        m = find_value(value_text, norm)
        if m:
            hits.append((c, norm, m.start()))
    cued = [h for h in hits if _has_cue(spec, h[1])]
    if spec.type == "clause":
        chosen = (cued or hits)[:1]  # the needle is a whole sentence of the answer, so it is its own proof
    elif spec.type in _NUMERIC:
        chosen = cued if len(cued) <= MAX_HITS else []
    else:
        chosen = cued[:1]
    return [
        Evidence(
            chunk_id=c.chunk_id,
            page=c.page,
            section=f"{c.section} {c.section_title}".strip() if c.section else None,
            clause=c.clause,
            quote=_window(c, norm, at, len(needle)),
            located_by_code=True,
        )
        for c, norm, at in chosen
    ]


def ground(term: ExtractedTerm, chunks: list[Chunk]) -> ExtractedTerm:
    """Give a found term real evidence if it has none that holds. Anything else is returned unchanged.

    A term with at least one good quote is left alone: a second quote that fails may be a sign of a
    conflict, and that is for A3 to send back, not for code to hide.
    """
    spec = TERMS_BY_KEY[term.key]
    if term.status != "found" or term.derived or term.schedule or not term.value_text or spec.type == "enum":
        return term
    by_id = {c.chunk_id: c for c in chunks}
    cited = {
        e.chunk_id: normalize_text_for_match(by_id[e.chunk_id].text)
        for e in term.evidence
        if e.chunk_id in by_id
    }
    if any(check_evidence(term, e, by_id, cited)[1].reason is None for e in term.evidence):
        return term
    if spec.type == "clause":
        found = _locate_clause(spec, term.value_text, chunks)
    else:
        found = locate(spec, term.value_text, chunks)
    return term.model_copy(update={"evidence": found}) if found else term


def _locate_clause(spec: TermSpec, text: str, chunks: list[Chunk]) -> list[Evidence]:
    """A clause answer is often several clauses run together: use the first sentence found word for word."""
    for part in re.split(r"(?<=[.;:])\s+", text):
        part = part.strip()[:MAX_QUOTE_CHARS]
        if len(part) >= max(MIN_QUOTE_CHARS, 40):
            found = locate(spec, part, chunks)
            if found:
                return found
    return []
