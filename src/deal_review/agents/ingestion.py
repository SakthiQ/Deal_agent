"""A1 Ingestion: parse, clean and split the document into chunks with stable IDs. No model calls."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from deal_review.domain.models import AgentError, Chunk
from deal_review.domain.state import DealReviewState
from deal_review.infrastructure.clause_splitter import split
from deal_review.infrastructure.parsers import parse_document
from deal_review.infrastructure.text_cleaning import clean_pages

MIN_TEXT_CHARS = 500  # fewer than this means a scanned or empty document


class IngestionError(ValueError):
    pass


@dataclass
class Ingested:
    chunks: list[Chunk]
    pages: int
    sha256: str
    coverage: float
    full_text: str


def ingest(path: Path) -> Ingested:
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    raw_pages = parse_document(path)
    paras = clean_pages(raw_pages)
    chars = sum(len(p.text) for p in paras)
    if chars < MIN_TEXT_CHARS:
        raise IngestionError(
            f"only {chars} characters of text were extracted from {path.name}; "
            "it is probably a scanned document. No model calls were made."
        )
    result = split(paras)
    return Ingested(result.chunks, len(raw_pages), sha, result.coverage, result.full_text)


def ingestion_node(state: DealReviewState) -> dict[str, Any]:
    """Graph node. state['inputs'].file is the document path; fails fast on a bad input."""
    inputs = state["inputs"]
    try:
        doc = ingest(Path(inputs.file))
    except (IngestionError, OSError, ValueError) as exc:
        return {
            "status": "failed",
            "errors": [AgentError(node="ingestion", error_type=type(exc).__name__, message=str(exc))],
        }
    meta = inputs.model_copy(
        update={
            "sha256": doc.sha256,
            "pages": doc.pages,
            "chunks": len(doc.chunks),
            "splitter_coverage": round(doc.coverage, 4),
        }
    )
    return {
        "chunks": doc.chunks,
        "inputs": meta,
        "status": "running",
        "attempts": {"extraction": 0, "evidence": 0},
        "check_pass": 0,
    }
