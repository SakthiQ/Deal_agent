"""Document parsers: PDF (PyMuPDF), DOCX (python-docx) and Markdown/plain text."""

from __future__ import annotations

from pathlib import Path

from deal_review.infrastructure.parsers.docx import parse_docx
from deal_review.infrastructure.parsers.md import parse_markdown
from deal_review.infrastructure.parsers.pdf import RawLine, RawPage, parse_pdf

__all__ = ["RawLine", "RawPage", "detect_type", "parse_document"]


class UnsupportedDocument(ValueError):
    pass


def detect_type(path: Path) -> str:
    """Decide by magic bytes first, then by extension."""
    head = path.read_bytes()[:8]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK"):
        return "docx"
    if path.suffix.lower() in {".md", ".txt", ".markdown"}:
        return "md"
    raise UnsupportedDocument(f"cannot tell what kind of document {path.name} is")


def parse_document(path: Path) -> list[RawPage]:
    kind = detect_type(path)
    return {"pdf": parse_pdf, "docx": parse_docx, "md": parse_markdown}[kind](path)
