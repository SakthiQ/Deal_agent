"""The shared state every agent reads and writes (architecture §6.3).

Agents never call each other. Each returns a partial update; the reducers
below merge it. When one agent needs another to act, it appends a typed
AgentMessage, and the orchestrator routes it.
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from typing import Annotated, Any, TypedDict

from deal_review.domain.models import (
    AgentError,
    AgentMessage,
    Chunk,
    Escalation,
    ExecutiveSummary,
    ExtractedTerm,
    Gap,
    InputsMeta,
    Policy,
    RiskItem,
    RuleResult,
    RunStatus,
)

MAX_EXTRACTION_RETRIES = 2
MAX_EVIDENCE_ROUNDS = 1


def merge_by_id(key: str) -> Callable[[list[Any] | None, list[Any] | None], list[Any]]:
    """Reducer: an item with the same ID is replaced by the newer one; first-seen order is kept."""

    def _merge(old: list[Any] | None, new: list[Any] | None) -> list[Any]:
        index = {getattr(x, key): x for x in (old or [])}
        for item in new or []:
            index[getattr(item, key)] = item
        return list(index.values())

    return _merge


class DealReviewState(TypedDict, total=False):
    run_id: str
    inputs: InputsMeta
    policy: Policy
    chunks: list[Chunk]
    terms: Annotated[list[ExtractedTerm], merge_by_id("term_id")]
    messages: Annotated[list[AgentMessage], operator.add]  # append-only log of every agent-to-agent message
    rule_results: Annotated[list[RuleResult], merge_by_id("rule_id")]
    risks: list[RiskItem]
    gaps: Annotated[list[Gap], merge_by_id("gap_id")]
    summary: ExecutiveSummary | None
    escalations: list[Escalation]
    errors: Annotated[list[AgentError], operator.add]  # append-only
    attempts: dict[str, int]  # "extraction" retries (max 2), "evidence" rounds (max 1); extraction node only
    check_pass: int  # verification pass number; verification node only
    status: RunStatus


def open_evidence_requests(state: DealReviewState) -> list[AgentMessage]:
    """EvidenceRequests that no EvidenceReply names in in_reply_to yet."""
    msgs = state.get("messages", [])
    replied = {m.in_reply_to for m in msgs if m.kind == "EvidenceReply"}
    return [m for m in msgs if m.kind == "EvidenceRequest" and m.msg_id not in replied]


def current_retry_requests(state: DealReviewState) -> list[AgentMessage]:
    """RetryRequests raised by the most recent verification pass only."""
    last = state.get("check_pass", 0)
    return [
        m
        for m in state.get("messages", [])
        if m.kind == "RetryRequest" and m.payload.get("check_pass") == last
    ]


def next_message_id(state: DealReviewState, offset: int = 0) -> str:
    return f"M-{len(state.get('messages', [])) + offset + 1:02d}"
