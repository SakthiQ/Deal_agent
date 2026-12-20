"""Command-line entry point: `uv run deal-review --help`."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from deal_review.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from deal_review.domain.models import GoldCase, InputsMeta, Report
from deal_review.domain.policy import load_policy, names_in
from deal_review.domain.taxonomy import GROUP_NAMES, TERMS
from deal_review.orchestration.graph import NODES
from deal_review.prompts import PROMPT_NAMES, load_prompt

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Multi-agent deal review pipeline.")
console = Console()


@app.command()
def validate(policy: Path = typer.Option(DEFAULT_POLICY, help="Policy YAML to check.")) -> None:
    """Check that the policy, term list and prompts load and agree with each other."""
    pol = load_policy(policy)
    used = {k for r in pol.rules for k in r.requires}
    conditional = {k for r in pol.rules if r.applies_if for k in names_in(r.applies_if)} - used
    table = Table(title=f"{pol.rule_set} v{pol.version}")
    for col in ("Rule", "Type", "Check", "Needs", "Score if fail"):
        table.add_column(col)
    for r in pol.rules:
        table.add_row(r.id, r.type, r.check, ", ".join(r.requires), str(r.fail_score))
    console.print(table)
    console.print(
        f"Terms: {len(TERMS)} in {len(GROUP_NAMES)} groups; {len(used | conditional)} used by rules "
        f"({len(used)} in requires, {len(conditional)} only in applies_if: {', '.join(sorted(conditional))})."
    )
    for name in PROMPT_NAMES:
        version, body = load_prompt(name)
        console.print(f"Prompt {name} {version}: {len(body.split())} words")
    console.print("[green]OK[/green]")


@app.command()
def schema(
    out_dir: Path = typer.Option(PROJECT_DIR / "schemas", help="Where to write the JSON Schemas."),
) -> None:
    """Export the JSON Schemas of report.json and expected.json from the Pydantic models."""
    out_dir.mkdir(parents=True, exist_ok=True)
    models: dict[str, type[BaseModel]] = {"report": Report, "expected": GoldCase}
    for name, model in models.items():
        path = out_dir / f"{name}.schema.json"
        path.write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")
        console.print(f"wrote {path.relative_to(PROJECT_DIR) if path.is_relative_to(PROJECT_DIR) else path}")


@app.command()
def smoke() -> None:
    """One structured-output call to the configured model (DEAL_PROVIDER; needs its key in .env)."""
    from deal_review.infrastructure.llm import LLMError, make_llm

    class Margin(BaseModel):
        value_text: str
        percent: float

    settings = get_settings()
    try:
        llm = make_llm(settings)
        result = llm.invoke(
            "Text: 'The Applicable Margin is two hundred seventy-five basis points (2.75%).' "
            "Return value_text exactly as written and the margin in percent.",
            Margin,
            purpose="smoke",
        )
    except LLMError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print(result)
    if abs(result.percent - 2.75) > 1e-6:
        console.print("[red]Unexpected answer.[/red]")
        raise typer.Exit(1)
    console.print(f"[green]OK[/green] structured output via {settings.provider}")


@app.command()
def run(
    doc: Path | None = typer.Option(None, "--doc", help="The agreement (PDF, DOCX, Markdown)."),
    rules: Path = typer.Option(DEFAULT_POLICY, "--rules", help="The credit policy YAML."),
    out: Path | None = typer.Option(None, "--out", help="Folder for the run's files."),
    fail_inject: str | None = typer.Option(
        None, "--fail-inject", help="Make one node fail on purpose: " + ", ".join(NODES) + "."
    ),
    resume: str | None = typer.Option(None, "--resume", help="Resume a killed run by its run_id."),
) -> None:
    """Review one agreement against a policy; writes report.json, audit_log.jsonl and checkpoints."""
    import hashlib

    from deal_review.infrastructure.llm import LLMError, UsageMeter, make_llm
    from deal_review.orchestration.audit import AuditLog
    from deal_review.orchestration.graph import Context, new_run_id, open_saver, run_graph

    settings = get_settings()
    if fail_inject and fail_inject not in NODES:
        console.print(f"[red]--fail-inject must be one of: {', '.join(NODES)}[/red]")
        raise typer.Exit(2)
    if not resume and not doc:
        console.print("[red]Give --doc, or --resume <run_id>.[/red]")
        raise typer.Exit(2)
    policy = load_policy(rules)  # a bad policy fails here, before any model call
    meter = UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)
    inputs = None
    if resume:
        run_id = resume
        folder = out or settings.runs_dir / run_id
        if not (folder / "checkpoints.sqlite").exists():
            console.print(f"[red]No checkpoints for {run_id} in {folder}.[/red]")
            raise typer.Exit(2)
    else:
        assert doc is not None
        if not doc.exists():
            console.print(f"[red]{doc} not found.[/red]")
            raise typer.Exit(2)
        sha = hashlib.sha256(doc.read_bytes()).hexdigest()
        run_id = new_run_id(sha)
        folder = out or settings.runs_dir / run_id
        inputs = InputsMeta(file=str(doc), sha256=sha, policy_file=str(rules), policy_version=policy.version)
    folder.mkdir(parents=True, exist_ok=True)
    ctx = Context(
        llm=make_llm(settings, meter), policy=policy, run_id=run_id, meter=meter,
        second_read=settings.second_read, out_dir=folder, fail_inject=fail_inject,
        audit=AuditLog(folder / "audit_log.jsonl", meter),
    )  # fmt: skip
    try:
        with open_saver(folder / "checkpoints.sqlite") as saver:
            report = run_graph(ctx, inputs, saver, resume=bool(resume))
    except LLMError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    (folder / "report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"run {report.run.run_id}: [bold]{report.run.status}[/bold]")
    for err in report.errors:
        console.print(f"[yellow]{err.node} failed: {err.error_type}: {err.message[:120]}[/yellow]")
    table = Table("rule", "verdict", "reasons", "why")
    for r in report.compliance_matrix:
        table.add_row(r.rule_id, r.verdict, ",".join(r.reason_codes), r.rationale[:70])
    console.print(table)
    s = report.executive_summary
    if s:
        console.print(
            f"recommendation: [bold]{s.recommendation}[/bold]"
            + (f" (capped: {s.cap_reason})" if s.recommendation_capped else "")
        )
    console.print(
        f"{len(report.escalations)} escalations, {len(report.agent_messages)} agent messages, "
        f"written to {folder / 'report.json'}"
    )


@app.command("eval")
def eval_cmd(
    report: Path = typer.Option(..., "--report", help="A report.json from a run."),
    expected: Path = typer.Option(..., "--expected", help="The hand-written expected.json for that case."),
) -> None:
    """Compare a finished report with the gold labels. Makes no model calls."""
    from deal_review.evaluation import score_report

    rep = Report.model_validate_json(report.read_text("utf-8"))
    gold = GoldCase.model_validate(json.loads(expected.read_text("utf-8")))
    sc = score_report(rep, gold)
    t = sc.terms
    console.print(f"status: {sc.status}")
    console.print(f"rules matching gold: {len(sc.rules_right)}/{sc.rules_total}")
    for w in sc.rules_wrong:
        console.print(f"  [red]{w}[/red]")
    console.print(
        f"recommendation: {sc.recommendation} (expected {sc.recommendation_expected}) "
        + ("[green]ok[/green]" if sc.recommendation_ok else "[red]MISMATCH[/red]")
    )
    console.print(
        f"escalations: {sc.escalations}, of which {len(sc.false_escalations)} on clear-pass rules: "
        f"{sc.false_escalations}"
    )
    console.print(f"evidence replies: {sc.evidence_replies}, retry requests: {sc.retries}")
    console.print(
        f"terms: recall {t.recall:.0%} (strict {t.strict_recall:.0%}), wrong values {t.wrong_value}, "
        f"missed {t.missed}, unverified {t.unverified}"
    )
    u = rep.run.usage
    console.print(f"usage: {u.llm_calls} calls, {u.input_tokens:,} in, {u.output_tokens:,} out")


if __name__ == "__main__":
    app()
