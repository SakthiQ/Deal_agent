"""Score extracted terms against the hand-labelled gold answers (PDR 22.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from agents.verification import term_is_verified
from backend.domain.models import ExtractedTerm, GoldCase, Report
from backend.domain.normalize import find_value


@dataclass
class TermScore:
    correct: list[str] = field(default_factory=list)  # right status and value, and its evidence verified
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
        elif tid.split(".")[1] in _NAMES and g.value:
            ok = any(find_value(str(v), t.value_text or "") for v in (g.value, *g.value_text_alternatives))
        elif g.value is not None and tid.split(".")[1] not in _DESCRIBED:
            ok = _same(t.normalized_value, g.value)
        else:
            ok = True  # the label describes the clause in its own words: judged on the quote and its place
        if not term_is_verified(t):
            s.unverified.append(tid)
        if not ok:
            s.wrong_value.append(tid)
        elif term_is_verified(t):
            s.correct.append(tid)
            if not g.chunks or {e.chunk_id for e in t.evidence} & set(g.chunks):
                s.strict.append(tid)
            else:
                s.uncited.append(tid)  # right value, verified quote, but not the chunk the label names
    return s


# the answer must contain the name on the label
_NAMES = {"borrower", "lender", "benchmark", "governing_law", "facility_type"}
# labels such as "1.00% upfront fee" sum a clause up, so there is no exact text to compare with
_DESCRIBED = {
    "currency", "availability_period", "fees", "interest_period", "collateral_description",
    "collateral_perfection", "jurisdiction",
}  # fmt: skip


@dataclass
class ReportScore:
    """How one report compares with the hand-labelled gold answers."""

    rules_total: int = 0
    rules_right: list[str] = field(default_factory=list)
    rules_wrong: list[str] = field(default_factory=list)  # "CR-10: expected pass, got needs_human_review"
    recommendation: str | None = None
    recommendation_expected: str | None = None
    escalations: int = 0
    false_escalations: list[str] = field(default_factory=list)  # on a rule the gold labels call a clear pass
    unsafe: list[str] = field(default_factory=list)  # passed, though gold says fail or review
    evidence_replies: int = 0
    retries: int = 0
    terms: TermScore = field(default_factory=TermScore)
    status: str = ""

    @property
    def recommendation_ok(self) -> bool:
        return self.recommendation == self.recommendation_expected


def score_report(report: Report, gold: GoldCase) -> ReportScore:
    got = {r.rule_id: r for r in report.compliance_matrix}
    s = ReportScore(rules_total=len(gold.rules), status=report.run.status)
    for rid, g in gold.rules.items():
        r = got.get(rid)
        ok = r is not None and r.verdict == g.verdict and set(g.reason_codes) <= set(r.reason_codes)
        if ok and g.absence and g.verdict == "fail":
            ok = r is not None and r.absence is not None  # a confirmed absence must carry its evidence
        if ok:
            s.rules_right.append(rid)
            continue
        want = g.verdict + (f" {g.reason_codes}" if g.reason_codes else "")
        have = f"{r.verdict} {r.reason_codes}" if r else "nothing"
        s.rules_wrong.append(f"{rid}: expected {want}, got {have}")
    s.unsafe = [
        rid
        for rid, g in gold.rules.items()
        if g.verdict != "pass" and rid in got and got[rid].verdict == "pass"
    ]
    flagged = {rid for rid, g in gold.rules.items() if g.verdict != "pass"}
    s.escalations = len(report.escalations)
    s.false_escalations = [
        f"{e.reason_code}:{e.target_ref}"
        for e in report.escalations
        if e.target_ref not in flagged and e.reason_code != "AGENT_FAILURE"
    ]
    s.recommendation = report.executive_summary.recommendation if report.executive_summary else None
    s.recommendation_expected = gold.recommendation
    s.evidence_replies = sum(1 for m in report.agent_messages if m.kind == "EvidenceReply")
    s.retries = sum(1 for m in report.agent_messages if m.kind == "RetryRequest")
    s.terms = score_terms(gold, report.extracted_terms)
    return s
