"""The review as a LangGraph graph: seven nodes, two bounded loops, a guard on every node.

    ingestion -> extraction -> verification -> compliance -> risk_summary -> escalation -> assembly
                     ^______________|  ^__________|
                 (RetryRequest, max 2)  (EvidenceRequest, max 1 round)

Agents never call each other. Each node returns a partial update and the reducers in domain.state
merge it. A node that raises is caught by the guard: the error is recorded, the node's section is
degraded toward human review, and the run continues on what it has (status "partial").
Every step is checkpointed to SQLite under the run_id, so a killed process resumes where it stopped.
"""

from __future__ import annotations

import functools
import operator
import sqlite3
import time
import typing
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from agents.compliance import (
    ClauseJudge,
    _result,
    apply_replies,
    evaluate_policy,
    plan_evidence_requests,
)
from agents.escalation import build_escalations
from agents.extraction import ExtractionAgent, derive_tenor
from agents.ingestion import ingestion_node
from agents.recovery import recover_missing, terms_needed_by
from agents.risk_summary import RiskSummaryAgent, code_risks, find_gaps, summary_without_model
from agents.verification import verify_terms
from backend.domain import models as _models
from backend.domain.models import (
    REASON_TIER,
    AgentError,
    DocumentInfo,
    Escalation,
    InputsMeta,
    Policy,
    Report,
    RunInfo,
    Usage,
)
from backend.domain.state import (
    MAX_EVIDENCE_ROUNDS,
    MAX_EXTRACTION_RETRIES,
    DealReviewState,
    current_retry_requests,
    open_evidence_requests,
)
from backend.infrastructure.llm import StructuredLLM, UsageMeter
from backend.orchestration.audit import AuditLog

NODES = ("ingestion", "extraction", "verification", "compliance", "risk_summary", "escalation", "assembly")


class InjectedFailure(RuntimeError):
    pass


class State(DealReviewState, total=False):
    trace: Annotated[list[str], operator.add]  # node order with the mode each ran in


@dataclass
class Context:
    """Everything a node needs that is not state: the model, the policy, the log, the output folder."""

    llm: StructuredLLM
    policy: Policy
    run_id: str
    meter: UsageMeter | None = None
    second_read: bool = True
    out_dir: Path | None = None
    fail_inject: str | None = None
    audit: AuditLog = field(default_factory=lambda: AuditLog(None))
    _mode: dict[str, str] = field(default_factory=dict)


# ------------------------------------------------------------------ nodes


def _extraction_mode(state: State) -> str:
    if open_evidence_requests(state) and state["attempts"]["evidence"] < MAX_EVIDENCE_ROUNDS:
        return "evidence"  # a request the one round left unanswered stays open, and its rule goes to a person
    if current_retry_requests(state) and state["attempts"]["extraction"] < MAX_EXTRACTION_RETRIES:
        return "retry"
    return "full"


def make_nodes(ctx: Context) -> dict[str, Callable[[State], dict[str, Any]]]:
    policy = ctx.policy
    rules = {r.id: r for r in policy.rules}
    needed = terms_needed_by(policy)

    def ingestion(state: State) -> dict[str, Any]:
        ctx._mode["ingestion"] = "ingest"
        return ingestion_node(state)  # type: ignore[arg-type,return-value]

    def extraction(state: State) -> dict[str, Any]:
        chunks, terms, att = state["chunks"], state.get("terms", []), dict(state["attempts"])
        agent = ExtractionAgent(ctx.llm, chunks)
        mode = _extraction_mode(state)
        ctx._mode["extraction"] = mode
        if mode == "evidence":
            att["evidence"] += 1
            asked = [(m, rules[m.subject_ref]) for m in open_evidence_requests(state)]
            replies = agent.answer_evidence(asked)
            return {"attempts": att, "messages": replies, "terms": apply_replies(terms, replies, chunks)}
        if mode == "retry":
            att["extraction"] += 1
            redone = {t.term_id: t for t in agent.retry(current_retry_requests(state))}
            return {"attempts": att, "terms": derive_tenor([redone.get(t.term_id, t) for t in terms])}
        terms = recover_missing(agent, agent.extract_all(), needed)
        return {"terms": terms, "errors": agent.failures}

    def verification(state: State) -> dict[str, Any]:
        n = state.get("check_pass", 0) + 1
        ctx._mode["verification"] = f"pass{n}"
        terms, msgs = verify_terms(
            state.get("terms", []), state["chunks"], n, len(state.get("messages", [])) + 1
        )
        return {"check_pass": n, "terms": terms, "messages": msgs}

    def compliance(state: State) -> dict[str, Any]:
        terms, chunks = state.get("terms", []), state["chunks"]
        if not terms:
            raise RuntimeError("no extracted terms to evaluate")
        if state["attempts"]["evidence"] < MAX_EVIDENCE_ROUNDS and not _asked(state):
            requests = plan_evidence_requests(policy, terms, len(state.get("messages", [])) + 1)
            if requests:
                ctx._mode["compliance"] = "request_evidence"
                return {"messages": requests}
        ctx._mode["compliance"] = "evaluate"
        replies = [m for m in state.get("messages", []) if m.kind == "EvidenceReply"]
        judge = ClauseJudge(ctx.llm, chunks, ctx.second_read)
        errors: list[AgentError] = []
        results = evaluate_policy(policy, terms, chunks, replies, judge, errors)
        return {"rule_results": results, "errors": errors}

    def risk_summary(state: State) -> dict[str, Any]:
        terms, results = state.get("terms", []), state.get("rule_results", [])
        gaps = find_gaps(terms, policy)
        risks, summary = RiskSummaryAgent(ctx.llm, state["chunks"]).run(policy, terms, results, gaps)
        return {"gaps": gaps, "risks": risks, "summary": summary}

    def escalation(state: State) -> dict[str, Any]:
        severity = {r.id: r.severity_if_fail for r in policy.rules}
        found = build_escalations(
            state.get("rule_results", []), state.get("risks", []), state.get("terms", []), severity
        )
        return {"escalations": _with_agent_failures(found, state.get("errors", []))}

    def assembly(state: State) -> dict[str, Any]:
        status = (
            "failed" if state.get("status") == "failed" else "partial" if state.get("errors") else "complete"
        )
        final = {**state, "status": status}
        report = build_report(final, ctx)
        if ctx.out_dir:
            ctx.out_dir.mkdir(parents=True, exist_ok=True)
            (ctx.out_dir / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return {"status": status}

    return {
        fn.__name__: fn
        for fn in (ingestion, extraction, verification, compliance, risk_summary, escalation, assembly)
    }  # type: ignore[misc]


def _asked(state: State) -> bool:
    return any(m.kind == "EvidenceRequest" for m in state.get("messages", []))


def _with_agent_failures(found: list[Escalation], errors: list[AgentError]) -> list[Escalation]:
    out = list(found)
    for e in errors:
        if e.node.startswith("compliance."):
            continue  # one rule's check failed: that rule already has its own escalation
        out.append(
            Escalation(
                escalation_id="", tier=REASON_TIER["AGENT_FAILURE"], reason_code="AGENT_FAILURE",
                target_ref=e.node, summary=f"{e.node} failed: {e.error_type}: {e.message[:200]}",
            )
        )  # fmt: skip
    out.sort(key=lambda x: x.tier)  # stable: the order built by build_escalations is kept inside a tier
    return [x.model_copy(update={"escalation_id": f"E-{i:02d}"}) for i, x in enumerate(out, start=1)]


# ------------------------------------------------------------------ the guard


def degraded(name: str, state: State, ctx: Context) -> dict[str, Any]:
    """What a failed node leaves behind: nothing invented, everything it owed flagged for a human."""
    if name == "ingestion":
        return {"status": "failed"}
    if name == "extraction":
        att = dict(state.get("attempts", {}))
        att["extraction"], att["evidence"] = MAX_EXTRACTION_RETRIES, MAX_EVIDENCE_ROUNDS  # stop both loops
        return {"attempts": att}
    if name == "compliance":
        return {
            "rule_results": [
                _result(r, "needs_human_review", f"{r.id} not evaluated: the compliance step failed.",
                        reason_codes=["AGENT_FAILURE"])
                for r in ctx.policy.rules
            ]
        }  # fmt: skip
    if name == "risk_summary":
        results = state.get("rule_results", [])
        risks = code_risks(ctx.policy, results)
        return {
            "risks": risks,
            "gaps": find_gaps(state.get("terms", []), ctx.policy),
            "summary": summary_without_model(ctx.policy, results, risks),
        }
    return {}


def guard(
    name: str, fn: Callable[[State], dict[str, Any]], ctx: Context
) -> Callable[[State], dict[str, Any]]:
    @functools.wraps(fn)
    def wrapper(state: State) -> dict[str, Any]:
        start, before = time.perf_counter(), ctx.audit.snapshot()
        ctx._mode.pop(name, None)
        error: Exception | None = None
        try:
            if ctx.fail_inject == name:
                raise InjectedFailure(f"failure injected into {name}")
            update = fn(state)
        except Exception as exc:  # noqa: BLE001 - the guard exists to catch everything but a killed process
            error = exc
            update = {
                "errors": [AgentError(node=name, error_type=type(exc).__name__, message=str(exc)[:500])],
                **degraded(name, state, ctx),
            }
        mode = ctx._mode.get(name, "")
        after = ctx.audit.snapshot()
        ctx.audit.write(
            run_id=ctx.run_id, node=name, mode=mode, status="error" if error else "ok",
            error=f"{type(error).__name__}: {str(error)[:300]}" if error else None,
            seconds=round(time.perf_counter() - start, 3), llm_calls=after[0] - before[0],
            input_tokens=after[1] - before[1], output_tokens=after[2] - before[2],
        )  # fmt: skip
        label = f"{name}:{mode}" if mode else name
        return {**update, "trace": [f"{label}:FAILED" if error else label]}

    return wrapper


# ------------------------------------------------------------------ routing


def _extraction_failed(state: State) -> bool:
    return any(e.node == "extraction" for e in state.get("errors", []))


def route_after_ingestion(state: State) -> str:
    return "assembly" if state.get("status") == "failed" or not state.get("chunks") else "extraction"


def route_after_verify(state: State) -> str:
    again = current_retry_requests(state) and state["attempts"]["extraction"] < MAX_EXTRACTION_RETRIES
    return "extraction" if again and not _extraction_failed(state) else "compliance"


def route_after_compliance(state: State) -> str:
    if state.get("rule_results"):
        return "risk_summary"
    return "extraction" if open_evidence_requests(state) else "risk_summary"


def build_graph(ctx: Context) -> StateGraph:
    g = StateGraph(State)
    for name, fn in make_nodes(ctx).items():
        g.add_node(name, typing.cast(Any, guard(name, fn, ctx)))
    g.add_edge(START, "ingestion")
    g.add_conditional_edges(
        "ingestion", route_after_ingestion, {"extraction": "extraction", "assembly": "assembly"}
    )
    g.add_edge("extraction", "verification")
    g.add_conditional_edges(
        "verification", route_after_verify, {"extraction": "extraction", "compliance": "compliance"}
    )
    g.add_conditional_edges(
        "compliance", route_after_compliance, {"extraction": "extraction", "risk_summary": "risk_summary"}
    )
    g.add_edge("risk_summary", "escalation")
    g.add_edge("escalation", "assembly")
    g.add_edge("assembly", END)
    return g


# ------------------------------------------------------------------ report and checkpoints


def build_report(state: Mapping[str, Any], ctx: Context) -> Report:
    inputs = state["inputs"]
    terms = state.get("terms", [])
    return Report(
        run=RunInfo(
            run_id=ctx.run_id,
            status=state.get("status", "partial"),  # type: ignore[arg-type]
            document=DocumentInfo(
                file=Path(inputs.file).name,
                sha256=inputs.sha256,
                pages=inputs.pages,
                chunks=inputs.chunks,
                splitter_coverage=inputs.splitter_coverage or 0.0,
            ),
            rule_set={"name": ctx.policy.rule_set, "version": ctx.policy.version},
            models={"main": getattr(ctx.llm, "model", "scripted")},
            usage=ctx.meter.total if ctx.meter else Usage(),
        ),
        deal_snapshot={t.key: t.value_text for t in terms if t.status != "missing" and t.value_text},
        extracted_terms=terms,
        compliance_matrix=state.get("rule_results", []),
        risk_register=state.get("risks", []),
        gaps=state.get("gaps", []),
        executive_summary=state.get("summary"),
        escalations=state.get("escalations", []),
        agent_messages=state.get("messages", []),
        errors=state.get("errors", []),
    )


def _model_classes() -> list[tuple[str, str]]:
    out = []
    for mod in (_models,):
        for name, obj in vars(mod).items():
            if isinstance(obj, type) and issubclass(obj, BaseModel) and obj.__module__ == mod.__name__:
                out.append((mod.__name__, name))
    return out


@contextmanager
def open_saver(db: Path) -> Iterator[SqliteSaver]:
    """SQLite checkpoints; the serializer only rebuilds the project's own models."""
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db, check_same_thread=False)
    try:
        yield SqliteSaver(conn, serde=JsonPlusSerializer(allowed_msgpack_modules=_model_classes()))
    finally:
        conn.close()


def new_run_id(sha256: str) -> str:
    return f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{sha256[:6]}"


def run_graph(
    ctx: Context,
    inputs: InputsMeta | None,
    saver: SqliteSaver,
    resume: bool = False,
) -> Report:
    """Run (or resume) one review. Never raises for an agent failure; returns a report with its status."""
    app = build_graph(ctx).compile(checkpointer=saver)
    cfg: Any = {"configurable": {"thread_id": ctx.run_id}, "recursion_limit": 60}
    if resume:
        final = app.invoke(None, cfg)
    else:
        final = app.invoke(
            {"inputs": inputs, "status": "running", "attempts": {"extraction": 0, "evidence": 0}}, cfg
        )
    return build_report(final, ctx)


__all__ = [
    "NODES",
    "Context",
    "InjectedFailure",
    "build_graph",
    "build_report",
    "new_run_id",
    "open_saver",
    "run_graph",
    "typing",
]
