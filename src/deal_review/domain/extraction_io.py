"""What the model returns for extraction (the structured-output schemas, PDR 22.7).

These are deliberately plainer than ExtractedTerm: the model gives text and quotes, and code adds
page numbers, converts values, flags conflicts and derives dates.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from deal_review.domain.models import MAX_QUOTE_CHARS


class _IO(BaseModel):
    model_config = ConfigDict(extra="ignore")  # tolerate extra keys the model adds


class ModelEvidence(_IO):
    chunk_id: str
    quote: str = Field(max_length=MAX_QUOTE_CHARS * 2)  # over-long quotes are trimmed by code, not rejected
    value_text: str | None = None  # the value as written at this place, if it differs from the term's


class ModelStep(_IO):
    value_text: str
    applies: str


class ModelTerm(_IO):
    key: str = Field(
        description="The term key exactly as listed in the prompt, e.g. margin. Always required."
    )
    status: Literal["found", "missing", "ambiguous", "conflicting"]
    value_text: str | None = None
    summary: str | None = None  # for clause terms: one line saying what the clause does
    evidence: list[ModelEvidence] = []
    schedule: list[ModelStep] | None = None


class ExtractionOutput(_IO):
    terms: list[ModelTerm]


class EvidenceOutput(_IO):
    result: Literal["found", "absent"]
    terms: list[ModelTerm] = []
    sections_searched: list[str] = []
