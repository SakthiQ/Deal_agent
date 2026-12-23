"""The benchmark's arithmetic, on saved reports (no model calls)."""

from pathlib import Path

from backend.benchmark import SAMPLES, labelled_cases, run_cases, summarise, write_summary
from backend.config import Settings
from backend.domain.models import Report


def saved(case: str) -> Report:
    return Report.model_validate_json((SAMPLES / case / "sample_output" / "report.json").read_text("utf-8"))


def test_every_sample_with_labels_is_a_case() -> None:
    assert labelled_cases() == ["edge_harborpoint", "normal_northwind", "public_edgar"]


def test_repeat_runs_report_the_spread_and_the_rules_that_changed(tmp_path: Path) -> None:
    seen = []

    def review(doc, folder, run_id, settings):
        rep = saved(doc.parent.name)
        seen.append(folder.name)
        if folder.name == "normal_northwind-2":  # the second run disagrees on one rule
            rule = rep.compliance_matrix[0]
            rule.verdict = "fail" if rule.verdict == "pass" else "pass"
        return rep

    runs = run_cases(["normal_northwind", "edge_harborpoint"], 2, tmp_path, Settings(_env_file=None), review)
    assert sorted(seen) == [
        "edge_harborpoint-1",
        "edge_harborpoint-2",
        "normal_northwind-1",
        "normal_northwind-2",
    ]
    rows = {r["case"]: r for r in summarise(runs)}
    assert rows["normal_northwind"]["unstable_rules"] == ["CR-01"]
    assert rows["edge_harborpoint"]["unstable_rules"] == [] and rows["edge_harborpoint"]["runs"] == 2
    assert write_summary(list(rows.values()), tmp_path, "m").exists()
