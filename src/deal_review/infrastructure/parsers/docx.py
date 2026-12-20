"""DOCX parser. Word has no fixed pages, so pages are virtual: ~3,000 characters or an explicit page break."""

from __future__ import annotations

from pathlib import Path

from docx import Document

from deal_review.infrastructure.parsers.md import paginate_paragraphs
from deal_review.infrastructure.parsers.pdf import RawPage


def parse_docx(path: Path) -> list[RawPage]:
    paragraphs = [" ".join(p.text.split()) for p in Document(str(path)).paragraphs]
    return paginate_paragraphs([p for p in paragraphs if p])
