"""Run one review from code (the backend uses this; the CLI has the same steps inline)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from deal_review.config import DEFAULT_POLICY, Settings
from deal_review.domain.models import InputsMeta, Report
from deal_review.domain.policy import load_policy
from deal_review.infrastructure.llm import UsageMeter, make_llm
from deal_review.orchestration.audit import AuditLog
from deal_review.orchestration.graph import Context, new_run_id, open_saver, run_graph


def prepare_run(doc: Path, runs_dir: Path) -> tuple[str, Path]:
    """Pick the run_id and folder for a document."""
    run_id = new_run_id(hashlib.sha256(doc.read_bytes()).hexdigest())
    return run_id, runs_dir / run_id


def review_file(
    doc: Path,
    folder: Path,
    run_id: str,
    settings: Settings,
    policy_path: Path = DEFAULT_POLICY,
    fail_inject: str | None = None,
) -> Report:
    """Blocking. Writes report.json, audit_log.jsonl and checkpoints.sqlite into `folder`."""
    policy = load_policy(policy_path)
    meter = UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)
    folder.mkdir(parents=True, exist_ok=True)
    inputs = InputsMeta(
        file=str(doc), sha256=hashlib.sha256(doc.read_bytes()).hexdigest(),
        policy_file=str(policy_path), policy_version=policy.version,
    )  # fmt: skip
    ctx = Context(
        llm=make_llm(settings, meter), policy=policy, run_id=run_id, meter=meter,
        second_read=settings.second_read, out_dir=folder, fail_inject=fail_inject,
        audit=AuditLog(folder / "audit_log.jsonl", meter),
    )  # fmt: skip
    with open_saver(folder / "checkpoints.sqlite") as saver:
        report = run_graph(ctx, inputs, saver)
    (folder / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
