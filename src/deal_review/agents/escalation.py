"""A6 Escalation: the human-review queue, built by code from reason codes (PDR section 10.3)."""

from __future__ import annotations

from collections.abc import Mapping

from deal_review.domain.models import (
    REASON_TIER,
    Escalation,
    ExtractedTerm,
    ReasonCode,
    RiskItem,
    RuleResult,
)


def build_escalations(
    results: list[RuleResult],
    risks: list[RiskItem],
    terms: list[ExtractedTerm],
    rule_severity: Mapping[str, str],
) -> list[Escalation]:
    """One escalation per (reason, target), sorted by tier then risk score."""
    found: list[tuple[ReasonCode, str, str, list]] = []  # (code, target, summary, evidence)
    for res in results:
        for code in res.reason_codes:
            found.append((code, res.rule_id, res.rationale, res.evidence))
        if res.verdict == "fail" and rule_severity.get(res.rule_id) in ("high", "critical"):
            found.append(("HIGH_RISK", res.rule_id, res.rationale, res.evidence))
    for r in risks:
        if r.priority == "Critical" and not any(
            c == "HIGH_RISK" and t in r.related_rules for c, t, *_ in found
        ):
            found.append(("HIGH_RISK", r.risk_id, f"Critical risk: {r.title}", r.evidence))
    reviewed = {t for c, t, *_ in found if c in ("UNVERIFIED_EVIDENCE", "CITATION_MISMATCH")}
    for t in terms:
        if t.status != "missing" and any(not e.verified for e in t.evidence) and t.term_id not in reviewed:
            found.append(
                ("UNVERIFIED_EVIDENCE", t.term_id, f"Quote for {t.name} did not verify.", t.evidence)
            )
    score_by_ref = {ref: r.score for r in risks for ref in [r.risk_id, *r.related_rules]}
    seen: set[tuple[str, str]] = set()
    out: list[Escalation] = []
    for code, target, summary, ev in sorted(
        found, key=lambda f: (REASON_TIER[f[0]], -score_by_ref.get(f[1], 0), f[1])
    ):
        if (code, target) in seen:
            continue
        seen.add((code, target))
        out.append(
            Escalation(
                escalation_id=f"E-{len(out) + 1:02d}", tier=REASON_TIER[code], reason_code=code,
                target_ref=target, summary=summary, evidence=ev,
            )
        )  # fmt: skip
    return out
