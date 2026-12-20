"""Split cleaned paragraphs into chunks with stable IDs (architecture §5.2).

ID scheme, built only from structure the splitter actually found:

    p07-s5.2-c(b)    page 7, section 5.2, clause (b)
    p02-s1.1-p03     page 2, section 1.1, third unlabelled paragraph of that section
    p19-sch1-p01     page 19, Schedule 1
    p08-art6-p01     article-level text before the first section of Article 6
    p01-para03       fallback: no section recognised, third paragraph on page 1

A citation never carries a section number the splitter did not find. A clause or
paragraph that runs onto the next page becomes a new chunk on that page with the same
section and clause. Chunks longer than MAX_CHARS are cut at sentence boundaries; the
extra pieces get a ".2", ".3" suffix.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from deal_review.domain.models import Chunk
from deal_review.infrastructure.text_cleaning import Para

MAX_CHARS = 1500

SECTION_RE = re.compile(
    r"^Section\s+(?P<num>\d+(?:\.\d+)*)\.?\s+(?P<title>[^.]{1,100}?)\.(?:\s+(?P<body>.+))?$", re.S
)
NUMBERED_RE = re.compile(r"^(?P<num>\d+(?:\.\d+)+)\.?\s+(?P<title>[A-Z][^.]{0,90}?)\.?$")
ARTICLE_RE = re.compile(r"^ARTICLE\s+(?P<num>[IVXLC]+|\d+)\b[.:\s\u2013\u2014-]*(?P<title>.*)$")
SCHEDULE_RE = re.compile(
    r"^(?P<kind>SCHEDULE|EXHIBIT|ANNEX)\s+(?P<num>[A-Z0-9]+)\b[.:\s\u2013\u2014-]*(?P<title>.*)$"
)
CLAUSE_RE = re.compile(r"^\((?P<m>[A-Za-z]{1,4})\)\s+\S")
DEFINITION_RE = re.compile(r'^["\u201c][A-Z][^"\u201d]{0,80}["\u201d]\s+(means|has|shall|is)\b')
ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"}
KIND_PREFIX = {"SCHEDULE": "sch", "EXHIBIT": "exh", "ANNEX": "ann"}


def roman_to_int(s: str) -> int:
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total = 0
    for a, b in zip(s, s[1:] + " ", strict=False):
        total += -vals[a] if b != " " and vals[a] < vals[b] else vals[a]
    return total


@dataclass
class _Open:
    """The chunk being built; sub-items and wrapped text are appended to it."""

    page: int
    section: str | None
    clause: str | None
    ordinal: int | None
    title: str | None
    text: str
    start: int  # offset of the first character in the full text


@dataclass
class SplitResult:
    chunks: list[Chunk]
    full_text: str
    coverage: float


def _offsets(paras: list[Para]) -> tuple[str, list[int]]:
    starts: list[int] = []
    pos = 0
    parts: list[str] = []
    for p in paras:
        starts.append(pos)
        parts.append(p.text)
        pos += len(p.text) + 2
    return "\n\n".join(parts), starts


def _cut(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    while len(text) > limit:
        window = text[:limit]
        cut = max(window.rfind(". "), window.rfind("; "), window.rfind(": "))
        cut = cut + 1 if cut > limit // 3 else window.rfind(" ")
        if cut <= 0:
            cut = limit
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        pieces.append(text)
    return pieces


def split(paras: list[Para]) -> SplitResult:
    full_text, starts = _offsets(paras)
    opened: list[_Open] = []

    section: str | None = None
    title: str | None = None
    last_clause: str | None = None
    ordinal: dict[str | None, int] = {}
    page_para = 0
    prev_page = None
    prev_text = ""

    def new_open(page: int, clause: str | None, text: str, start: int, ordn: int | None) -> None:
        opened.append(_Open(page, section, clause, ordn, title, text, start))

    for para, start in zip(paras, starts, strict=True):
        text = para.text
        if para.page != prev_page:
            page_para = 0
        page_para += 1
        first_on_page = page_para == 1 and prev_page is not None

        sec = SECTION_RE.match(text)
        num = NUMBERED_RE.match(text)
        art = ARTICLE_RE.match(text)
        sch = SCHEDULE_RE.match(text)
        clause = CLAUSE_RE.match(text)

        if art:
            n = art["num"]
            n = str(roman_to_int(n)) if n.isalpha() else n
            section, title, last_clause = f"art{n}", art["title"].strip() or None, None
            ordinal[section] = 0
        elif sch:
            section = f"{KIND_PREFIX[sch['kind']]}{sch['num'].lower()}"
            title, last_clause = sch["title"].strip() or None, None
            ordinal[section] = 0
        elif sec or num:
            m = sec or num
            assert m is not None
            section, title, last_clause = m["num"], m["title"].strip(), None
            ordinal[section] = 0
            body = sec["body"] if sec else None
            if body:  # heading with text: the whole paragraph is the section's first chunk
                ordinal[section] += 1
                new_open(para.page, None, text, start, ordinal[section])
        elif clause and section is not None and _top_level(clause["m"], last_clause):
            last_clause = clause["m"]
            new_open(para.page, last_clause, text, start, None)
        elif clause and section is not None and opened:
            opened[-1].text += "\n" + text  # a sub-item (ii), (A) joins its parent clause
        elif section is None:
            new_open(para.page, None, text, start, page_para)
        else:
            continuation = (
                first_on_page
                and opened
                and not DEFINITION_RE.match(text)
                and not re.search(r"[.:;]$", prev_text)
                and opened[-1].section == section
            )
            if continuation:
                last = opened[-1]
                new_open(para.page, last.clause, text, start, last.ordinal)
            else:
                ordinal[section] = ordinal.get(section, 0) + 1
                new_open(para.page, None, text, start, ordinal[section])
        prev_page, prev_text = para.page, text

    return _finish(opened, full_text)


def _top_level(marker: str, last_clause: str | None) -> bool:
    if len(marker) == 1 and marker.isupper():
        return False  # (A) is a sub-item
    if marker == "i":
        return last_clause == "h" or last_clause is None
    if marker in ROMAN:
        return False
    return marker.islower()


def _finish(opened: list[_Open], full_text: str) -> SplitResult:
    chunks: list[Chunk] = []
    seen: dict[str, int] = {}
    fallback_page = 0
    fallback_n = 0
    structural = 0
    total = 0
    for o in opened:
        recognised = o.section is not None
        if recognised:
            # numbered sections get an "s" prefix ("s5.2"); articles and schedules already read "art6", "sch1"
            assert o.section is not None
            sec = f"s{o.section}" if o.section[0].isdigit() else o.section
            if o.clause:
                base = f"p{o.page:02d}-{sec}-c({o.clause})"
            else:
                base = f"p{o.page:02d}-{sec}-p{o.ordinal:02d}"
        else:
            if o.page != fallback_page:
                fallback_page, fallback_n = o.page, 0
            fallback_n += 1
            base = f"p{o.page:02d}-para{fallback_n:02d}"
        pieces = _cut(o.text, MAX_CHARS)
        cursor = o.start
        for k, piece in enumerate(pieces):
            cid = base if k == 0 else f"{base}.{k + 1}"
            seen[cid] = seen.get(cid, 0) + 1
            if seen[cid] > 1:  # numbering restarted without a new section heading
                cid = f"{cid}~{seen[cid]}"
            at = full_text.find(piece[:40], cursor)
            at = cursor if at < 0 else at
            chunks.append(
                Chunk(
                    chunk_id=cid,
                    page=o.page,
                    section=o.section,
                    section_title=o.title,
                    clause=o.clause,
                    text=piece,
                    span=(at, at + len(piece)),
                )
            )
            cursor = at + len(piece)
            total += len(piece)
            if recognised:
                structural += len(piece)
    return SplitResult(chunks=chunks, full_text=full_text, coverage=(structural / total) if total else 0.0)
