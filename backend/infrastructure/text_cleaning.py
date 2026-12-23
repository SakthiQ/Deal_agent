"""Clean raw page lines into paragraphs before splitting (architecture §5.2).

The model sees the cleaned text, so its quotes match it exactly. Steps:
  1. Unicode NFKC (ligatures such as "fi" become "fi"), strip zero-width characters
     (NFKC leaves U+200B-U+200D and U+FEFF in place), collapse whitespace.
  2. Drop headers, footers and page numbers: lines in the first or last three lines of a page
     whose digit-normalized text repeats on at least half the pages, and bare page numbers.
  3. Join lines into paragraphs. A paragraph ends where a line stops short of the right margin;
     a strong heading ("Section 4.1 Maturity.", "ARTICLE 5", "SCHEDULE 1") always starts one.
  4. Rejoin words broken across lines with a hyphen, but keep real compounds ("out-of-pocket").
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

from backend.infrastructure.parsers.pdf import RawLine, RawPage

ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u200e\u200f\ufeff\u2060\u00ad"))
PAGE_NUMBER = re.compile(r"^(page\s+)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.I)
STRONG_HEADING = re.compile(
    r"^(Section\s+\d+(\.\d+)*\.?\s+[A-Z]|ARTICLE\s+([IVXLC]+|\d+)\b|SCHEDULE\s+\w+\b)"
)
SHORT_LINE_GAP = 12.0  # points short of the right margin that marks the end of a paragraph
EDGE_LINES = 3


@dataclass
class Para:
    page: int
    text: str


def normalize_line(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(ZERO_WIDTH)
    return " ".join(text.replace("\xa0", " ").split())


def _key(text: str) -> str:
    return re.sub(r"\d+", "#", text.strip().lower())


def _drop_repeating_edges(pages: list[RawPage]) -> None:
    threshold = max(2, math.ceil(0.5 * len(pages)))
    seen: dict[str, set[int]] = {}
    for page in pages:
        edge = page.lines[:EDGE_LINES] + page.lines[-EDGE_LINES:]
        for ln in edge:
            seen.setdefault(_key(ln.text), set()).add(page.number)
    repeating = {k for k, v in seen.items() if len(v) >= threshold}
    for page in pages:
        keep: list[RawLine] = []
        n = len(page.lines)
        for i, ln in enumerate(page.lines):
            at_edge = i < EDGE_LINES or i >= n - EDGE_LINES
            if at_edge and (_key(ln.text) in repeating or PAGE_NUMBER.match(ln.text.strip())):
                continue
            keep.append(ln)
        page.lines = keep


def _vocabulary(pages: list[RawPage]) -> set[str]:
    """Words of the document, leaving out the two halves of words broken at a line end."""
    vocab: set[str] = set()
    for page in pages:
        for i, ln in enumerate(page.lines):
            tokens = re.findall(r"[A-Za-z]+", ln.text)
            if ln.text.endswith("-") and tokens:
                tokens = tokens[:-1]
            if i > 0 and page.lines[i - 1].text.endswith("-") and tokens:
                tokens = tokens[1:]
            vocab.update(t.lower() for t in tokens)
    return vocab


def _join(prev: str, nxt: str, vocab: set[str]) -> str:
    """Join two wrapped lines, rejoining a word that was split with a hyphen."""
    if prev.endswith("-") and nxt[:1].islower():
        if re.search(r"[A-Za-z]-[A-Za-z]+-$", prev):
            return prev + nxt  # "know-your-" / "customer": already a compound, so this hyphen is real too
        left = re.search(r"([A-Za-z]+)-$", prev)
        right = re.match(r"[A-Za-z]+", nxt)
        if left and right:
            whole = (left[1] + right[0]).lower()
            if whole in vocab:  # the joined word appears unbroken elsewhere
                return prev[:-1] + nxt
            if left[1].lower() not in vocab:  # the left half is not a word: a broken word
                return prev[:-1] + nxt
        return prev + nxt  # a real compound: keep the hyphen
    return prev + " " + nxt


def clean_pages(pages: list[RawPage]) -> list[Para]:
    for page in pages:
        for ln in page.lines:
            ln.text = normalize_line(ln.text)
        page.lines = [ln for ln in page.lines if ln.text]
    _drop_repeating_edges(pages)
    vocab = _vocabulary(pages)

    paras: list[Para] = []
    for page in pages:
        if not page.lines:
            continue
        right = max(ln.x1 for ln in page.lines)
        current: str | None = None
        prev: RawLine | None = None
        for ln in page.lines:
            starts_new = (
                current is None
                or prev is None
                or prev.para_end
                or prev.x1 < right - SHORT_LINE_GAP
                or bool(STRONG_HEADING.match(ln.text))
            )
            if starts_new:
                if current:
                    paras.append(Para(page.number, current))
                current = ln.text
            else:
                current = _join(current or "", ln.text, vocab)
            prev = ln
        if current:
            paras.append(Para(page.number, current))
    return paras
