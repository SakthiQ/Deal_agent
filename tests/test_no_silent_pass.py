"""The central promise: doubt goes to a person, never to a silent pass.

Each case is one problem planted in an otherwise clean deal, run through the whole graph. They come from
an adversarial review that got every one of them to pass or fail wrongly.
"""

from __future__ import annotations

from collections import Counter

import pytest
import yaml
from docx import Document

from agents.compliance import keyword_scan
from agents.ingestion import ingest
from backend.config import DEFAULT_POLICY
from backend.domain.models import Chunk, Policy
from backend.domain.policy import check_policy, load_policy
from tests.scripted_deal import SECTIONS, ModelRisk, ModelStep, RuleEvidence, found, missing, review

SPV = {"1.1": SECTIONS["1.1"].replace("an operating company", "a special purpose entity")}
SPV_SAID = {"borrower_type": ("1.1", "a special purpose entity")}


def swap(section: str, old: str, new: str) -> dict[str, str]:
    assert old in SECTIONS[section]
    return {section: SECTIONS[section].replace(old, new)}


def test_the_clean_deal_passes_every_rule(tmp_path) -> None:
    r = review(tmp_path)
    assert {x.verdict for x in r.report.compliance_matrix} == {"pass"}
    assert r.recommendation == "approve" and not r.report.escalations


# ---- a value the document does not state


@pytest.mark.parametrize(
    ("rule", "term", "section", "written", "claimed"),
    [
        ("CR-08", "reporting_days_quarterly", "4.3", ("thirty (30)", "ninety (90)"), "thirty (30) days"),
        ("CR-02", "max_leverage_ratio", "4.1", ("3.50 to", "6.50 to"), "3.50 to 1.00"),
        ("CR-03", "min_dscr", "4.2", ("1.30 to", "0.95 to"), "1.30 to 1.00"),
        ("CR-08", "reporting_days_quarterly", "4.3", ("thirty (30)", "sixty (45)"), "sixty (45) days"),
        ("CR-04", "tenor_months", "2.2", ("five (5) years", "15 years"), "5 years"),
    ],
)
def test_a_value_its_quote_contradicts_goes_to_a_person(
    tmp_path, rule, term, section, written, claimed
) -> None:
    r = review(tmp_path, swap(section, *written), {term: (section, claimed)})
    assert r.rule(rule).verdict == "needs_human_review"
    assert r.recommendation != "approve"
    assert r.model.calls.count("extract.retry") == 2  # asked again, twice, before giving up


@pytest.mark.parametrize(
    ("rule", "term", "section", "old", "new"),
    [
        ("CR-04", "tenor_months", "2.2", "five (5) years", "seven and a half years"),
        ("CR-04", "tenor_months", "2.2", "five (5) years", "7\u00bd years"),
        ("CR-08", "reporting_days_quarterly", "4.3", "thirty (30) days", "forty-five Business Days"),
        ("CR-08", "reporting_days_quarterly", "4.3", "thirty (30) days", "forty-five (45) Business Days"),
    ],
)
def test_a_value_code_cannot_read_exactly_goes_to_a_person(tmp_path, rule, term, section, old, new) -> None:
    r = review(tmp_path, swap(section, old, new), {term: (section, new)})
    assert r.rule(rule).verdict == "needs_human_review"


def test_millions_written_as_mm_are_read_as_millions(tmp_path) -> None:
    r = review(tmp_path, swap("2.1", "$10,000,000", "$19.5MM"), {"loan_amount": ("2.1", "$19.5MM")})
    assert r.terms["loan_amount"].normalized_value["amount"] == 19_500_000
    assert r.rule("CR-01").verdict == "fail"  # 97.5% of the collateral


def test_one_retry_that_brings_the_right_value_settles_the_term(tmp_path) -> None:
    right = found("reporting_days_quarterly", "thirty (30) days", "4.3")
    said = {"reporting_days_quarterly": ("4.3", "ninety (90) days")}
    r = review(tmp_path, answers=said, on_retry={"reporting_days_quarterly": right})
    assert r.rule("CR-08").verdict == "pass" and r.model.calls.count("extract.retry") == 1
    [request] = [m for m in r.report.agent_messages if m.kind == "RetryRequest"]
    assert request.subject_ref == "G4.reporting_days_quarterly"  # only the term that failed is asked again


def test_a_clause_quoted_too_briefly_to_mean_anything_goes_to_a_person(tmp_path) -> None:
    said = found("cross_default", None, "7.1")
    said.evidence[0].quote = "of Default"
    assert review(tmp_path, answers={"cross_default": said}).rule("CR-07").verdict == "needs_human_review"


def test_a_clause_described_in_the_models_own_words_is_judged_on_its_quote(tmp_path) -> None:
    said = found("cross_default", "The loan cross-defaults.", ("7.1", "default on other debt"))
    assert review(tmp_path, answers={"cross_default": said}).rule("CR-07").verdict == "pass"


# ---- schedules and conflicts

STEP_UP = swap("4.1", "3.50 to 1.00", "3.75 to 1.00 until June 30, 2027 and 5.50 to 1.00 thereafter")


def test_a_schedule_step_the_document_does_not_state_goes_to_a_person(tmp_path) -> None:
    steps = [
        ModelStep(value_text="3.75 to 1.00", applies="until"),
        ModelStep(value_text="3.50 to 1.00", applies="after"),
    ]
    r = review(
        tmp_path,
        STEP_UP,
        {"max_leverage_ratio": found("max_leverage_ratio", "3.75 to 1.00", "4.1", schedule=steps)},
    )
    assert r.rule("CR-02").verdict == "needs_human_review"


def test_a_step_up_reported_as_one_value_goes_to_a_person(tmp_path) -> None:
    r = review(tmp_path, STEP_UP, {"max_leverage_ratio": ("4.1", "3.75 to 1.00")})
    assert r.rule("CR-02").verdict == "needs_human_review"


def test_a_schedule_the_document_states_is_checked_step_by_step(tmp_path) -> None:
    steps = [
        ModelStep(value_text="3.75 to 1.00", applies="until"),
        ModelStep(value_text="5.50 to 1.00", applies="after"),
    ]
    r = review(
        tmp_path,
        STEP_UP,
        {"max_leverage_ratio": found("max_leverage_ratio", "3.75 to 1.00", "4.1", schedule=steps)},
    )
    assert r.rule("CR-02").verdict == "fail"
    assert all(s.verified for s in r.terms["max_leverage_ratio"].schedule)


SECOND_MARGIN = {"9.1": "Section 9.1 Schedule Pricing. The margin on the Loan is 3.75% per annum."}


def test_two_answers_for_one_term_are_a_conflict(tmp_path) -> None:
    two = [found("margin", "2.75%", "3.1"), found("margin", "3.75%", "9.1")]
    r = review(tmp_path, SECOND_MARGIN, {"margin": two})
    assert r.rule("CR-05").reason_codes == ["CONFLICT"]


def test_a_second_value_the_model_never_mentioned_is_found_by_code(tmp_path) -> None:
    r = review(tmp_path, SECOND_MARGIN)  # the model reports 2.75% and says nothing about section 9.1
    assert r.rule("CR-05").reason_codes == ["CONFLICT"]
    assert any("3.75%" in e.quote and e.located_by_code for e in r.terms["margin"].evidence)


def test_the_same_value_repeated_elsewhere_is_not_a_conflict(tmp_path) -> None:
    again = {
        "9.1": "Section 9.1 Pricing. The margin is two hundred seventy-five basis points (2.75%) per annum."
    }
    assert review(tmp_path, again).rule("CR-05").verdict == "pass"


def test_a_tenor_that_does_not_fit_the_dates_is_a_conflict(tmp_path) -> None:
    text = "Section 1.2 Dates. The Closing Date is January 15, 2025 and the Maturity Date is January 15, {}."
    said = {"effective_date": ("1.2", "January 15, 2025")}
    for year, codes in (("2036", ["CONFLICT"]), ("2030", [])):
        maturity = {"maturity_date": ("1.2", f"January 15, {year}")}
        r = review(tmp_path / year, {"1.2": text.format(year)}, {**said, **maturity})
        assert r.rule("CR-04").reason_codes == codes


def test_a_conflict_between_two_clauses_is_not_turned_into_a_schedule(tmp_path) -> None:
    steps = [ModelStep(value_text="2.75%", applies="body"), ModelStep(value_text="3.75%", applies="schedule")]
    said = found("margin", "2.75%", ("3.1", "2.75%"), ("9.1", "3.75%"), status="conflicting", schedule=steps)
    r = review(tmp_path, SECOND_MARGIN, {"margin": said})
    assert r.rule("CR-05").reason_codes == ["CONFLICT"]


def test_the_same_benchmark_in_longer_words_is_not_a_conflict(tmp_path) -> None:
    longer = {"9.1": "Section 9.1 Benchmark. Term SOFR for an Interest Period of one (1) month."}
    places = [("3.1", "Term SOFR"), ("9.1", "Term SOFR for an Interest Period of one (1) month")]
    r = review(tmp_path, longer, {"benchmark": found("benchmark", None, *places, status="conflicting")})
    assert r.terms["benchmark"].status == "found" and r.terms["benchmark"].value_text == "Term SOFR"
    assert r.rule("CR-05").verdict == "pass"


def test_two_different_benchmarks_are_a_conflict(tmp_path) -> None:
    other = {"9.1": "Section 9.1 Benchmark. The Loan bears interest over the Prime Rate."}
    places = [("3.1", "Term SOFR"), ("9.1", "Prime Rate")]
    r = review(tmp_path, other, {"benchmark": found("benchmark", None, *places)})
    assert r.rule("CR-05").reason_codes == ["CONFLICT"]


def test_a_benchmark_still_to_be_agreed_goes_to_a_person(tmp_path) -> None:
    tbd = "a benchmark rate to be agreed between the parties"
    r = review(tmp_path, swap("3.1", "Term SOFR", tbd), {"benchmark": ("3.1", tbd)})
    assert r.rule("CR-05").verdict == "needs_human_review"


# ---- a rule that switches itself off


@pytest.mark.parametrize(
    "kind",
    [
        "a special-purpose entity formed solely to own the Property",
        "a newly formed bankruptcy-remote entity with no operations",
        "a single asset real estate entity",
    ],
)
def test_every_wording_of_an_spv_needs_a_guarantor(tmp_path, kind) -> None:
    r = review(tmp_path, swap("1.1", "an operating company", kind), {"borrower_type": ("1.1", kind)})
    assert r.terms["borrower_type"].normalized_value == "spv"
    assert r.rule("CR-11").verdict == "fail" and r.recommendation == "decline"


@pytest.mark.parametrize(
    "kind", ["not an operating company and conducts no business", "a public benefit entity"]
)
def test_a_borrower_type_code_does_not_know_goes_to_a_person(tmp_path, kind) -> None:
    r = review(tmp_path, swap("1.1", "an operating company", kind), {"borrower_type": ("1.1", kind)})
    assert r.rule("CR-11").verdict == "needs_human_review"


# ---- invented proof


NOTICES = {
    "8.1": "Section 8.1 Notices. Notices go to the Lender at its offices in New York, or to counsel in Delaware."
}


@pytest.mark.parametrize("quoted", [True, False])
def test_an_address_is_not_proof_of_the_governing_law(tmp_path, quoted) -> None:
    said = found("governing_law", "New York", *(["8.1"] if quoted else []))
    r = review(tmp_path, NOTICES, {"governing_law": said, "jurisdiction": missing("jurisdiction")})
    assert r.rule("CR-09").verdict != "pass"


def test_governing_law_without_a_court_is_not_law_and_jurisdiction(tmp_path) -> None:
    text = {"8.1": "Section 8.1 Law. This Agreement is governed by the laws of the State of New York."}
    r = review(tmp_path, text, {"jurisdiction": missing("jurisdiction")})
    assert r.rule("CR-09").verdict == "needs_human_review"


@pytest.mark.parametrize("cited", ["", "the"])
def test_a_judge_that_cites_almost_nothing_is_not_believed(tmp_path, cited) -> None:
    assert review(tmp_path, judge_quote=cited).rule("CR-07").gates_failed == ["citation_unverified"]


# ---- absence

GUARANTORS = "Section 7.2 Support. The Parent Guarantors have jointly guaranteed payment of all obligations."


def test_a_guaranty_the_model_missed_is_not_called_absent(tmp_path) -> None:
    r = review(tmp_path, {**SPV, "7.2": GUARANTORS}, SPV_SAID)
    assert r.rule("CR-11").reason_codes == ["ABSENCE_UNCONFIRMED"]
    assert r.recommendation != "decline"


def test_a_reply_of_found_with_no_term_is_no_answer(tmp_path) -> None:
    r = review(tmp_path, SPV, SPV_SAID, evidence=lambda rid: RuleEvidence(rule_id=rid, result="found"))
    assert r.rule("CR-11").reason_codes == ["MISSING_REQUIRED"]


@pytest.mark.parametrize(
    ("rule", "text"),
    [
        ("CR-11", "The Guarantors have jointly guaranteed all Obligations."),
        ("CR-06", "The liens are perfected by possession."),
        ("CR-07", "A cross\u2010default under any debt instrument."),
        ("CR-10", "a Change of\nControl"),
        ("CR-12", "Know\u2010Your\u2010Customer checks"),
    ],
)
def test_the_absence_scan_sees_other_forms_of_a_keyword(rule, text) -> None:
    rules = {r.id: r for r in load_policy(DEFAULT_POLICY).rules}
    assert keyword_scan(rules[rule], [Chunk(chunk_id="x", page=1, text=text, span=(0, 1))])


# ---- the loop


def test_the_evidence_round_runs_once_even_when_its_answer_is_bad(tmp_path) -> None:
    """One rule answered with an invented quote, the other left out: this used to loop until the run died."""
    bad = found("governing_law", "State of Utopia")
    bad.evidence.append(
        type(found("margin", "x", "8.1").evidence[0])(chunk_id="8.1", quote="laws of the State of Utopia")
    )

    def reply(rid: str) -> RuleEvidence | None:
        return RuleEvidence(rule_id=rid, result="found", terms=[bad]) if rid == "CR-09" else None

    r = review(tmp_path, SPV, {**SPV_SAID, "governing_law": missing("governing_law")}, evidence=reply)
    calls = Counter(r.model.calls)
    assert calls["extract.evidence"] == 1 and calls["extract.retry"] <= 2
    assert r.rule("CR-09").verdict == r.rule("CR-11").verdict == "needs_human_review"


# ---- the recommendation


def risk(severity: int, likelihood: int, quote: str = "The Lender agrees to make a term loan") -> ModelRisk:
    return ModelRisk(
        title="Unlimited related-party payments", category="financial", description="d", severity=severity,
        likelihood=likelihood, chunk_id="p01-s2.1-p01", quote=quote,
    )  # fmt: skip


@pytest.mark.parametrize("size", [(5, 5), (4, 3)])
def test_a_serious_risk_the_model_found_blocks_a_clean_approval(tmp_path, size) -> None:
    assert review(tmp_path, risks=[risk(*size)]).recommendation == "approve_with_conditions"


def test_a_risk_with_no_quote_is_dropped_and_the_run_survives(tmp_path) -> None:
    r = review(tmp_path, risks=[risk(5, 5, "")])
    assert r.report.run.status == "complete" and not r.report.risk_register


def test_missing_information_is_not_a_reason_to_decline(tmp_path) -> None:
    said = {"collateral_value": missing("collateral_value")}
    s = review(tmp_path, answers=said, recommendation="decline").report.executive_summary
    assert s and s.recommendation == "insufficient_information" and s.model_recommendation == "decline"
    assert s.recommendation_capped and s.cap_reason


# ---- documents and rule sets


def test_a_table_in_a_word_file_is_read_in_its_place(tmp_path) -> None:
    doc = Document()
    doc.add_paragraph(SECTIONS["3.1"])
    row = doc.add_table(rows=1, cols=2).rows[0]
    row.cells[0].text, row.cells[1].text = "Applicable Margin (Schedule 1)", "9.75% per annum"
    for n in ("4.1", "4.2", "4.3", "5.1", "6.1"):
        doc.add_paragraph(SECTIONS[n])
    doc.save(str(tmp_path / "deal.docx"))
    text = "\n".join(c.text for c in ingest(tmp_path / "deal.docx").chunks)
    assert text.index("2.75%") < text.index("9.75%") < text.index("Section 4.1")
    assert "Applicable Margin (Schedule 1) | 9.75% per annum" in text


@pytest.mark.parametrize(
    ("rule", "change", "problem"),
    [
        ("CR-11", {"applies_if": "borrower_type == 'SPV'"}, "never"),
        ("CR-09", {"requires": []}, "requires no term"),
        ("CR-02", {"expression": "max_leverage_ratio"}, "yes or no"),
        ("CR-02", {"expression": "max_leverage_ratio <= 4 or 1"}, "yes or no"),
    ],
)
def test_a_rule_that_could_never_fail_is_refused(rule, change, problem) -> None:
    data = yaml.safe_load(DEFAULT_POLICY.read_text("utf-8"))
    next(r for r in data["rules"] if r["id"] == rule).update(change)
    assert any(problem in p for p in check_policy(Policy.model_validate(data)))


def test_an_empty_rule_set_is_refused() -> None:
    data = {**yaml.safe_load(DEFAULT_POLICY.read_text("utf-8")), "rules": []}
    assert check_policy(Policy.model_validate(data)) == ["the rule set has no rules"]
