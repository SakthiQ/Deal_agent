"""DOCX parser. Word has no fixed pages, so pages are virtual: ~3,000 characters or an explicit page break."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docx import Document
from docx.table import Table

from backend.infrastructure.parsers.md import paginate_paragraphs
from backend.infrastructure.parsers.pdf import RawPage


def _lines(container: Any) -> list[str]:
    """Paragraphs and tables in document order. A table row is one line, its cells separated by " | ":
    pricing and covenant levels are often stated only in a schedule table."""
    out: list[str] = []
    for item in container.iter_inner_content():
        if isinstance(item, Table):
            for row in item.rows:
                cells = list(dict.fromkeys(row.cells))  # a merged cell is listed once per column it spans
                out.append(" | ".join(t for t in (" ".join(_lines(c)) for c in cells) if t))
        else:
            out.append(" ".join(item.text.split()))
    return [line for line in out if line]


def parse_docx(path: Path) -> list[RawPage]:
    return paginate_paragraphs(_lines(Document(str(path))))
