"""Markdown and plain-text parser. Virtual pages: explicit page breaks, else every ~3,000 characters."""

from __future__ import annotations

import re
from pathlib import Path

from deal_review.infrastructure.parsers.pdf import RawLine, RawPage

VIRTUAL_PAGE_CHARS = 3000
_BREAK = re.compile(r"<!--\s*pagebreak\s*-->|\f")


def paginate_paragraphs(paragraphs: list[str]) -> list[RawPage]:
    """Group paragraphs into virtual pages of about VIRTUAL_PAGE_CHARS characters."""
    pages: list[RawPage] = []
    current: list[str] = []
    size = 0
    for para in paragraphs:
        if current and size + len(para) > VIRTUAL_PAGE_CHARS:
            pages.append(_page(len(pages) + 1, current))
            current, size = [], 0
        current.append(para)
        size += len(para)
    if current:
        pages.append(_page(len(pages) + 1, current))
    return pages


def _page(number: int, paragraphs: list[str]) -> RawPage:
    # One RawLine per paragraph, full width: the cleaner treats each as its own paragraph.
    page = RawPage(number=number)
    for i, para in enumerate(paragraphs):
        page.lines.append(RawLine(para, 0.0, 1000.0, float(i), float(i) + 1, para_end=True))
    return page


def parse_markdown(path: Path) -> list[RawPage]:
    text = path.read_text(encoding="utf-8")
    parts = [p for p in _BREAK.split(text) if p.strip()]
    if len(parts) > 1:
        return [_page(i, _paras(p)) for i, p in enumerate(parts, start=1)]
    return paginate_paragraphs(_paras(text))


def _paras(text: str) -> list[str]:
    paras = []
    for block in re.split(r"\n\s*\n", text):
        block = re.sub(r"^#+\s*", "", block.strip())
        block = re.sub(r"\*\*|\*", "", block)
        if block:
            paras.append(" ".join(block.split()))
    return paras
