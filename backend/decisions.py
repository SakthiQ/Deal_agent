"""What a person decided about each escalated item, kept beside the report.

The report is the record of what the agents concluded, so it is never edited. Decisions go in their own
file, one entry per escalation, with every earlier decision kept as history.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FILE = "decisions.json"
_lock = threading.Lock()

Outcome = Literal["confirmed", "cleared", "more_information"]


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Outcome
    note: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _explained(self) -> DecisionInput:
        self.note = self.note.strip()
        if self.outcome == "cleared" and not self.note:
            raise ValueError("Say why the item is cleared.")
        return self


class Decision(DecisionInput):
    escalation_id: str
    decided_at: str
    history: list[dict[str, str]] = []


def load(folder: Path) -> dict[str, Decision]:
    path = folder / FILE
    if not path.exists():
        return {}
    return {k: Decision.model_validate(v) for k, v in json.loads(path.read_text("utf-8")).items()}


def decided(old: Decision | None, escalation_id: str, given: DecisionInput) -> Decision:
    """The new decision, carrying the one it replaces in its history."""
    history = list(old.history) if old else []
    if old:
        history.append({"outcome": old.outcome, "note": old.note, "decided_at": old.decided_at})
    return Decision(
        escalation_id=escalation_id, outcome=given.outcome, note=given.note, history=history,
        decided_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )  # fmt: skip


def record(folder: Path, escalation_id: str, given: DecisionInput) -> Decision:
    with _lock:
        saved = load(folder)
        new = decided(saved.get(escalation_id), escalation_id, given)
        saved[escalation_id] = new
        tmp = folder / f"{FILE}.tmp"
        tmp.write_text(
            json.dumps({k: v.model_dump() for k, v in saved.items()}, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(folder / FILE)  # a crash half-way leaves the old file, not a broken one
        return new
