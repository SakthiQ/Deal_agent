"""Score extracted terms against the hand-labelled gold answers (PDR 22.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from deal_review.domain.models import ExtractedTerm, GoldCase


@dataclass
class TermScore:
    correct: list[str] = field(default_factory=list)  # right status and value, with a verified quote
    strict: list[str] = field(default_factory=list)  # correct AND cites a gold-labelled chunk
    wrong_value: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)  # gold says found, run says missing
    wrong_status: list[str] = field(default_factory=list)
    uncited: list[str] = field(default_factory=list)  # right value, but not the gold chunk
    unverified: list[str] = field(default_factory=list)  # evidence that did not verify
    gold_found: int = 0

    @property
    def recall(self) -> float:
        return len(self.correct) / self.gold_found if self.gold_found else 1.0

    @property
    def strict_recall(self) -> float:
        return len(self.strict) / self.gold_found if self.gold_found else 1.0


def _value(v: Any) -> Any:
    return v["amount"] if isinstance(v, dict) and "amount" in v else v


def _same(a: Any, b: Any) -> bool:
    a, b = _value(a), _value(b)
    if isinstance(a, int | float) and isinstance(b, int | float) and not isinstance(a, bool):
        return abs(a - b) < 1e-9
    return bool(a == b)


def score_terms(gold: GoldCase, terms: list[ExtractedTerm]) -> TermScore:
    by_id = {t.term_id: t for t in terms}
    s = TermScore()
    for tid, g in gold.terms.items():
        t = by_id.get(tid)
        got = t.status if t else "missing"
        if g.status == "found":
            s.gold_found += 1
        if got != g.status:
            (s.missed if g.status == "found" and got == "missing" else s.wrong_status).append(tid)
            continue
        if t is None or g.status != "found":
            continue
        if g.schedule is not None:
            ok = [_value(x.normalized_value) for x in (t.schedule or [])] == g.schedule
        elif g.value is not None and tid.split(".")[1] not in _CLAUSE_OR_TEXT_LIKE:
            ok = _same(t.normalized_value, g.value)
        else:
            ok = True  # clause and free-text terms are judged on citation only
        if any(not e.verified for e in t.evidence):
            s.unverified.append(tid)
        if not ok:
            s.wrong_value.append(tid)
        elif t.evidence and not any(e.verified for e in t.evidence):
            continue  # right value but nothing verified: not counted as correct
        else:
            s.correct.append(tid)
            if not g.chunks or {e.chunk_id for e in t.evidence} & set(g.chunks):
                s.strict.append(tid)
            else:
                s.uncited.append(tid)  # right value, verified quote, but not the chunk the label names
    return s


_CLAUSE_OR_TEXT_LIKE = {
    "borrower", "lender", "facility_type", "currency", "availability_period", "fees", "interest_period",
    "benchmark", "collateral_description", "collateral_perfection", "governing_law", "jurisdiction",
}  # fmt: skip
