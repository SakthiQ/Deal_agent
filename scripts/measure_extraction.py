"""Day 2 measurements: prompt size, then (with a key) tokens, time, recall and repeat-run variation.

    uv run python scripts/measure_extraction.py samples/normal_northwind --size-only
    uv run python scripts/measure_extraction.py samples/normal_northwind --runs 3

Without --size-only this makes real model calls and needs ANTHROPIC_API_KEY in .env.
Token counts for --size-only are an estimate (characters / 4); real counts come from the API.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from deal_review.agents.extraction import render_chunks
from deal_review.agents.ingestion import ingest
from deal_review.config import get_settings
from deal_review.domain.models import GoldCase
from deal_review.evaluation import score_terms
from deal_review.infrastructure.llm import UsageMeter, make_llm
from deal_review.orchestration.extract_verify import extract_and_verify

console = Console(width=140)
app = typer.Typer(add_completion=False)


@app.command()
def main(
    case_dir: Path,
    runs: Annotated[int, typer.Option(help="repeat runs, to see variation")] = 1,
    size_only: Annotated[bool, typer.Option(help="no model calls")] = False,
) -> None:
    doc = ingest(case_dir / "deal.pdf")
    doc_chars = len(render_chunks(doc.chunks))
    console.print(
        f"{case_dir.name}: {doc.pages} pages, {len(doc.chunks)} chunks, "
        f"{doc_chars:,} characters sent per call (about {doc_chars // 4:,} tokens, estimated); "
        f"six extraction calls = about {6 * doc_chars // 4:,} input tokens"
    )
    if size_only:
        return
    settings = get_settings()
    gold = GoldCase.model_validate(json.loads((case_dir / "expected.json").read_text("utf-8")))
    console.print(f"provider: {settings.provider}")
    table = Table(
        "run",
        "calls",
        "in tok",
        "out tok",
        "seconds",
        "cost",
        "recall",
        "wrong",
        "missed",
        "unverified",
        "retries",
    )
    for i in range(1, runs + 1):
        meter = UsageMeter(settings.price_in_per_mtok, settings.price_out_per_mtok)
        llm = make_llm(settings, meter)
        start = time.perf_counter()
        res = extract_and_verify(llm, doc.chunks)
        wall = time.perf_counter() - start
        sc = score_terms(gold, res.terms)
        u = meter.total
        table.add_row(
            str(i), str(u.llm_calls), f"{u.input_tokens:,}", f"{u.output_tokens:,}", f"{wall:.1f}",
            f"${u.cost_usd:.3f}" if meter.priced else "n/a",
            f"{sc.recall:.0%}", f"{sc.strict_recall:.0%}", str(len(sc.wrong_value)),
            str(len(sc.missed)), str(len(res.unverified)), str(res.retries_used),
        )  # fmt: skip
        console.print(
            f"run {i}: wrong {sc.wrong_value} missed {sc.missed} status {sc.wrong_status} "
            f"uncited {sc.uncited} unverified {sc.unverified} still-failing {res.unverified}"
        )
        if i == runs:
            json_path = case_dir / f"_last_run_{settings.provider}.json"
            json_path.write_text(
                json.dumps([t.model_dump() for t in res.terms], indent=1, default=str), encoding="utf-8"
            )
    console.print(table)


if __name__ == "__main__":
    app()
