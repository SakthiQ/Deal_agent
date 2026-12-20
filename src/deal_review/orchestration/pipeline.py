"""The whole review, step by step: A1 -> A2 <-> A3 -> A4 <-> A2 -> A5 -> A6 -> report.

Day 3 runs the agents in plain Python so the loops can be tested and measured. Day 4 puts the same
calls into LangGraph nodes with checkpoints and failure handling.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from deal_review.agents.compliance import (
    ClauseJudge,
    apply_replies,
    evaluate_policy,
    plan_evidence_requests,
)
from deal_review.agents.escalation import build_escalations
from deal_review.agents.extraction import ExtractionAgent
from deal_review.agents.ingestion import ingest
from deal_review.agents.risk_summary import RiskSummaryAgent, find_gaps
from deal_review.domain.models import DocumentInfo, Policy, Report, RunInfo, Usage
from deal_review.infrastructure.llm import StructuredLLM, UsageMeter


def run_review(
    doc_path: Path,
    policy: Policy,
    llm: StructuredLLM,
    meter: UsageMeter | None = None,
    second_read: bool = True,
) -> Report:
    from deal_review.orchestration.extract_verify import extract_and_verify

    doc = ingest(doc_path)
    ev = extract_and_verify(llm, doc.chunks)
    terms, messages = ev.terms, list(ev.messages)

    # the evidence round: one EvidenceRequest per rule that lacks a required term, one reply each
    agent = ExtractionAgent(llm, doc.chunks)
    rules = {r.id: r for r in policy.rules}
    requests = plan_evidence_requests(policy, terms, len(messages) + 1)
    replies = []
    for req in requests:
        rule = rules[req.subject_ref]
        replies.append(agent.answer_evidence(req, rule.title, rule.criteria))
    messages += requests + replies
    terms = apply_replies(terms, replies, doc.chunks)

    judge = ClauseJudge(llm, doc.chunks, second_read)
    results = evaluate_policy(policy, terms, doc.chunks, replies, judge)
    gaps = find_gaps(terms, policy)
    risks, summary = RiskSummaryAgent(llm, doc.chunks).run(policy, terms, results, gaps)
    severity = {r.id: r.severity_if_fail for r in policy.rules}
    escalations = build_escalations(results, risks, terms, severity)

    now = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Report(
        run=RunInfo(
            run_id=f"{now}-{doc.sha256[:6]}",
            status="complete",
            document=DocumentInfo(
                file=str(doc_path.name),
                sha256=doc.sha256,
                pages=doc.pages,
                chunks=len(doc.chunks),
                splitter_coverage=round(doc.coverage, 4),
            ),
            rule_set={"name": policy.rule_set, "version": policy.version},
            models={"main": getattr(llm, "model", "scripted")},
            usage=meter.total if meter else Usage(),
        ),
        deal_snapshot={t.key: t.value_text for t in terms if t.status != "missing" and t.value_text},
        extracted_terms=terms,
        compliance_matrix=results,
        risk_register=risks,
        gaps=gaps,
        executive_summary=summary,
        escalations=escalations,
        agent_messages=messages,
    )
