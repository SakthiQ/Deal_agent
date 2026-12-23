"""Domain models shared by every agent (architecture §6.2, PDR §22.3).

The report JSON Schema is exported from these models (`deal-review schema`),
so the schema can't drift from the code.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

TermStatus = Literal["found", "missing", "ambiguous", "conflicting"]
Verdict = Literal["pass", "fail", "needs_human_review"]
GroupId = Literal["G1", "G2", "G3", "G4", "G5", "G6"]
Severity = Literal["low", "medium", "high", "critical"]
RiskCategory = Literal["financial", "legal", "operational", "compliance"]
RuleCategory = Literal["financial", "legal", "operational", "compliance", "collateral"]
Priority = Literal["Critical", "High", "Medium", "Low"]
Recommendation = Literal["approve", "approve_with_conditions", "decline", "insufficient_information"]
RunStatus = Literal["running", "complete", "partial", "failed"]
ReasonCode = Literal[
    "AGENT_FAILURE",
    "HIGH_RISK",
    "CONFLICT",
    "MISSING_REQUIRED",
    "CITATION_MISMATCH",
    "ABSENCE_UNCONFIRMED",
    "UNVERIFIED_EVIDENCE",
    "LOW_CONFIDENCE",
]

# Escalation queue order (architecture §5.7): lower tier = more urgent.
REASON_TIER: dict[str, int] = {
    "AGENT_FAILURE": 1,
    "HIGH_RISK": 1,
    "CONFLICT": 2,
    "MISSING_REQUIRED": 2,
    "CITATION_MISMATCH": 2,
    "ABSENCE_UNCONFIRMED": 2,
    "UNVERIFIED_EVIDENCE": 3,
    "LOW_CONFIDENCE": 4,
}

SEVERITY_SCORE: dict[str, int] = {"critical": 5, "high": 4, "medium": 3, "low": 2}

# Minimum length of a quote that doesn't contain value_text (A3 check 1).
MIN_QUOTE_CHARS = 15
MAX_QUOTE_CHARS = 300


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- document


class InputsMeta(_Model):
    file: str
    sha256: str
    pages: int = 0
    chunks: int = 0
    splitter_coverage: float | None = None  # share of text under a recognised section number
    policy_file: str
    policy_version: str


class Chunk(_Model):
    chunk_id: str  # "p07-s5.2-c(b)" or the fallback "p07-para12"
    page: int
    section: str | None = None
    section_title: str | None = None
    clause: str | None = None
    text: str
    span: tuple[int, int]  # character offsets into the cleaned full text


# ---------------------------------------------------------------- terms


class Evidence(_Model):
    chunk_id: str
    page: int
    section: str | None = None
    clause: str | None = None
    quote: str = Field(min_length=1, max_length=MAX_QUOTE_CHARS)
    verified: bool = False  # exact match in the cited chunk
    value_in_quote: bool = False  # value_text is in the quote and converts to normalized_value
    found_in_chunk: str | None = None  # set when the quote sits in a different chunk
    value_text: str | None = None  # the value as written at this place (used when places differ)
    located_by_code: bool = False  # the model gave the value but no usable quote; code found the clause


class ScheduleStep(_Model):
    value_text: str
    normalized_value: Any = None
    applies: str  # "until 2025-12-31", "if leverage > 3.0x"
    verified: bool = False  # the cited clause states this step


class ExtractedTerm(_Model):
    term_id: str  # "G4.max_leverage_ratio"
    name: str
    group: GroupId
    value_text: str | None = None  # exactly as written
    normalized_value: Any = None
    schedule: list[ScheduleStep] | None = None
    unit: str | None = None
    status: TermStatus
    derived: bool = False  # e.g. tenor worked out from two dates
    evidence: list[Evidence] = []

    @property
    def key(self) -> str:
        return self.term_id.split(".", 1)[1]


# ---------------------------------------------------------------- policy


class PolicyRule(_Model):
    id: str
    title: str
    category: RuleCategory
    type: Literal["threshold", "presence"]
    check: Literal["deterministic", "llm"]
    requires: list[str]
    expression: str | None = None  # threshold rules
    criteria: str | None = None  # model-judged rules
    absence_keywords: list[str] = []  # presence rules
    applies_if: str | None = None  # false -> pass, "not applicable"
    severity_if_fail: Severity
    likelihood_if_fail: int = Field(default=4, ge=1, le=5)

    @model_validator(mode="after")
    def _consistent(self) -> PolicyRule:
        if self.type == "threshold" and not self.expression:
            raise ValueError(f"{self.id}: a threshold rule needs an expression")
        if self.type == "presence" and not self.absence_keywords:
            raise ValueError(f"{self.id}: a presence rule needs absence_keywords")
        if self.check == "llm" and not self.criteria:
            raise ValueError(f"{self.id}: a model-judged rule needs criteria")
        return self

    @property
    def fail_score(self) -> int:
        return SEVERITY_SCORE[self.severity_if_fail] * self.likelihood_if_fail


class Policy(_Model):
    rule_set: str
    version: str
    rules: list[PolicyRule]

    @model_validator(mode="after")
    def _unique_ids(self) -> Policy:
        ids = [r.id for r in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("rule IDs must be unique")
        return self


# ---------------------------------------------------------------- compliance


class AbsenceEvidence(_Model):
    sections_searched: list[str]  # from A2's EvidenceReply
    keywords_scanned: list[str]  # from the code keyword scan
    chunks_scanned: int


class RuleResult(_Model):
    rule_id: str
    title: str = ""  # from the rule set, so the report can be read without it
    rule_type: Literal["threshold", "presence"]
    verdict: Verdict
    method: Literal["deterministic", "llm"]
    rationale: str
    reason_codes: list[ReasonCode] = []
    gates_failed: list[str] = []  # e.g. ["second_read_disagreed"]
    required_terms: list[str]
    evidence: list[Evidence] = []
    absence: AbsenceEvidence | None = None


# ---------------------------------------------------------------- messages


class RetryPayload(_Model):
    check_pass: int  # the verification pass that raised it
    reason: Literal[
        "quote_not_in_chunk",
        "value_not_in_quote",
        "value_mismatch",
        "quote_in_other_chunk",
        "quote_too_short",
        "no_evidence",
    ]
    previous_value_text: str | None = None
    previous_quote: str | None = None
    closest_text: str | None = None


class EvidenceRequestPayload(_Model):
    rule_id: str
    need: list[str]  # term keys the rule needs


class EvidenceReplyPayload(_Model):
    result: Literal["found", "absent"]
    sections_searched: list[str] = []
    terms: list[ExtractedTerm] = []  # when found


_PAYLOADS: dict[str, type[_Model]] = {
    "RetryRequest": RetryPayload,
    "EvidenceRequest": EvidenceRequestPayload,
    "EvidenceReply": EvidenceReplyPayload,
}
_ROUTES = {
    "RetryRequest": ("verification", "extraction"),
    "EvidenceRequest": ("compliance", "extraction"),
    "EvidenceReply": ("extraction", "compliance"),
}


class AgentMessage(_Model):
    msg_id: str  # "M-07"
    kind: Literal["RetryRequest", "EvidenceRequest", "EvidenceReply"]
    sender: Literal["verification", "compliance", "extraction"]
    recipient: Literal["extraction", "compliance"]
    subject_ref: str  # term_id or rule_id
    in_reply_to: str | None = None
    payload: dict[str, Any]

    @model_validator(mode="after")
    def _check(self) -> AgentMessage:
        if (self.sender, self.recipient) != _ROUTES[self.kind]:
            raise ValueError(f"{self.kind} must go {_ROUTES[self.kind][0]} -> {_ROUTES[self.kind][1]}")
        if self.kind == "EvidenceReply" and not self.in_reply_to:
            raise ValueError("an EvidenceReply must name the request it answers")
        _PAYLOADS[self.kind].model_validate(self.payload)
        return self

    def typed_payload(self) -> _Model:
        return _PAYLOADS[self.kind].model_validate(self.payload)


# ---------------------------------------------------------------- risk, summary, escalation


class RiskItem(_Model):
    risk_id: str
    title: str
    category: RiskCategory
    description: str = ""
    severity: int = Field(ge=1, le=5)
    likelihood: int = Field(ge=1, le=5)
    score: int = 0  # set by code: severity x likelihood
    priority: Priority = "Low"  # set by code
    source: Literal["rule_fail", "information_gap", "model_identified"]
    related_rules: list[str] = []
    evidence: list[Evidence] = []
    mitigation: str = ""
    owner_role: str = ""

    @model_validator(mode="after")
    def _score(self) -> RiskItem:
        self.score = self.severity * self.likelihood
        self.priority = priority_for(self.score)
        return self


def priority_for(score: int) -> Priority:
    if score >= 15:
        return "Critical"
    if score >= 10:
        return "High"
    if score >= 5:
        return "Medium"
    return "Low"


class Gap(_Model):
    gap_id: str
    kind: Literal["missing", "ambiguous", "conflicting"]
    term_id: str
    description: str
    evidence: list[Evidence] = []


class FollowUp(_Model):
    n: int
    action: str
    owner_role: str


class ExecutiveSummary(_Model):
    recommendation: Recommendation
    model_recommendation: Recommendation | None = None
    recommendation_capped: bool = False
    cap_reason: str | None = None
    narrative: str
    compliance_tally: dict[str, int] = {}
    top_risks: list[str] = []
    follow_ups: list[FollowUp] = []
    unsupported_figures: list[str] = []  # figures in the narrative that are not in the reviewed data


class Escalation(_Model):
    escalation_id: str
    tier: int = Field(ge=1, le=4)
    reason_code: ReasonCode
    target_ref: str  # term, rule or risk ID
    summary: str
    evidence: list[Evidence] = []


class AgentError(_Model):
    node: str
    error_type: str
    message: str
    attempts: int = 1


# ---------------------------------------------------------------- report


class DocumentInfo(_Model):
    file: str
    sha256: str
    pages: int
    chunks: int
    splitter_coverage: float | None = None


class Usage(_Model):
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0


class RunInfo(_Model):
    run_id: str
    status: RunStatus
    document: DocumentInfo
    rule_set: dict[str, str]
    models: dict[str, str]
    usage: Usage = Usage()


class Report(_Model):
    """The contract of report.json (PDR §22.3)."""

    run: RunInfo
    deal_snapshot: dict[str, Any]
    extracted_terms: list[ExtractedTerm]
    compliance_matrix: list[RuleResult]
    risk_register: list[RiskItem]
    gaps: list[Gap]
    executive_summary: ExecutiveSummary | None
    escalations: list[Escalation]
    agent_messages: list[AgentMessage]
    errors: list[AgentError] = []


# ---------------------------------------------------------------- gold labels (PDR §22.4)


class GoldTerm(_Model):
    status: TermStatus
    value: Any = None
    values: list[Any] | None = None  # for conflicting terms
    schedule: list[Any] | None = None  # for a covenant that steps down: the values in order
    chunks: list[str] = []  # chunk IDs (synthetic cases) or "pNN" page refs (EDGAR)
    value_text_alternatives: list[str] = []


class GoldRule(_Model):
    verdict: Verdict
    reason_codes: list[ReasonCode] = []
    absence: bool = False


class PlantedIssue(_Model):
    id: str
    description: str
    expect: dict[str, Any]


class GoldCase(_Model):
    """The contract of samples/<case>/expected.json, written by hand before the first run."""

    case: str
    match_level: Literal["chunk", "page"] = "chunk"
    terms: dict[str, GoldTerm]
    rules: dict[str, GoldRule] = {}
    planted_issues: list[PlantedIssue] = []
    recommendation: Recommendation | None = None
    clear_items: list[str] = []
