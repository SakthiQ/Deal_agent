"""PDF parser: text lines with their positions, page by page (PyMuPDF)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pymupdf


@dataclass
class RawLine:
    text: str
    x0: float
    x1: float
    y0: float
    y1: float
    para_end: bool = False  # True when the parser already knows this line ends a paragraph


@dataclass
class RawPage:
    number: int  # 1-based; virtual for DOCX and Markdown
    lines: list[RawLine] = field(default_factory=list)


def parse_pdf(path: Path) -> list[RawPage]:
    pages: list[RawPage] = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            raw = RawPage(number=i)
            for block in page.get_text("dict")["blocks"]:
                if block.get("type") != 0:
                    continue
                for line in block["lines"]:
                    text = "".join(span["text"] for span in line["spans"]).rstrip()
                    if text.strip():
                        x0, y0, x1, y1 = line["bbox"]
                        raw.lines.append(RawLine(text, x0, x1, y0, y1))
            raw.lines.sort(key=lambda ln: (round(ln.y0, 0), ln.x0))
            pages.append(raw)
    return pages
