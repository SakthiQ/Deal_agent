"""A5 Risk and Summary. Code makes every risk it can and every number; the model adds what rules miss.

Risks from failed rules and information gaps are built by code with scores from the policy. The
model may add up to five more, each with a verbatim quote that code re-checks (an unverifiable
risk is dropped). The model's recommendation is capped by code (PDR section 10.4).
"""

from __future__ import annotations

import json
import re
from typing import Literal

from pydantic import BaseModel, Field

from agents.prompts import load_prompt
from backend.domain.models import (
    MIN_QUOTE_CHARS,
    SEVERITY_SCORE,
    Chunk,
    Evidence,
    ExecutiveSummary,
    ExtractedTerm,
    FollowUp,
    Gap,
    Policy,
    Recommendation,
    RiskItem,
    RuleResult,
)
from backend.domain.normalize import normalize_text_for_match
from backend.infrastructure.llm import StructuredLLM

_CATEGORY = {"collateral": "financial", "financial": "financial", "legal": "legal",
             "operational": "operational", "compliance": "compliance"}  # fmt: skip
_RANK: dict[str, int] = {
    "approve": 3,
    "approve_with_conditions": 2,
    "insufficient_information": 1,
    "decline": 0,
}


class ModelRisk(BaseModel):
    title: str
    category: Literal["financial", "legal", "operational", "compliance"]
    description: str
    severity: int = Field(ge=1, le=5)
    likelihood: int = Field(ge=1, le=5)
    chunk_id: str
    quote: str
    mitigation: str = ""


class ModelFollowUp(BaseModel):
    action: str
    owner_role: str


class SummaryOutput(BaseModel):
    risks: list[ModelRisk] = []
    narrative: str
    recommendation: Recommendation
    follow_ups: list[ModelFollowUp] = []


def find_gaps(terms: list[ExtractedTerm], policy: Policy) -> list[Gap]:
    """Missing, ambiguous or conflicting terms. No agent is no gap; no guarantor is one for an SPV."""
    by_key = {t.key: t for t in terms}
    spv = by_key.get("borrower_type") is not None and by_key["borrower_type"].normalized_value == "spv"
    out: list[Gap] = []
    for t in terms:
        if t.status == "found":
            continue
        if t.key == "agent" or (t.key == "guarantor" and not spv):
            continue
        out.append(
            Gap(
                gap_id=f"GAP-{len(out) + 1:02d}",
                kind=t.status,  # type: ignore[arg-type]
                term_id=t.term_id,
                description=f"{t.name} is {t.status}" + (f" ({t.value_text})" if t.value_text else ""),
                evidence=t.evidence,
            )
        )
    return out


def code_risks(policy: Policy, results: list[RuleResult]) -> list[RiskItem]:
    """Failed rules become risks at the policy's severity and likelihood. Reviews that lack a required
    value become information risks at likelihood 3 (PDR section 10.2)."""
    rules = {r.id: r for r in policy.rules}
    out: list[RiskItem] = []
    for res in results:
        rule = rules[res.rule_id]
        if res.verdict == "fail":
            out.append(
                RiskItem(
                    risk_id=f"R-{len(out) + 1:02d}", title=f"{rule.id}: {rule.title}",
                    category=_CATEGORY[rule.category],  # type: ignore[arg-type]
                    description=res.rationale, severity=SEVERITY_SCORE[rule.severity_if_fail],
                    likelihood=rule.likelihood_if_fail, source="rule_fail", related_rules=[rule.id],
                    evidence=res.evidence, mitigation="Renegotiate or obtain the protection.",
                    owner_role="Credit officer",
                )
            )  # fmt: skip
        elif res.verdict == "needs_human_review" and "MISSING_REQUIRED" in res.reason_codes:
            out.append(
                RiskItem(
                    risk_id=f"R-{len(out) + 1:02d}", title=f"{rule.id}: information missing for {rule.title}",
                    category=_CATEGORY[rule.category],  # type: ignore[arg-type]
                    description=res.rationale, severity=SEVERITY_SCORE[rule.severity_if_fail], likelihood=3,
                    source="information_gap", related_rules=[rule.id], evidence=res.evidence,
                    mitigation="Obtain the missing information and re-run the check.",
                    owner_role="Deal analyst",
                )
            )  # fmt: skip
    return out


def cap_recommendation(
    policy: Policy, results: list[RuleResult], risks: list[RiskItem]
) -> tuple[Recommendation, str]:
    """The best recommendation policy allows, and why (first matching row of the table)."""
    rules = {r.id: r for r in policy.rules}
    if any(r.priority == "Critical" and r.source == "rule_fail" for r in risks):
        return "decline", "a failed rule produced a Critical risk"
    for res in results:
        sev = rules[res.rule_id].severity_if_fail
        if res.verdict == "needs_human_review" and sev in ("high", "critical"):
            if "MISSING_REQUIRED" in res.reason_codes:
                return (
                    "insufficient_information",
                    f"{res.rule_id} needs a required value that is still missing",
                )
            if "AGENT_FAILURE" in res.reason_codes:
                return "insufficient_information", f"{res.rule_id} could not be checked"
    if any(r.priority in ("High", "Critical") for r in risks) or any(r.verdict == "fail" for r in results):
        return "approve_with_conditions", "a rule failed or a High or Critical risk exists"
    waiting = [r.rule_id for r in results if r.verdict == "needs_human_review"]
    if waiting:
        return "approve_with_conditions", f"{', '.join(waiting)} still needs a person's decision"
    return "approve", "no failed rules, no High risks and nothing waiting for a person"


_FIGURE = re.compile(
    r"\$\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?(?=\s*(?:%|x\b|percent|days?\b|months?\b|years?\b))"
)


def unsupported_figures(narrative: str, source: str) -> list[str]:
    """Amounts, rates and periods in the narrative that appear nowhere in the data the model was given."""

    def number(text: str) -> float:
        return float(re.sub(r"[^\d.]", "", text).rstrip(".") or 0)

    known = {number(m) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", source)}
    return list(dict.fromkeys(m[0] for m in _FIGURE.finditer(narrative) if number(m[0]) not in known))


def _top(risks: list[RiskItem]) -> list[str]:
    ranked = sorted(risks, key=lambda r: -r.score)[:5]
    return [f"{r.risk_id} {r.title} ({r.priority}, {r.score})" for r in ranked]


def summary_without_model(
    policy: Policy, results: list[RuleResult], risks: list[RiskItem]
) -> ExecutiveSummary:
    """The summary code can stand behind when the model call failed. It never recommends a clean approval."""
    best, why = cap_recommendation(policy, results, risks)
    if best == "approve":
        best, why = "approve_with_conditions", "the summary step failed, so a person must confirm"
    t = tally(results)
    return ExecutiveSummary(
        recommendation=best,
        recommendation_capped=True,
        cap_reason=why,
        narrative=(
            "The model-written summary is not available for this run. By the rule results alone: "
            f"{t['pass']} passed, {t['fail']} failed and {t['needs_human_review']} need a person. "
            f"Reason: {why}."
        ),
        compliance_tally=t,
        top_risks=_top(risks),
    )


def tally(results: list[RuleResult]) -> dict[str, int]:
    return {v: sum(1 for r in results if r.verdict == v) for v in ("pass", "fail", "needs_human_review")}


class RiskSummaryAgent:
    def __init__(self, llm: StructuredLLM, chunks: list[Chunk]) -> None:
        self.llm = llm
        self.by_id = {c.chunk_id: c for c in chunks}
        self.norm = {c.chunk_id: normalize_text_for_match(c.text) for c in chunks}

    def run(
        self, policy: Policy, terms: list[ExtractedTerm], results: list[RuleResult], gaps: list[Gap]
    ) -> tuple[list[RiskItem], ExecutiveSummary]:
        risks = code_risks(policy, results)
        _, template = load_prompt("risk_summary")
        compact_terms = [
            {"term": t.term_id, "status": t.status, "value": t.value_text,
             "evidence": [{"chunk_id": e.chunk_id, "quote": e.quote} for e in t.evidence[:2]]}
            for t in terms if t.status != "missing"
        ]  # fmt: skip
        rule_view = [
            {"rule": r.rule_id, "verdict": r.verdict, "why": r.rationale, "reasons": r.reason_codes}
            for r in results
        ]
        prompt = (
            template.replace("{{terms}}", json.dumps(compact_terms))
            .replace("{{rule_results}}", json.dumps(rule_view))
            .replace("{{gaps}}", json.dumps([g.description for g in gaps]))
            .replace("{{rule_risks}}", json.dumps([r.title for r in risks]))
        )
        out = self.llm.invoke(prompt, SummaryOutput, purpose="risk_summary")
        for mr in out.risks[:5]:
            quote = normalize_text_for_match(mr.quote)
            if len(quote) < MIN_QUOTE_CHARS or quote not in self.norm.get(mr.chunk_id, ""):
                continue  # not grounded: dropped, never shown
            c = self.by_id[mr.chunk_id]
            risks.append(
                RiskItem(
                    risk_id=f"R-{len(risks) + 1:02d}", title=mr.title, category=mr.category,
                    description=mr.description, severity=mr.severity, likelihood=mr.likelihood,
                    source="model_identified", mitigation=mr.mitigation, owner_role="Credit officer",
                    evidence=[Evidence(chunk_id=mr.chunk_id, page=c.page, section=c.section, clause=c.clause,
                                       quote=mr.quote[:300], verified=True)],
                )
            )  # fmt: skip
        cap, why = cap_recommendation(policy, results, risks)
        capped = _RANK[out.recommendation] > _RANK[cap]
        ground = any(r.priority == "Critical" and r.source != "information_gap" for r in risks)
        if out.recommendation == "decline" and cap == "insufficient_information" and not ground:
            # what is not known yet is no ground to decline; a Critical problem that was found is
            capped, why = True, f"no Critical problem was found to decline on, and {why}"
        summary = ExecutiveSummary(
            recommendation=cap if capped else out.recommendation,
            model_recommendation=out.recommendation,
            recommendation_capped=capped,
            cap_reason=why if capped else None,
            narrative=out.narrative,
            compliance_tally=tally(results),
            top_risks=_top(risks),
            unsupported_figures=unsupported_figures(out.narrative, prompt),
            follow_ups=[FollowUp(n=i, action=f.action, owner_role=f.owner_role)
                        for i, f in enumerate(out.follow_ups, start=1)],
        )  # fmt: skip
        return risks, summary
