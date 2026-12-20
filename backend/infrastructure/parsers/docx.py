"""DOCX parser. Word has no fixed pages, so pages are virtual: ~3,000 characters or an explicit page break."""

from __future__ import annotations

from pathlib import Path

from docx import Document

from backend.infrastructure.parsers.md import paginate_paragraphs
from backend.infrastructure.parsers.pdf import RawPage


def parse_docx(path: Path) -> list[RawPage]:
    paragraphs = [" ".join(p.text.split()) for p in Document(str(path)).paragraphs]
    return paginate_paragraphs([p for p in paragraphs if p])
