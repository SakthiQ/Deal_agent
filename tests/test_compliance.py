"""A4, A5 and A6 on hand-built terms and the real chunks (no model needed except the scripted judge)."""

from pathlib import Path

import pytest

from agents.compliance import (
    ClauseJudge,
    JudgeCited,
    JudgeOutput,
    evaluate_policy,
    keyword_scan,
    plan_evidence_requests,
)
from agents.escalation import build_escalations
from agents.ingestion import ingest
from agents.risk_summary import cap_recommendation, code_risks, find_gaps
from backend.config import DEFAULT_POLICY
from backend.domain.models import AgentMessage, ExtractedTerm, ScheduleStep
from backend.domain.policy import load_policy
from backend.domain.taxonomy import TERMS_BY_KEY

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
POLICY = load_policy(DEFAULT_POLICY)


@pytest.fixture(scope="module")
def hp():
    return ingest(SAMPLES / "edge_harborpoint" / "deal.pdf").chunks


@pytest.fixture(scope="module")
def nw():
    return ingest(SAMPLES / "normal_northwind" / "deal.pdf").chunks


def term(
    key,
    value=None,
    text=None,
    status="found",
    verified=True,
    chunk="p01-para01",
    quote="quote text here ok",
    **kw,
):
    spec = TERMS_BY_KEY[key]
    ev = []
    if status != "missing":
        ev = [
            {"chunk_id": chunk, "page": 1, "quote": quote, "verified": verified, "value_in_quote": verified}
        ]
    return ExtractedTerm(
        term_id=spec.term_id, name=key, group=spec.group, status=status, value_text=text,
        normalized_value=value, evidence=ev, **kw,
    )  # fmt: skip


def clause(key, **kw):
    return term(key, value={"present": True, "summary": "x"}, **kw)


def reply(rule_id, result="absent", n=1):
    return AgentMessage(
        msg_id=f"M-{n:02d}-reply", kind="EvidenceReply", sender="extraction", recipient="compliance",
        subject_ref=rule_id, in_reply_to=f"M-{n:02d}", payload={"result": result, "sections_searched": ["1.1 Defined Terms"]},
    )  # fmt: skip


def verdicts(terms, chunks, replies=(), judge=None):
    return {r.rule_id: r for r in evaluate_policy(POLICY, terms, chunks, list(replies), judge)}


def test_threshold_rules_pass_and_fail_on_the_numbers(hp) -> None:
    terms = [
        term("reporting_days_quarterly", 60, "sixty (60) days"),
        term("tenor_months", 108, "nine (9) years"),
        term("min_dscr", 1.25, "1.25:1.00"),
        term("max_leverage_ratio", 3.5, "3.50:1.00", schedule=[
            ScheduleStep(value_text="3.50:1.00", normalized_value=3.5, applies="until 2028", verified=True),
            ScheduleStep(value_text="4.50:1.00", normalized_value=4.5, applies="after 2028", verified=True)]),
    ]  # fmt: skip
    r = verdicts(terms, hp)
    assert r["CR-08"].verdict == "fail" and "60" in r["CR-08"].rationale
    assert r["CR-04"].verdict == "fail"
    assert r["CR-03"].verdict == "pass"  # exactly at the limit
    assert r["CR-02"].verdict == "fail"  # every schedule step must comply: 4.5 > 4.0


def test_conflict_and_unverified_go_to_review_never_to_pass_or_fail(hp) -> None:
    terms = [
        term("benchmark", text="Term SOFR"),
        term("margin", status="conflicting", chunk="p06-s3.1-c(a)"),
        term("min_dscr", 1.25, "1.25:1.00", verified=False),
        term("max_leverage_ratio", 3.5, "3.5x", chunk="p01-para01").model_copy(
            update={"evidence": [term("max_leverage_ratio", 3.5, "x").evidence[0].model_copy(update={"found_in_chunk": "p02-s1.1-p01", "verified": False})]}
        ),
    ]  # fmt: skip
    r = verdicts(terms, hp)
    assert r["CR-05"].reason_codes == ["CONFLICT"]
    assert r["CR-03"].reason_codes == ["UNVERIFIED_EVIDENCE"]
    assert r["CR-02"].reason_codes == ["CITATION_MISMATCH"]
    assert all(r[k].verdict == "needs_human_review" for k in ("CR-05", "CR-03", "CR-02"))


def test_missing_threshold_value_needs_review_after_the_evidence_round(hp) -> None:
    terms = [
        term("loan_amount", {"amount": 12e6, "currency": "USD"}, "$12,000,000"),
        term("collateral_value", status="missing"),
    ]
    reqs = plan_evidence_requests(POLICY, terms, 1)
    assert [m.subject_ref for m in reqs if m.subject_ref == "CR-01"] == ["CR-01"]
    assert next(m for m in reqs if m.subject_ref == "CR-01").payload["need"] == ["collateral_value"]
    r = verdicts(terms, hp, [reply("CR-01")])
    assert r["CR-01"].verdict == "needs_human_review" and r["CR-01"].reason_codes == ["MISSING_REQUIRED"]


def test_confirmed_absence_fails_with_evidence_of_absence(hp) -> None:
    terms = [
        term("borrower_type", "spv", "special purpose entity"),
        term("guarantor", status="missing"),
        term("cross_default", status="missing"),
        term("governing_law", status="missing"),
    ]
    r = verdicts(terms, hp, [reply("CR-11"), reply("CR-07"), reply("CR-09")])
    for rid in ("CR-11", "CR-07", "CR-09"):
        assert r[rid].verdict == "fail" and r[rid].absence is not None
        assert r[rid].absence.chunks_scanned == len(hp) and r[rid].absence.keywords_scanned
    assert not keyword_scan(POLICY.rules[10], hp)  # the guarantor keywords appear nowhere in Harbor Point


def test_absence_is_unconfirmed_when_the_keyword_scan_disagrees(nw) -> None:
    terms = [term("governing_law", status="missing")]
    r = verdicts(terms, nw, [reply("CR-09")])  # Northwind does contain "governed by"/"Governing Law"
    assert r["CR-09"].verdict == "needs_human_review" and r["CR-09"].reason_codes == ["ABSENCE_UNCONFIRMED"]


def test_without_a_reply_a_missing_clause_is_not_called_absent(hp) -> None:
    r = verdicts([term("cross_default", status="missing")], hp)
    assert r["CR-07"].verdict == "needs_human_review"


def test_a_found_clause_with_unverified_quote_is_never_failed_as_absent(hp) -> None:
    r = verdicts([clause("cross_default", verified=False)], hp)
    assert r["CR-07"].verdict == "needs_human_review" and r["CR-07"].reason_codes == ["UNVERIFIED_EVIDENCE"]


def test_spv_rule_is_not_applicable_to_an_operating_company(nw) -> None:
    terms = [
        term("borrower_type", "operating_company", "operating company"),
        term("guarantor", status="missing"),
    ]
    assert plan_evidence_requests(POLICY, terms, 1) == [] or all(
        m.subject_ref != "CR-11" for m in plan_evidence_requests(POLICY, terms, 1)
    )
    r = verdicts(terms, nw)
    assert r["CR-11"].verdict == "pass" and "Not applicable" in r["CR-11"].rationale


def test_deterministic_presence_passes_when_verified_and_on_topic(nw) -> None:
    law = term("governing_law", text="New York", value="New York", chunk="p17-s10.3-p01")
    court = term("jurisdiction", text="courts", value="courts", chunk="p17-s10.4-p01")
    assert verdicts([law, court], nw)["CR-09"].verdict == "pass"


class Scripted:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def invoke(self, prompt, schema, *, purpose):
        self.calls.append(purpose)
        return self.answers.pop(0)


def cited(nw):
    c = next(c for c in nw if c.chunk_id == "p15-s9.1-c(f)")
    return JudgeCited(chunk_id=c.chunk_id, quote=c.text[:60])


def test_judge_gates(nw) -> None:
    cd = clause(
        "cross_default",
        chunk="p15-s9.1-c(f)",
        quote=next(c for c in nw if c.chunk_id == "p15-s9.1-c(f)").text[:60],
    )
    rule = next(r for r in POLICY.rules if r.id == "CR-07")

    def run(*answers):
        llm = Scripted(*answers)
        res = evaluate_policy(POLICY, [cd], nw, [], ClauseJudge(llm, nw))
        return next(r for r in res if r.rule_id == "CR-07"), llm

    ok = lambda a: JudgeOutput(answer=a, cited_quotes=[cited(nw)], rationale="because")  # noqa: E731
    r, llm = run(ok("meets"), ok("meets"))
    assert r.verdict == "pass" and llm.calls == ["compliance.judge", "compliance.second_read"]
    r, _ = run(ok("does_not_meet"), ok("does_not_meet"))
    assert r.verdict == "fail"
    r, _ = run(ok("meets"), ok("does_not_meet"))
    assert (
        r.verdict == "needs_human_review"
        and r.gates_failed == ["second_read_disagreed"]
        and r.reason_codes == ["LOW_CONFIDENCE"]
    )
    r, llm = run(ok("unclear"))
    assert r.gates_failed == ["answered_unclear"] and len(llm.calls) == 1
    bad = JudgeOutput(
        answer="meets", cited_quotes=[JudgeCited(chunk_id="p15-s9.1-c(f)", quote="words not in the clause")]
    )
    r, _ = run(bad)
    assert r.gates_failed == ["citation_unverified"]
    assert rule.id == "CR-07"


def test_recommendation_cap_and_risks(hp) -> None:
    terms = [
        term("borrower_type", "spv", "special purpose entity"), term("guarantor", status="missing"),
        term("loan_amount", {"amount": 12e6, "currency": "USD"}, "$12,000,000"), term("collateral_value", status="missing"),
    ]  # fmt: skip
    results = verdicts(terms, hp, [reply("CR-11"), reply("CR-01")]).values()
    results = list(results)
    risks = code_risks(POLICY, results)
    crit = next(r for r in risks if "CR-11" in r.related_rules)
    assert (crit.score, crit.priority) == (20, "Critical")
    info = next(r for r in risks if "CR-01" in r.related_rules)
    assert info.source == "information_gap" and info.likelihood == 3
    cap, why = cap_recommendation(POLICY, results, risks)
    assert cap == "decline" and "Critical" in why
    gaps = find_gaps(terms, POLICY)
    assert {g.term_id for g in gaps} == {"G1.guarantor", "G5.collateral_value"}


def test_no_agent_is_not_a_gap_and_a_clean_deal_may_be_approved() -> None:
    gaps = find_gaps([term("agent", status="missing"), term("guarantor", status="missing"),
                      term("borrower_type", "operating_company", "operating company")], POLICY)  # fmt: skip
    assert gaps == []
    results = []
    assert cap_recommendation(POLICY, results, [])[0] == "approve"


def test_escalation_queue_is_sorted_by_tier_then_score(hp) -> None:
    terms = [
        term("borrower_type", "spv", "special purpose entity"), term("guarantor", status="missing"),
        term("benchmark", text="Term SOFR"), term("margin", status="conflicting"),
        term("loan_amount", {"amount": 12e6, "currency": "USD"}, "$12,000,000"), term("collateral_value", status="missing"),
    ]  # fmt: skip
    results = list(verdicts(terms, hp, [reply("CR-11"), reply("CR-01")]).values())
    risks = code_risks(POLICY, results)
    sev = {r.id: r.severity_if_fail for r in POLICY.rules}
    esc = build_escalations(results, risks, terms, sev)
    tiers = [e.tier for e in esc]
    assert tiers == sorted(tiers)
    codes = {(e.reason_code, e.target_ref) for e in esc}
    assert (
        ("HIGH_RISK", "CR-11") in codes
        and ("CONFLICT", "CR-05") in codes
        and ("MISSING_REQUIRED", "CR-01") in codes
    )
    assert esc[0].reason_code == "HIGH_RISK"


def test_judge_sees_the_section_lead_in_of_a_lettered_clause(nw) -> None:
    judge = ClauseJudge(Scripted(), nw)
    rule = next(r for r in POLICY.rules if r.id == "CR-10")
    ctx = judge._context(rule, "p15-s9.1-c(h)")
    assert (
        "Change of Control" in ctx
        and "section lead-in [[p15-s9.1-p01]]: Section 9.1 Events of Default" in ctx
    )
    assert "section lead-in" not in judge._context(rule, "p15-s9.1-p01")  # the lead-in itself needs none


def test_judge_is_shown_the_clause_about_the_topic_when_the_cited_one_is_a_neighbour(nw) -> None:
    from agents.compliance import _on_topic_evidence

    rule = next(r for r in POLICY.rules if r.id == "CR-10")  # change of control
    wrong = next(c for c in nw if c.chunk_id == "p15-s9.1-c(f)")  # cross-default text
    cited = [
        term(
            "change_of_control", clause_summary := None, chunk=wrong.chunk_id, quote=wrong.text[:60]
        ).evidence[0]
    ]
    assert clause_summary is None
    shown = _on_topic_evidence(rule, cited, nw)
    ids = [e.chunk_id for e in shown]
    assert ids[0] == wrong.chunk_id and len(ids) > 1  # the cited clause stays; the on-topic one is added
    topic = next(c for c in nw if c.chunk_id == ids[1])
    assert "change of control" in topic.text.lower()
    # a cited clause that does mention the topic is left alone
    own = [shown[1].model_copy(update={"quote": topic.text[:60]})]
    assert _on_topic_evidence(rule, own, nw) == own
    # nothing in the deal mentions the topic: unchanged, so absence logic elsewhere decides
    assert _on_topic_evidence(rule, cited, [wrong]) == cited


def test_a_correct_cited_clause_is_never_dropped_for_keyword_matches() -> None:
    """Regression from the SEC EDGAR case: the cross-default clause says "any Indebtedness of Borrower",
    not "other indebtedness", so it was swapped for an unrelated covenant and CR-07 failed."""
    from agents.compliance import _on_topic_evidence

    chunks = ingest(Path(__file__).resolve().parents[1] / "samples" / "public_edgar" / "deal.pdf").chunks
    rule = next(r for r in POLICY.rules if r.id == "CR-07")
    cited_chunk = next(
        c for c in chunks if c.chunk_id == "p25-art7-p15"
    )  # Section 7.1(f), a real cross-default
    cited = [term("cross_default", None, chunk=cited_chunk.chunk_id, quote=cited_chunk.text[:80]).evidence[0]]
    shown = _on_topic_evidence(rule, cited, chunks)
    assert shown[0].chunk_id == cited_chunk.chunk_id  # still shown, and shown first
    assert len({e.chunk_id for e in shown}) == len(shown) and len(shown) <= 4  # no duplicates, bounded
