"""The LangGraph orchestrator: loops, node guard, failure injection, audit log, checkpoint resume.

A scripted model stands in for Gemini, so these run offline and free. It finds no terms, so every
required clause is missing: that is enough to drive the evidence round and the absence logic.
"""

import json
from pathlib import Path

import pytest

from agents.compliance import JudgeOutput
from agents.ingestion import ingest
from agents.risk_summary import SummaryOutput
from backend.config import DEFAULT_POLICY
from backend.domain.extraction_io import (
    EvidenceBatch,
    ExtractionOutput,
    ModelEvidence,
    ModelTerm,
    RuleEvidence,
)
from backend.domain.models import InputsMeta
from backend.domain.policy import load_policy
from backend.infrastructure.llm import UsageMeter
from backend.orchestration.audit import AuditLog
from backend.orchestration.graph import Context, open_saver, run_graph

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
HP = SAMPLES / "edge_harborpoint" / "deal.pdf"
POLICY = load_policy(DEFAULT_POLICY)


class Crash(BaseException):
    """A killed process: BaseException, so the node guard (which catches Exception) lets it through."""


class Scripted:
    def __init__(self, bad_margin=False, crash_on=None):
        self.calls, self.bad_margin, self.crash_on = [], bad_margin, crash_on
        self.model = "scripted"

    def invoke(self, prompt, schema, *, purpose):
        self.calls.append(purpose)
        if self.crash_on == purpose:
            self.crash_on = None
            raise Crash(purpose)
        if schema is ExtractionOutput:
            terms = []
            if self.bad_margin and purpose in ("extract.G3", "extract.retry"):
                terms = [ModelTerm(key="margin", status="found", value_text="2.75%",
                                   evidence=[ModelEvidence(chunk_id="p01-para01", quote="words that are nowhere in the deal")])]  # fmt: skip
            return ExtractionOutput(terms=terms)
        if schema is EvidenceBatch:
            return EvidenceBatch(answers=[RuleEvidence(rule_id=r.id, result="absent", sections_searched=["all"])
                                          for r in POLICY.rules if f"- {r.id}:" in prompt])  # fmt: skip
        if schema is SummaryOutput:
            return SummaryOutput(narrative="n", recommendation="decline")
        if schema is JudgeOutput:
            return JudgeOutput(answer="unclear", cited_quotes=[], rationale="x")
        raise AssertionError(schema)


def make_ctx(tmp_path, llm, fail=None, run_id="r1"):
    meter = UsageMeter()
    return Context(llm=llm, policy=POLICY, run_id=run_id, meter=meter, out_dir=tmp_path, fail_inject=fail,
                   audit=AuditLog(tmp_path / "audit_log.jsonl", meter))  # fmt: skip


def inputs(path=HP):
    return InputsMeta(file=str(path), sha256="abc123", policy_file="p.yaml", policy_version="1")


def run(tmp_path, llm, fail=None, resume=False, doc=HP):
    with open_saver(tmp_path / "checkpoints.sqlite") as saver:
        return run_graph(make_ctx(tmp_path, llm, fail), None if resume else inputs(doc), saver, resume)


def audit_lines(tmp_path):
    return [json.loads(x) for x in (tmp_path / "audit_log.jsonl").read_text().splitlines()]


def test_a_run_goes_through_every_node_and_the_evidence_round_runs_once(tmp_path) -> None:
    rep = run(tmp_path, Scripted())
    assert rep.run.status == "complete" and not rep.errors
    trace = [a["node"] + ":" + a["mode"] for a in audit_lines(tmp_path)]
    assert trace[:5] == ["ingestion:ingest", "extraction:full", "verification:pass1",
                         "compliance:request_evidence", "extraction:evidence"]  # fmt: skip
    assert trace[-4:] == ["compliance:evaluate", "risk_summary:", "escalation:", "assembly:"]
    kinds = [m.kind for m in rep.agent_messages]
    assert kinds.count("EvidenceRequest") == kinds.count("EvidenceReply") > 0
    assert (tmp_path / "report.json").exists()
    assert {r.rule_id for r in rep.compliance_matrix} == {r.id for r in POLICY.rules}


def test_audit_log_has_one_line_per_node_run_with_timing_and_status(tmp_path) -> None:
    run(tmp_path, Scripted())
    lines = audit_lines(tmp_path)
    assert all({"node", "mode", "status", "seconds", "llm_calls", "input_tokens"} <= set(x) for x in lines)
    assert all(x["status"] == "ok" for x in lines)


def test_a_term_that_never_verifies_is_retried_twice_and_then_kept_unverified(tmp_path) -> None:
    llm = Scripted(bad_margin=True)
    rep = run(tmp_path, llm)
    assert llm.calls.count("extract.retry") == 2  # budget of two, shared with the evidence round
    margin = next(t for t in rep.extracted_terms if t.key == "margin")
    assert any(not e.verified for e in margin.evidence)
    assert rep.run.status == "complete"
    assert any(e.target_ref == "G3.margin" for e in rep.escalations)


def test_injected_compliance_failure_gives_a_partial_report_not_a_crash(tmp_path) -> None:
    rep = run(tmp_path, Scripted(), fail="compliance")
    assert rep.run.status == "partial"
    assert [e.node for e in rep.errors] == ["compliance"]
    assert all(
        r.verdict == "needs_human_review" and r.reason_codes == ["AGENT_FAILURE"]
        for r in rep.compliance_matrix
    )
    assert any(e.reason_code == "AGENT_FAILURE" and e.tier == 1 for e in rep.escalations)
    assert rep.escalations[0].tier == 1 and rep.executive_summary is not None  # downstream steps still ran
    assert any(a["status"] == "error" and a["node"] == "compliance" for a in audit_lines(tmp_path))


def test_injected_extraction_failure_stops_the_loops_and_degrades_everything_to_review(tmp_path) -> None:
    llm = Scripted()
    rep = run(tmp_path, llm, fail="extraction")
    assert rep.run.status == "partial" and rep.extracted_terms == []
    assert all(r.verdict == "needs_human_review" for r in rep.compliance_matrix)
    assert not any(c.startswith("extract.") for c in llm.calls)


def test_injected_risk_summary_failure_falls_back_to_a_summary_built_by_code(tmp_path) -> None:
    rep = run(tmp_path, Scripted(), fail="risk_summary")
    assert rep.run.status == "partial"
    s = rep.executive_summary
    assert s is not None and s.model_recommendation is None and s.recommendation != "approve"
    assert rep.escalations and rep.compliance_matrix


def test_a_scanned_or_empty_document_fails_fast_with_no_model_calls(tmp_path) -> None:
    bad = tmp_path / "scan.md"
    bad.write_text("too short")
    llm = Scripted()
    rep = run(tmp_path, llm, doc=bad)
    assert rep.run.status == "failed" and llm.calls == []
    assert rep.errors[0].node == "ingestion"


def test_a_killed_run_resumes_from_the_checkpoint_without_repeating_work(tmp_path) -> None:
    first = Scripted(crash_on="extract.evidence")
    with pytest.raises(Crash):
        run(tmp_path, first)
    assert any(c.startswith("extract.G") for c in first.calls)
    second = Scripted()
    rep = run(tmp_path, second, resume=True)
    assert rep.run.status == "complete"
    assert not any(c.startswith("extract.G") for c in second.calls)  # the full pass was not repeated
    ids = [m.msg_id for m in rep.agent_messages]
    assert len(ids) == len(set(ids))
    kinds = [m.kind for m in rep.agent_messages]
    assert kinds.count("EvidenceRequest") == kinds.count("EvidenceReply")


def test_every_node_name_is_a_valid_fail_inject_target() -> None:
    from backend.orchestration.graph import NODES

    assert set(NODES) == {"ingestion", "extraction", "verification", "compliance", "risk_summary",
                          "escalation", "assembly"}  # fmt: skip
    assert ingest(HP).chunks  # the fixture document parses


def test_score_report_counts_right_rules_and_false_escalations(tmp_path) -> None:
    from backend.domain.models import GoldCase
    from backend.evaluation import score_report

    rep = run(tmp_path, Scripted())
    gold = GoldCase.model_validate(
        json.loads((SAMPLES / "edge_harborpoint" / "expected.json").read_text("utf-8"))
    )
    sc = score_report(rep, gold)
    assert sc.rules_total == 12 and len(sc.rules_right) + len(sc.rules_wrong) == 12
    # the scripted model finds nothing and still says decline: code does not let that stand
    assert sc.recommendation == "insufficient_information" and not sc.recommendation_ok
    assert sc.status == "complete" and sc.evidence_replies > 0


def test_the_first_extraction_ends_with_one_recovery_call_for_needed_terms_left_missing(tmp_path) -> None:
    llm = Scripted()
    run(tmp_path, llm)
    assert llm.calls.count("extract.recover") == 1  # one call, not one per term or per group
    assert llm.calls.index("extract.recover") > llm.calls.index("extract.G6")  # after the full pass


def test_a_resumed_run_keeps_the_rule_set_it_started_with(tmp_path, monkeypatch) -> None:
    import backend.orchestration.service as service
    from backend.config import Settings

    text = DEFAULT_POLICY.read_text("utf-8").replace('version: "1.0"', 'version: "7.7"')
    mine = tmp_path / "mine.yaml"
    mine.write_text(text, encoding="utf-8")
    llm = Scripted(crash_on="extract.evidence")
    monkeypatch.setattr(service, "make_llm", lambda settings, meter: llm)
    with pytest.raises(Crash):
        service.review_file(HP, tmp_path / "run", "r1", Settings(_env_file=None), mine)
    report = service.review_file(None, tmp_path / "run", "r1", Settings(_env_file=None))  # no rules named
    assert report.run.rule_set["version"] == "7.7" and report.run.status == "complete"
