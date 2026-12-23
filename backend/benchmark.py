"""Run the labelled samples, several times if asked, and say how accurate and how stable the result is.

One run of a sampled model proves little: the same document can score differently twice. All runs share one
process, so they also share the rate limiter and can go side by side without breaking a free tier's limits.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Any

from backend.config import PROJECT_DIR, Settings
from backend.domain.models import GoldCase, Report
from backend.evaluation import ReportScore, score_report
from backend.orchestration.service import prepare_run, review_file

SAMPLES = PROJECT_DIR / "samples"
Reviewer = Callable[[Path, Path, str, Settings], Report]


@dataclass
class Scored:
    case: str
    run_id: str
    report: Report
    score: ReportScore


def labelled_cases() -> list[str]:
    return sorted(p.parent.name for p in SAMPLES.glob("*/expected.json") if (p.parent / "deal.pdf").exists())


def run_cases(
    cases: list[str], repeat: int, out: Path, settings: Settings, review: Reviewer = review_file
) -> list[Scored]:
    """`repeat` rounds; inside a round the cases run at the same time."""
    done: list[Scored] = []

    def one(case: str, n: int) -> Scored:
        doc = SAMPLES / case / "deal.pdf"
        gold = GoldCase.model_validate_json((SAMPLES / case / "expected.json").read_text("utf-8"))
        folder = out / f"{case}-{n}"
        report = review(doc, folder, prepare_run(doc, out)[0], settings)
        return Scored(case, folder.name, report, score_report(report, gold))

    for n in range(1, repeat + 1):
        with ThreadPoolExecutor(max_workers=len(cases)) as pool:
            done += pool.map(lambda c, n=n: one(c, n), cases)  # type: ignore[misc]
    return done


def summarise(runs: list[Scored]) -> list[dict[str, Any]]:
    """One row per case: the range over its runs, and the rules whose verdict was not the same every time."""
    rows = []
    for case in dict.fromkeys(r.case for r in runs):
        mine = [r for r in runs if r.case == case]
        verdicts: dict[str, Counter[str]] = {}
        for r in mine:
            for res in r.report.compliance_matrix:
                verdicts.setdefault(res.rule_id, Counter())[res.verdict] += 1
        right = [len(r.score.rules_right) for r in mine]
        rows.append(
            {
                "case": case,
                "runs": len(mine),
                "rules_total": mine[0].score.rules_total,
                "rules_right": right,
                "recall": [round(r.score.terms.recall, 3) for r in mine],
                "recall_right_clause": [round(r.score.terms.strict_recall, 3) for r in mine],
                "wrong_status": [r.score.terms.wrong_status for r in mine],
                "wrong_values": [r.score.terms.wrong_value for r in mine],
                "unsafe": [r.score.unsafe for r in mine],
                "recommendation_right": sum(r.score.recommendation_ok for r in mine),
                "status": [r.score.status for r in mine],
                "unstable_rules": sorted(k for k, v in verdicts.items() if len(v) > 1),
                "mean_calls": round(mean(r.report.run.usage.llm_calls for r in mine), 1),
                "mean_input_tokens": round(mean(r.report.run.usage.input_tokens for r in mine)),
                "mismatches": [r.score.rules_wrong for r in mine],
            }
        )
    return rows


def write_summary(rows: list[dict[str, Any]], out: Path, model: str) -> Path:
    path = out / "benchmark.json"
    path.write_text(json.dumps({"model": model, "cases": rows}, indent=2) + "\n", encoding="utf-8")
    return path
