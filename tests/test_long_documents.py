"""What went wrong on the 34-page SEC filing, as offline tests: quotes, units, pacing, partial failures."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.compliance import ClauseJudge, evaluate_policy
from agents.extraction import ExtractionAgent, _trim_quote, build_terms, derive_tenor
from agents.grounding import locate
from agents.ingestion import ingest
from agents.risk_summary import cap_recommendation, unsupported_figures
from agents.verification import term_is_verified, verify_terms
from backend.config import DEFAULT_POLICY, Settings
from backend.domain.extraction_io import EvidenceBatch, ExtractionOutput, ModelEvidence, ModelTerm
from backend.domain.models import AgentMessage, RuleResult
from backend.domain.normalize import normalize
from backend.domain.policy import load_policy
from backend.domain.taxonomy import TERMS_BY_KEY
from backend.infrastructure.llm import GeminiLLM, LLMError, ordered_schema
from backend.infrastructure.pacing import Pacer, is_retryable, suggested_wait

EDGAR = Path(__file__).resolve().parents[1] / "samples" / "public_edgar" / "deal.pdf"
POLICY = load_policy(DEFAULT_POLICY)


@pytest.fixture(scope="module")
def filing():
    return ingest(EDGAR).chunks


def build(chunks, key, value, quote=None, chunk_id="p01-para04", status="found"):
    ev = [ModelEvidence(chunk_id=chunk_id, quote=quote)] if quote else []
    mt = ModelTerm(key=key, status=status, value_text=value, evidence=ev)
    return build_terms([mt], [TERMS_BY_KEY[key]], {c.chunk_id: c for c in chunks})[0]


# ---- a correct value without a usable quote


@pytest.mark.parametrize(
    ("key", "value", "clause"),
    [
        ("borrower", "H HALSTON IP, LLC", "p01-para04"),
        ("lender", "ISRAEL DISCOUNT BANK OF NEW YORK", "p01-para04"),
        ("loan_amount", "Five Million Dollars ($5,000,000)", "p09-art1-p86"),
        ("maturity_date", "October 19, 2028", "p07-art1-p63"),
        ("margin", "four hundred twenty-five basis points (4.25%)", "p07-art1-p61"),
        ("default_rate", "five percent (5%)", "p04-art1-p31"),
    ],
)
def test_a_value_the_model_gave_without_a_quote_is_found_in_its_clause(filing, key, value, clause) -> None:
    term = build(filing, key, value)
    assert clause in {e.chunk_id for e in term.evidence}
    assert all(e.located_by_code for e in term.evidence)
    checked, bad = verify_terms([term], filing, 1, 1)  # code proposes, A3 still decides
    assert not bad and term_is_verified(checked[0])


def test_the_quote_of_the_neighbouring_term_is_replaced(filing) -> None:
    """What the run did: the margin came with the benchmark's quote."""
    benchmark = next(c for c in filing if c.text.startswith("“Benchmark” means"))
    term = build(filing, "margin", "four hundred twenty-five basis points (4.25%)", benchmark.text[:200],
                 benchmark.chunk_id)  # fmt: skip
    assert [e.chunk_id for e in term.evidence] == ["p07-art1-p61"]


def test_a_number_is_only_located_in_a_clause_about_that_term(filing) -> None:
    assert (
        locate(TERMS_BY_KEY["min_liquidity"], "four hundred twenty-five basis points (4.25%)", filing) == []
    )
    invented = build(filing, "margin", "nine hundred basis points (9.00%)")
    assert invented.evidence == []  # not in the document, so nothing is proposed
    assert verify_terms([invented], filing, 1, 1)[1][0].payload["reason"] == "no_evidence"


def test_a_good_quote_is_never_replaced(filing) -> None:
    good = next(c for c in filing if c.chunk_id == "p07-art1-p61")
    term = build(filing, "margin", "4.25%", good.text, good.chunk_id)
    assert len(term.evidence) == 1 and not term.evidence[0].located_by_code


# ---- values that could never pass


def test_a_value_longer_than_a_quote_can_still_be_verified(filing) -> None:
    clause = next(c for c in filing if c.text.startswith("“Interest Period” means"))
    value = clause.text.split("means, ", 1)[1]
    assert len(value) > 300
    term = build(filing, "interest_period", value, clause.text[:300], clause.chunk_id)
    checked, bad = verify_terms([term], filing, 1, 1)
    assert not bad and term_is_verified(checked[0])


def test_a_unit_left_out_of_the_value_is_taken_from_the_quote(filing) -> None:
    c = next(c for c in filing if c.chunk_id == "p20-art5-p08")
    term = build(filing, "reporting_days_quarterly", "ninety (90)", c.text[:200], c.chunk_id)
    assert term.status == "found" and term.normalized_value == 90 and term.value_text == "ninety (90) days"


def test_a_tenor_the_model_worked_out_itself_is_replaced_by_code(filing) -> None:
    terms = [build(filing, "effective_date", "October 19, 2023"), build(filing, "maturity_date", "October 19, 2028"),
             build(filing, "tenor_months", "60 months", "“Maturity Date” means October 19, 2028.", "p07-art1-p63")]  # fmt: skip
    tenor = derive_tenor(terms)[2]
    assert tenor.derived and tenor.normalized_value == 60
    assert not verify_terms([tenor], filing, 1, 1)[1]


def test_a_quote_with_an_ellipsis_keeps_its_longest_real_run() -> None:
    assert (
        _trim_quote("...the prosecution or defense of any action...")
        == "the prosecution or defense of any action"
    )
    assert _trim_quote("short one ... the much longer second part") == "the much longer second part"


@pytest.mark.parametrize("text", ["a Delaware limited liability company", "LLC", "a New York corporation"])
def test_a_legal_form_does_not_say_what_kind_of_borrower_it_is(text) -> None:
    """Reading it as "other" would switch off the rule that an SPV needs a guarantor."""
    assert normalize(TERMS_BY_KEY["borrower_type"], text).value is None


def test_dates_written_day_first() -> None:
    spec = TERMS_BY_KEY["maturity_date"]
    assert normalize(spec, "19th day of October, 2028").value == "2028-10-19"
    assert normalize(spec, "19 October 2028").value == "2028-10-19"


# ---- fewer calls, and a failed one costs only its own part


def _request(rule_id, need):
    return AgentMessage(msg_id=f"M-{rule_id}", kind="EvidenceRequest", sender="compliance", recipient="extraction",
                        subject_ref=rule_id, payload={"rule_id": rule_id, "need": need})  # fmt: skip


def test_all_evidence_requests_go_in_one_call_and_an_unanswered_rule_is_not_absent(filing) -> None:
    rules = {r.id: r for r in POLICY.rules}
    prompts = []

    class One:
        def invoke(self, prompt, schema, *, purpose):
            prompts.append(prompt)
            return EvidenceBatch.model_validate({"answers": [{"rule_id": "CR-02", "result": "absent"}]})

    asked = [(_request("CR-02", ["max_leverage_ratio"]), rules["CR-02"]), (_request("CR-06", ["collateral_perfection"]), rules["CR-06"])]  # fmt: skip
    replies = ExtractionAgent(One(), filing).answer_evidence(asked)
    assert len(prompts) == 1 and "CR-02" in prompts[0] and "CR-06" in prompts[0]
    assert [r.subject_ref for r in replies] == ["CR-02"]


def test_one_failed_term_group_keeps_the_other_five(filing) -> None:
    class Flaky:
        def invoke(self, prompt, schema, *, purpose):
            if purpose == "extract.G3":
                raise RuntimeError("429 quota")
            if purpose == "extract.G1":
                return ExtractionOutput(
                    terms=[ModelTerm(key="borrower", status="found", value_text="H HALSTON IP, LLC")]
                )
            return ExtractionOutput(terms=[])

    agent = ExtractionAgent(Flaky(), filing)
    terms = {t.key: t for t in agent.extract_all()}
    assert terms["borrower"].status == "found" and terms["margin"].status == "missing"
    assert [f.node for f in agent.failures] == ["extraction.G3"]


def test_extraction_fails_when_every_group_fails(filing) -> None:
    class Down:
        def invoke(self, prompt, schema, *, purpose):
            raise RuntimeError("no network")

    with pytest.raises(RuntimeError):
        ExtractionAgent(Down(), filing).extract_all()


def test_one_failed_judge_call_sends_only_that_rule_to_a_person(filing) -> None:
    class Judge:
        def judge(self, rule, evidence):
            raise RuntimeError("timeout")

    law = build(filing, "governing_law", "laws of the State of New York")
    clause = next(c for c in filing if c.chunk_id == "p25-art7-p15")
    cross = build(filing, "cross_default", None, clause.text[:200], clause.chunk_id)
    court = build(filing, "jurisdiction", "CONSENT TO JURISDICTION")
    terms, _ = verify_terms([law, court, cross], filing, 1, 1)
    errors = []
    by_id = {r.rule_id: r for r in evaluate_policy(POLICY, terms, filing, [], Judge(), errors)}
    assert by_id["CR-09"].verdict == "pass"
    assert by_id["CR-07"].verdict == "needs_human_review" and by_id["CR-07"].reason_codes == ["AGENT_FAILURE"]
    assert [e.node for e in errors] == ["compliance.CR-07"]


# ---- the recommendation


def _results(**special):
    out = []
    for r in POLICY.rules:
        verdict, codes = special.get(r.id.replace("-", ""), ("pass", []))
        out.append(RuleResult(rule_id=r.id, rule_type=r.type, verdict=verdict, method="deterministic", rationale="x",
                              reason_codes=codes, required_terms=r.requires))  # fmt: skip
    return out


def test_an_unsettled_rule_blocks_a_clean_approval() -> None:
    assert cap_recommendation(POLICY, _results(), [])[0] == "approve"
    conflict = _results(CR05=("needs_human_review", ["CONFLICT"]))
    assert cap_recommendation(POLICY, conflict, [])[0] == "approve_with_conditions"
    unchecked = _results(CR05=("needs_human_review", ["AGENT_FAILURE"]))
    assert cap_recommendation(POLICY, unchecked, [])[0] == "insufficient_information"


def test_figures_the_model_made_up_in_the_narrative_are_listed() -> None:
    source = '{"value": "Five Million Dollars ($5,000,000)", "margin": "4.25%"}'
    assert unsupported_figures("A $5,000,000 loan at 4.25%.", source) == []
    assert unsupported_figures("A $7,500,000 loan at 4.25% for 60 months.", source) == ["$7,500,000", "60"]


# ---- the model gateway


def test_the_schema_sent_to_gemini_fixes_the_field_order_and_requires_evidence() -> None:
    term = ordered_schema(ExtractionOutput)["$defs"]["ModelTerm"]
    assert term["propertyOrdering"] == ["key", "status", "value_text", "summary", "evidence", "schedule"]
    assert "evidence" in term["required"]


class Clock:
    def __init__(self):
        self.now, self.slept = 0.0, []

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


def test_pacer_waits_for_token_room_not_only_for_the_call_interval() -> None:
    clock = Clock()
    pacer = Pacer(4.5, 250_000, clock, clock.sleep)
    prompt = "x" * 100_000
    sent = []
    for _ in range(12):
        slot = pacer.acquire(prompt)
        pacer.settle(slot, 28_500)  # what the filing really costs per call
        sent.append((clock.now, 28_500))
    for t, _ in sent:
        assert sum(n for at, n in sent if t - 60 < at <= t) <= 250_000
    assert clock.now >= 60  # twelve such calls cannot fit in one minute


def test_pacer_lets_an_oversized_prompt_through_instead_of_waiting_for_ever() -> None:
    clock = Clock()
    pacer = Pacer(0, 1_000, clock, clock.sleep)
    pacer.acquire("x" * 100)
    pacer.acquire("x" * 100_000)
    assert clock.now <= 60


def test_which_errors_are_retried_and_for_how_long() -> None:
    minute = RuntimeError("429 You exceeded your current quota ... Please retry in 23.4s.")
    assert is_retryable(minute) and suggested_wait(minute) == pytest.approx(24.4)
    assert suggested_wait(RuntimeError("429 quota, limit: 250000")) == 60
    assert suggested_wait(RuntimeError("503 overloaded")) is None and is_retryable(
        RuntimeError("503 overloaded")
    )
    assert not is_retryable(RuntimeError("429 quota GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
    assert not is_retryable(RuntimeError("400 API key not valid"))
    assert is_retryable(LLMError("output did not match the schema; raw output began: '400 days'"))


def test_the_cache_keeps_a_second_read_separate_and_skips_repeat_calls(tmp_path, monkeypatch) -> None:
    s = Settings(_env_file=None, DEAL_PROVIDER="gemini", GOOGLE_API_KEY="k", DEAL_CACHE_ENABLED="true",
                 DEAL_MIN_CALL_INTERVAL_S="0", runs_dir=tmp_path)  # fmt: skip
    s.runs_dir = tmp_path
    calls = []

    def answer(self, prompt, schema):
        calls.append(prompt)
        return SimpleNamespace(content='{"terms": []}', usage_metadata={"input_tokens": 1}), None, ""

    monkeypatch.setattr(GeminiLLM, "_structured", answer)
    llm = GeminiLLM(s)
    for purpose in ("judge", "judge", "second_read"):
        assert llm.invoke("same prompt", ExtractionOutput, purpose=purpose).terms == []
    assert len(calls) == 2


# ---- found by the first benchmark after the fixes above


def test_the_judge_sees_the_lead_in_and_the_definition_of_a_bare_event_of_default(filing) -> None:
    """The clause reads only "a Change in Control shall occur; or"."""
    rule = next(r for r in POLICY.rules if r.id == "CR-10")
    context = ClauseJudge(None, filing)._context(rule, "p27-art7-p37")
    assert "will constitute an “Event of Default”" in context
    assert "“Change in Control” means" in context


def test_different_values_given_place_by_place_are_a_conflict_not_a_vague_term() -> None:
    chunks = ingest(EDGAR.parents[1] / "edge_harborpoint" / "deal.pdf").chunks
    places = {"p06-s3.1-c(a)": "3.25%", "p18-sch1-p03": "3.75%"}
    text = {c.chunk_id: c.text for c in chunks}
    ev = []
    for cid, value in places.items():
        at = text[cid].index(value)
        ev.append(ModelEvidence(chunk_id=cid, quote=text[cid][max(0, at - 60) : at + 8], value_text=value))
    for status in ("conflicting", "found", "ambiguous"):
        mt = ModelTerm(key="margin", status=status, value_text=None, evidence=ev)
        term = build_terms([mt], [TERMS_BY_KEY["margin"]], {c.chunk_id: c for c in chunks})[0]
        assert term.status == "conflicting"
        checked, bad = verify_terms([term], chunks, 1, 1)
        assert not bad and term_is_verified(checked[0])


@pytest.mark.parametrize("case", ["edge_harborpoint", "normal_northwind"])
def test_a_compound_broken_at_its_second_hyphen_keeps_both(case) -> None:
    text = " ".join(c.text for c in ingest(EDGAR.parents[1] / case / "deal.pdf").chunks)
    assert "know-your-customer" in text and "know-yourcustomer" not in text
