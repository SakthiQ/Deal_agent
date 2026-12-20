"""Command-line entry point: `uv run deal-review --help`."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from deal_review.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from deal_review.domain.models import GoldCase, Report
from deal_review.domain.policy import load_policy, names_in
from deal_review.domain.taxonomy import GROUP_NAMES, TERMS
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
    """One structured-output call to the main model (needs ANTHROPIC_API_KEY in .env)."""
    from langchain_anthropic import ChatAnthropic

    class Margin(BaseModel):
        value_text: str
        percent: float

    settings = get_settings()
    if settings.anthropic_api_key is None:
        console.print("[red]ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.[/red]")
        raise typer.Exit(1)
    llm = ChatAnthropic(
        model_name=settings.main_model,
        temperature=settings.temperature,
        api_key=settings.anthropic_api_key,
        timeout=settings.request_timeout_s,
        max_retries=0,
        stop=None,
    ).with_structured_output(Margin)
    result = llm.invoke(
        "Text: 'The Applicable Margin is two hundred seventy-five basis points (2.75%).' "
        "Return value_text exactly as written and the margin in percent."
    )
    console.print(result)
    if not isinstance(result, Margin) or abs(result.percent - 2.75) > 1e-6:
        console.print("[red]Unexpected answer.[/red]")
        raise typer.Exit(1)
    console.print(f"[green]OK[/green] structured output from {settings.main_model}")


if __name__ == "__main__":
    app()
