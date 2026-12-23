"""Run or resume one review. The CLI and the API both call this."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.config import DEFAULT_POLICY, Settings
from backend.domain.models import InputsMeta, Report
from backend.domain.policy import load_policy
from backend.infrastructure.llm import UsageMeter, make_llm
from backend.orchestration.audit import AuditLog
from backend.orchestration.graph import Context, new_run_id, open_saver, run_graph

RULES_COPY = "rules.yaml"  # the rule set a run used, kept with its report


def prepare_run(doc: Path, runs_dir: Path) -> tuple[str, Path]:
    """Pick the run_id and folder for a document."""
    run_id = new_run_id(hashlib.sha256(doc.read_bytes()).hexdigest())
    return run_id, runs_dir / run_id


def review_file(
    doc: Path | None,
    folder: Path,
    run_id: str,
    settings: Settings,
    policy_path: Path = DEFAULT_POLICY,
    fail_inject: str | None = None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> Report:
    """Blocking. Writes report.json, audit_log.jsonl, rules.yaml and checkpoints.sqlite into `folder`.

    With no document, resumes the run whose checkpoints are already in `folder`, under the rules it was
    started with: half a review under one policy and half under another would mean nothing.
    """
    kept = folder / RULES_COPY
    if doc is None and kept.exists():
        policy_path = kept
    policy = load_policy(policy_path)  # a bad policy fails here, before any model call
    meter = UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)
    folder.mkdir(parents=True, exist_ok=True)
    if policy_path.resolve() != kept.resolve():
        kept.write_bytes(policy_path.read_bytes())
    inputs = None
    if doc is not None:
        inputs = InputsMeta(
            file=str(doc), sha256=hashlib.sha256(doc.read_bytes()).hexdigest(),
            policy_file=str(policy_path), policy_version=policy.version,
        )  # fmt: skip
    ctx = Context(
        llm=make_llm(settings, meter), policy=policy, run_id=run_id, meter=meter,
        second_read=settings.second_read, out_dir=folder, fail_inject=fail_inject,
        audit=AuditLog(folder / "audit_log.jsonl", meter, on_step),
    )  # fmt: skip
    with open_saver(folder / "checkpoints.sqlite") as saver:
        report = run_graph(ctx, inputs, saver, resume=doc is None)
    (folder / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
