"""Build deal.pdf from deal.md for the two synthetic samples, so page numbers are stable.

Each `<!-- pagebreak -->` starts a new page. To exercise the ingestion cleaning,
every page gets a running header ("CONFIDENTIAL - SYNTHETIC SAMPLE") and a page-number
footer, and some long words carry soft hyphens, so they break across lines with a hyphen
the way real filings do. Ligature glyphs (e.g. "fi") also come from the font.

    uv run python scripts/make_sample_pdfs.py
"""

from __future__ import annotations

import html
import re
import sys
import tempfile
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
CASES = ("normal_northwind", "edge_harborpoint")
HEADER = "CONFIDENTIAL - SYNTHETIC SAMPLE"
HYPHENATE = (
    "commercially",
    "indemnification",
    "representations",
    "enforceable",
    "Indebtedness",
    "unrestricted",
    "satisfaction",
    "amortization",
    "appraisal",
    "acknowledged",
    "prepayment",
    "participations",
    "organizational",
    "successors",
)
CSS = """
body { font-family: serif; font-size: 11pt; line-height: 1.5; }
h1 { font-size: 22pt; text-align: center; margin-top: 90pt; margin-bottom: 14pt; }
h2 { font-size: 13pt; margin-top: 4pt; margin-bottom: 8pt; }
p { margin-top: 0; margin-bottom: 7pt; text-align: justify; }
p.title { text-align: center; }
"""
PAGE = pymupdf.paper_rect("letter")
BODY = PAGE + (72, 80, -72, -80)


def soft_hyphenate(text: str) -> str:
    for word in HYPHENATE:
        mid = len(word) // 2
        text = re.sub(rf"\b{word}\b", word[:mid] + "\u00ad" + word[mid:], text)
    return text


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<i>\1</i>", text)
    return text


def page_html(block: str) -> str:
    out = []
    for raw in block.strip().splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        else:
            m = re.match(r"(Section \d+\.\d+ [^.]+\.)(.*)", line)
            body = f"<b>{inline(m[1])}</b>{inline(m[2])}" if m else inline(line)
            cls = ' class="title"' if block.lstrip().startswith("# ") else ""
            out.append(f"<p{cls}>{body}</p>")
    return soft_hyphenate("\n".join(out))


def build(case: str) -> Path:
    src = ROOT / "samples" / case / "deal.md"
    blocks = [b for b in re.split(r"<!-- pagebreak -->", src.read_text(encoding="utf-8")) if b.strip()]
    tmpdir = tempfile.TemporaryDirectory()
    tmp = Path(tmpdir.name) / "build.pdf"
    writer = pymupdf.DocumentWriter(str(tmp))
    for block in blocks:
        story = pymupdf.Story(html=page_html(block), user_css=CSS)
        more = True
        while more:
            dev = writer.begin_page(PAGE)
            more, _ = story.place(BODY)
            story.draw(dev)
            writer.end_page()
    writer.close()

    doc = pymupdf.open(tmp)
    total = doc.page_count
    for i, page in enumerate(doc, start=1):
        page.insert_textbox(
            pymupdf.Rect(72, 36, PAGE.width - 72, 60),
            HEADER,
            fontsize=8.5,
            fontname="helv",
            align=pymupdf.TEXT_ALIGN_CENTER,
        )
        page.insert_textbox(
            pymupdf.Rect(72, PAGE.height - 56, PAGE.width - 72, PAGE.height - 36),
            f"Page {i}",
            fontsize=9,
            fontname="helv",
            align=pymupdf.TEXT_ALIGN_CENTER,
        )
    out = ROOT / "samples" / case / "deal.pdf"
    doc.set_metadata({"title": f"Synthetic sample: {case}", "author": "synthetic", "creationDate": ""})
    doc.save(out, garbage=3, deflate=True)
    doc.close()
    del writer
    tmpdir.cleanup()
    print(f"{case}: {total} pages -> {out.relative_to(ROOT)}")
    return out


if __name__ == "__main__":
    for case in sys.argv[1:] or CASES:
        build(case)
