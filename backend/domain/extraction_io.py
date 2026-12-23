"""What the model returns for extraction (the structured-output schemas, PDR 22.7).

These are deliberately plainer than ExtractedTerm: the model gives text and quotes, and code adds
page numbers, converts values, flags conflicts and derives dates.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RAW_QUOTE_CAP = 5000  # sanity bound only; extraction trims quotes to MAX_QUOTE_CHARS afterwards


class _IO(BaseModel):
    model_config = ConfigDict(extra="ignore")  # tolerate extra keys the model adds


class ModelEvidence(_IO):
    chunk_id: str
    quote: str
    value_text: str | None = None  # the value as written at this place, if it differs from the term's

    @field_validator("quote", mode="before")
    @classmethod
    def _cap(cls, v: object) -> object:
        # A long quote must never fail the whole answer: code trims it later (a prefix still verifies).
        return v[:RAW_QUOTE_CAP] if isinstance(v, str) else v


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


class RuleEvidence(_IO):
    rule_id: str = Field(description="The rule id exactly as listed in the prompt, e.g. CR-01.")
    result: Literal["found", "absent"]
    terms: list[ModelTerm] = []
    sections_searched: list[str] = []


class EvidenceBatch(_IO):
    answers: list[RuleEvidence]
