"""Compare a report.json with the hand-labelled expected.json: rules, recommendation, escalations, terms.

uv run python scripts/score_report.py runs/d3_harbor/report.json samples/edge_harborpoint/expected.json
"""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from deal_review.domain.models import GoldCase, Report
from deal_review.evaluation import score_terms

console = Console(width=140)


def main(report_path: Path, expected_path: Path) -> None:
    rep = Report.model_validate_json(report_path.read_text("utf-8"))
    gold = GoldCase.model_validate(json.loads(expected_path.read_text("utf-8")))
    got = {r.rule_id: r for r in rep.compliance_matrix}
    t = Table("rule", "expected", "got", "reasons", "match")
    right = 0
    for rid, g in gold.rules.items():
        r = got[rid]
        ok = r.verdict == g.verdict and set(g.reason_codes) <= set(r.reason_codes)
        if g.absence and r.verdict == "fail":
            ok = ok and r.absence is not None
        right += ok
        t.add_row(rid, g.verdict + (" " + ",".join(g.reason_codes) if g.reason_codes else ""), r.verdict,
                  ",".join(r.reason_codes), "yes" if ok else "[red]NO[/red]")  # fmt: skip
    console.print(t)
    s = rep.executive_summary
    rec_ok = s is not None and s.recommendation == gold.recommendation
    console.print(f"rules matching gold: {right}/{len(gold.rules)}")
    console.print(f"recommendation: {s.recommendation if s else None} (expected {gold.recommendation}) "
                  f"{'ok' if rec_ok else 'MISMATCH'}")  # fmt: skip
    expected_review = {rid for rid, g in gold.rules.items() if g.verdict != "pass"}
    expected_esc = {e.target_ref for e in rep.escalations if e.target_ref in expected_review}
    false_esc = [
        f"{e.reason_code}:{e.target_ref}" for e in rep.escalations if e.target_ref not in expected_review
    ]
    console.print(f"escalations: {len(rep.escalations)} total, {len(expected_esc)} on expected rules, "
                  f"{len(false_esc)} not on a rule the gold labels flag: {false_esc}")  # fmt: skip
    ex = [m for m in rep.agent_messages if m.kind == "EvidenceReply"]
    console.print(f"evidence round: {len(ex)} replies; retries: "
                  f"{sum(1 for m in rep.agent_messages if m.kind == 'RetryRequest')}")  # fmt: skip
    sc = score_terms(gold, rep.extracted_terms)
    console.print(f"terms: recall {sc.recall:.0%} (strict {sc.strict_recall:.0%}), wrong {sc.wrong_value}, "
                  f"missed {sc.missed}, status {sc.wrong_status}, unverified {sc.unverified}")  # fmt: skip
    u = rep.run.usage
    console.print(
        f"usage: {u.llm_calls} calls, {u.input_tokens:,} in, {u.output_tokens:,} out, {u.seconds:.0f}s model"
    )


if __name__ == "__main__":
    typer.run(main)
