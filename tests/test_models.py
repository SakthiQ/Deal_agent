"""Models, messages, reducers and the term list behave as the architecture says."""

import re

import pytest
from pydantic import ValidationError

from agents.prompts import PROMPT_NAMES, load_prompt
from backend.domain.models import AgentMessage, ExtractedTerm, GoldCase, RiskItem
from backend.domain.state import current_retry_requests, merge_by_id, open_evidence_requests
from backend.domain.taxonomy import GROUP_NAMES, TERMS, TERMS_BY_KEY


def test_term_list() -> None:
    assert len(TERMS) == 34
    assert len(TERMS_BY_KEY) == len(TERMS)  # keys are unique
    assert {t.group for t in TERMS} == set(GROUP_NAMES)
    assert TERMS_BY_KEY["borrower_type"].enum_values == ("operating_company", "spv", "other")
    assert {t.key for t in TERMS if t.schedule_allowed} == {"margin", "max_leverage_ratio", "min_dscr"}


def test_risk_score_and_priority_are_computed_by_code() -> None:
    r = RiskItem(
        risk_id="R-1",
        title="SPV without guarantor",
        category="compliance",
        severity=5,
        likelihood=4,
        score=1,
        priority="Low",
        source="rule_fail",
    )
    assert (r.score, r.priority) == (20, "Critical")
    assert (
        RiskItem(
            risk_id="R-2", title="t", category="legal", severity=3, likelihood=3, source="rule_fail"
        ).priority
        == "Medium"
    )


def msg(i: int, kind: str, **kw) -> AgentMessage:
    routes = {
        "RetryRequest": ("verification", "extraction"),
        "EvidenceRequest": ("compliance", "extraction"),
        "EvidenceReply": ("extraction", "compliance"),
    }
    payloads = {
        "RetryRequest": {"check_pass": 1, "reason": "quote_not_in_chunk"},
        "EvidenceRequest": {"rule_id": "CR-09", "need": ["governing_law"]},
        "EvidenceReply": {"result": "absent", "sections_searched": ["1", "9"]},
    }
    sender, recipient = routes[kind]
    data = {
        "msg_id": f"M-{i:02d}",
        "kind": kind,
        "sender": sender,
        "recipient": recipient,
        "subject_ref": "CR-09",
        "payload": payloads[kind],
    } | kw
    return AgentMessage.model_validate(data)


def test_message_routes_and_payloads_are_checked() -> None:
    with pytest.raises(ValidationError, match="must go"):
        AgentMessage(
            msg_id="M-01",
            kind="RetryRequest",
            sender="compliance",
            recipient="extraction",
            subject_ref="G3.margin",
            payload={"check_pass": 1, "reason": "quote_not_in_chunk"},
        )
    with pytest.raises(ValidationError):
        msg(1, "EvidenceRequest", payload={"rule_id": "CR-09"})  # need is required
    with pytest.raises(ValidationError, match="must name the request"):
        msg(2, "EvidenceReply")


def test_open_evidence_requests_close_when_answered() -> None:
    req = msg(1, "EvidenceRequest")
    assert open_evidence_requests({"messages": [req]}) == [req]
    reply = msg(2, "EvidenceReply", in_reply_to="M-01")
    assert open_evidence_requests({"messages": [req, reply]}) == []


def test_only_the_latest_verification_pass_counts() -> None:
    old = msg(1, "RetryRequest")
    new = msg(2, "RetryRequest", payload={"check_pass": 2, "reason": "value_not_in_quote"})
    assert current_retry_requests({"messages": [old, new], "check_pass": 2}) == [new]
    assert current_retry_requests({"messages": [old, new], "check_pass": 3}) == []


def test_merge_by_id_replaces_newer_versions_in_place() -> None:
    a = ExtractedTerm(term_id="G3.margin", name="Margin", group="G3", status="missing")
    b = ExtractedTerm(
        term_id="G6.governing_law",
        name="Governing law",
        group="G6",
        status="found",
        value_text="the laws of the State of New York",
    )
    a2 = a.model_copy(update={"status": "found", "value_text": "2.75%"})
    merged = merge_by_id("term_id")([a, b], [a2])
    assert [t.term_id for t in merged] == ["G3.margin", "G6.governing_law"]
    assert merged[0].status == "found"


def test_gold_label_example_from_the_spec_validates() -> None:
    GoldCase.model_validate(
        {
            "case": "edge_harborpoint",
            "terms": {
                "G3.margin": {
                    "status": "conflicting",
                    "values": [3.25, 3.75],
                    "chunks": ["p04-s3.1-c(a)", "p17-sch1"],
                },
                "G1.guarantor": {"status": "missing"},
            },
            "rules": {
                "CR-01": {"verdict": "needs_human_review", "reason_codes": ["MISSING_REQUIRED"]},
                "CR-07": {"verdict": "fail", "absence": True},
            },
            "planted_issues": [
                {
                    "id": "PI-4",
                    "description": "SPV without guarantor",
                    "expect": {"rule_id": "CR-11", "verdict": "fail", "priority": "Critical"},
                }
            ],
            "recommendation": "decline",
            "clear_items": ["CR-02", "CR-03"],
        }
    )


@pytest.mark.parametrize("name", PROMPT_NAMES)
def test_prompts_load_and_keep_the_data_boundary(name: str) -> None:
    version, body = load_prompt(name)
    assert re.fullmatch(r"v\d+", version)
    assert "<!--" not in body
    if name.startswith("extraction"):
        assert "<document>" in body
    assert "confidence" not in body.lower()  # acceptance comes from gates, never self-rating
