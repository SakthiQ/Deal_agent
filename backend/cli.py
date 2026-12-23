"""Command-line entry point: `uv run deal-review --help`."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from agents.prompts import PROMPT_NAMES, load_prompt
from backend.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from backend.domain.models import GoldCase, Report
from backend.domain.policy import load_policy, names_in
from backend.domain.taxonomy import GROUP_NAMES, TERMS
from backend.orchestration.graph import NODES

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
    from backend.infrastructure.llm import LLMError, make_llm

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
    from backend.domain.policy import PolicyError
    from backend.infrastructure.llm import LLMError
    from backend.orchestration.service import prepare_run, review_file

    def stop(message: str, code: int = 2) -> typer.Exit:
        console.print(f"[red]{message}[/red]")
        return typer.Exit(code)

    settings = get_settings()
    if fail_inject and fail_inject not in NODES:
        raise stop(f"--fail-inject must be one of: {', '.join(NODES)}")
    if resume:
        run_id, folder = resume, out or settings.runs_dir / resume
        if not (folder / "checkpoints.sqlite").exists():
            raise stop(f"No checkpoints for {run_id} in {folder}.")
    elif doc is None:
        raise stop("Give --doc, or --resume <run_id>.")
    elif not doc.exists():
        raise stop(f"{doc} not found.")
    else:
        run_id, folder = prepare_run(doc, settings.runs_dir)
        folder = out or folder
    try:
        report = review_file(None if resume else doc, folder, run_id, settings, rules, fail_inject)
    except (LLMError, PolicyError, OSError) as exc:
        raise stop(str(exc), 1) from exc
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
    from backend.evaluation import score_report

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


@app.command()
def benchmark(
    case: list[str] = typer.Option(
        [], "--case", help="A folder under samples/. Default: every labelled one."
    ),
    repeat: int = typer.Option(1, "--repeat", min=1, max=10, help="Runs per case, to see how stable it is."),
    out: Path | None = typer.Option(None, "--out", help="Folder for the reports and benchmark.json."),
) -> None:
    """Run the labelled samples side by side and score them. Uses model quota: about 20 calls a run."""
    from backend.benchmark import labelled_cases, run_cases, summarise, write_summary

    settings = get_settings()
    cases = case or labelled_cases()
    unknown = sorted(set(cases) - set(labelled_cases()))
    if unknown:
        console.print(f"[red]No labelled sample called {unknown}. There are: {labelled_cases()}[/red]")
        raise typer.Exit(2)
    if settings.cache_enabled:
        console.print("[red]Turn DEAL_CACHE_ENABLED off first: cached answers measure nothing.[/red]")
        raise typer.Exit(2)
    folder = out or settings.runs_dir / "benchmark"
    folder.mkdir(parents=True, exist_ok=True)
    runs = run_cases(cases, repeat, folder, settings)
    rows = summarise(runs)
    table = Table(
        "case",
        "rules right",
        "term recall",
        "right clause",
        "recommendation",
        "wrongly passed",
        "unstable",
        "calls",
    )
    for r in rows:
        table.add_row(
            r["case"], ", ".join(f"{n}/{r['rules_total']}" for n in r["rules_right"]),
            ", ".join(f"{x:.0%}" for x in r["recall"]),
            ", ".join(f"{x:.0%}" for x in r["recall_right_clause"]),
            f"{r['recommendation_right']}/{r['runs']} right",
            str(sum(len(u) for u in r["unsafe"])), ", ".join(r["unstable_rules"]) or "none",
            str(r["mean_calls"]),
        )  # fmt: skip
    console.print(table)
    for r in rows:
        for n, wrong in enumerate(r["mismatches"], start=1):
            for w in wrong:
                console.print(f"{r['case']} run {n}: {w}")
    console.print(f"written to {write_summary(rows, folder, runs[0].report.run.models['main'])}")


@app.command("db-setup")
def db_setup() -> None:
    """Create the tables in Neon Postgres that keep reviews. Safe to run again."""
    from backend.infrastructure.runs_db import create_tables

    settings = get_settings()
    url = settings.database_url_unpooled or settings.database_url
    if not url:
        console.print("[red]DATABASE_URL is not set. Run: npx neon@latest deploy[/red]")
        raise typer.Exit(2)
    create_tables(url.get_secret_value())
    console.print("Tables ready: deal_runs, deal_run_steps, deal_decisions")


if __name__ == "__main__":
    app()
