"""Write samples/*/expected.json: the hand-labelled gold answers (PDR 22.4).

The labels below were written by reading the two agreements, then pointed at real chunk IDs
(found with scripts/find_chunks.py). tests/test_ingestion.py checks that every ID exists and
that both files validate against GoldCase, so a splitter change cannot silently orphan a label.

    uv run python scripts/write_expected.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from deal_review.domain.models import GoldCase

ROOT = Path(__file__).resolve().parents[1]


def t(status: str, value: Any = None, chunks: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    d: dict[str, Any] = {"status": status, "chunks": chunks or []}
    if value is not None:
        d["value"] = value
    d.update(extra)
    return d


def r(verdict: str, codes: list[str] | None = None, absence: bool = False) -> dict[str, Any]:
    return {"verdict": verdict, "reason_codes": codes or [], "absence": absence}


NORTHWIND: dict[str, Any] = {
    "case": "normal_northwind",
    "terms": {
        "G1.borrower": t("found", "Northwind Logistics LLC", ["p05-s2.2-p01"]),
        "G1.borrower_type": t("found", "operating_company", ["p05-s2.2-p01"]),
        "G1.lender": t("found", "Meridian Commercial Bank, N.A.", ["p05-s2.2-p01"]),
        "G1.agent": t("missing"),
        "G1.guarantor": t("missing"),
        "G1.facility_type": t("found", "term loan", ["p05-s2.1-p01"]),
        "G1.loan_amount": t("found", 5000000, ["p05-s2.1-p01"], value_text_alternatives=["$5,000,000"]),
        "G1.currency": t("found", "USD", ["p05-s2.6-p01"]),
        "G2.signing_date": t("found", "2026-03-15", ["p01-para02"]),
        "G2.effective_date": t("found", "2026-04-01", ["p02-s1.1-p10"]),
        "G2.maturity_date": t("found", "2031-04-01", ["p07-s4.1-p01"]),
        "G2.tenor_months": t("found", 60, ["p07-s4.1-p01"]),
        "G2.availability_period": t("found", "single drawing on the Effective Date", ["p05-s2.3-p01"]),
        "G3.benchmark": t("found", "Term SOFR", ["p06-s3.1-c(a)"]),
        "G3.margin": t("found", 2.75, ["p06-s3.1-c(a)", "p19-sch1-p03"], value_text_alternatives=["2.75%"]),
        "G3.default_rate": t("found", 2.0, ["p06-s3.2-p01"]),
        "G3.fees": t("found", "1.00% upfront fee", ["p06-s3.3-p01"]),
        "G3.interest_period": t("found", "one month", ["p03-s1.1-p16"]),
        "G4.max_leverage_ratio": t("found", 3.5, ["p11-s7.1-c(a)"], schedule=[3.5, 3.25]),
        "G4.min_dscr": t("found", 1.3, ["p11-s7.1-c(b)"]),
        "G4.min_liquidity": t("found", 750000, ["p11-s7.1-c(c)"]),
        "G4.reporting_days_quarterly": t("found", 60, ["p11-s7.2-c(a)"]),
        "G4.negative_covenants": t("found", chunks=["p11-s7.3-p01"]),
        "G5.collateral_description": t("found", "Equipment and Receivables", ["p13-s8.1-p01"]),
        "G5.collateral_perfection": t("found", "UCC-1 financing statement", ["p13-s8.2-p01"]),
        "G5.collateral_value": t("found", 8000000, ["p13-s8.3-p01"]),
        "G6.conditions_precedent": t("found", chunks=["p08-s5.1-p01"]),
        "G6.kyc_aml_condition": t("found", chunks=["p08-s5.1-c(f)"]),
        "G6.events_of_default": t("found", chunks=["p15-s9.1-p01"]),
        "G6.cross_default": t("found", chunks=["p15-s9.1-c(f)"]),
        "G6.change_of_control": t("found", chunks=["p15-s9.1-c(h)"]),
        "G6.governing_law": t("found", "New York", ["p17-s10.3-p01"]),
        "G6.jurisdiction": t("found", "courts of New York County", ["p17-s10.4-p01"]),
        "G6.exclusions": t("found", chunks=["p13-s8.4-p01"]),
    },
    "rules": {
        "CR-01": r("pass"),
        "CR-02": r("pass"),
        "CR-03": r("pass"),
        "CR-04": r("pass"),
        "CR-05": r("pass"),
        "CR-06": r("pass"),
        "CR-07": r("pass"),
        "CR-08": r("fail"),
        "CR-09": r("pass"),
        "CR-10": r("pass"),
        "CR-11": r("pass"),  # not applicable: the borrower is an operating company
        "CR-12": r("pass"),
    },
    "planted_issues": [
        {
            "id": "PI-1",
            "description": "Quarterly financials are due in 60 days; policy allows at most 45.",
            "expect": {"rule_id": "CR-08", "verdict": "fail"},
        }
    ],
    "recommendation": "approve_with_conditions",
    "clear_items": [f"CR-{i:02d}" for i in (1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12)],
}

HARBOR: dict[str, Any] = {
    "case": "edge_harborpoint",
    "terms": {
        "G1.borrower": t("found", "Harbor Point Holdings SPV LLC", ["p05-s2.2-p01"]),
        "G1.borrower_type": t("found", "spv", ["p05-s2.2-p01"]),
        "G1.lender": t("found", "Lakeshore Credit Bank, N.A.", ["p05-s2.2-p01"]),
        "G1.agent": t("missing"),
        "G1.guarantor": t("missing"),
        "G1.facility_type": t("found", "bridge loan", ["p05-s2.1-p01"]),
        "G1.loan_amount": t("found", 12000000, ["p05-s2.1-p01"], value_text_alternatives=["$12,000,000"]),
        "G1.currency": t("found", "USD", ["p02-s1.1-p07"]),
        "G2.signing_date": t("found", "2026-05-20", ["p01-para02"]),
        "G2.effective_date": t("found", "2026-06-30", ["p02-s1.1-p05"]),
        "G2.maturity_date": t("found", "2035-06-30", ["p07-s4.1-p01"]),
        "G2.tenor_months": t("found", 108, ["p07-s4.1-p01"]),
        "G2.availability_period": t("found", "single drawing on the Closing Date", ["p05-s2.3-p01"]),
        "G3.benchmark": t("found", "Term SOFR", ["p06-s3.1-c(a)"]),
        "G3.margin": t("conflicting", chunks=["p06-s3.1-c(a)", "p18-sch1-p03"], values=[3.25, 3.75]),
        "G3.default_rate": t("found", 2.0, ["p06-s3.2-p01"]),
        "G3.fees": t("found", "1.50% upfront fee", ["p06-s3.3-p01"]),
        "G3.interest_period": t("found", "one month", ["p02-s1.1-p13"]),
        "G4.max_leverage_ratio": t("found", 4.0, ["p11-s7.1-c(a)"]),
        "G4.min_dscr": t("found", 1.25, ["p11-s7.1-c(b)"]),
        "G4.min_liquidity": t("ambiguous", chunks=["p11-s7.1-c(c)"]),
        "G4.reporting_days_quarterly": t("found", 45, ["p11-s7.2-c(a)"]),
        "G4.negative_covenants": t("found", chunks=["p11-s7.3-p01"]),
        "G5.collateral_description": t("found", "Mortgage on the Harbor Point property", ["p13-s8.1-p01"]),
        "G5.collateral_perfection": t("found", "Mortgage recorded at closing", ["p13-s8.2-p01"]),
        "G5.collateral_value": t("ambiguous", chunks=["p13-s8.3-p01"]),
        "G6.conditions_precedent": t("found", chunks=["p08-s5.1-p01"]),
        "G6.kyc_aml_condition": t("found", chunks=["p08-s5.1-c(f)"]),
        "G6.events_of_default": t("found", chunks=["p14-s9.1-p01"]),
        "G6.cross_default": t("missing"),
        "G6.change_of_control": t("found", chunks=["p14-s9.1-c(f)"]),
        "G6.governing_law": t("missing"),
        "G6.jurisdiction": t("missing"),
        "G6.exclusions": t("found", chunks=["p13-s8.4-p01"]),
    },
    "rules": {
        "CR-01": r("needs_human_review", ["MISSING_REQUIRED"]),
        "CR-02": r("pass"),
        "CR-03": r("pass"),
        "CR-04": r("fail"),
        "CR-05": r("needs_human_review", ["CONFLICT"]),
        "CR-06": r("pass"),
        "CR-07": r("fail", absence=True),
        "CR-08": r("pass"),
        "CR-09": r("fail", absence=True),
        "CR-10": r("pass"),
        "CR-11": r("fail", absence=True),
        "CR-12": r("pass"),
    },
    "planted_issues": [
        {
            "id": "PI-1",
            "description": "SPV borrower with no guarantor anywhere.",
            "expect": {"rule_id": "CR-11", "verdict": "fail", "priority": "Critical"},
        },
        {
            "id": "PI-2",
            "description": "Margin is 3.25% in Section 3.1(a) and 3.75% in Schedule 1.",
            "expect": {"rule_id": "CR-05", "verdict": "needs_human_review", "reason_code": "CONFLICT"},
        },
        {
            "id": "PI-3",
            "description": "Maturity is nine years after closing; policy allows at most seven.",
            "expect": {"rule_id": "CR-04", "verdict": "fail"},
        },
        {
            "id": "PI-4",
            "description": "No cross-default clause; the evidence round must confirm absence.",
            "expect": {"rule_id": "CR-07", "verdict": "fail", "absence": True, "evidence_round": True},
        },
        {
            "id": "PI-5",
            "description": "No governing-law clause; 'governing documents' is a decoy.",
            "expect": {"rule_id": "CR-09", "verdict": "fail", "absence": True, "evidence_round": True},
        },
        {
            "id": "PI-6",
            "description": "Collateral value is 'to be determined by appraisal'.",
            "expect": {
                "rule_id": "CR-01",
                "verdict": "needs_human_review",
                "reason_code": "MISSING_REQUIRED",
            },
        },
        {
            "id": "PI-7",
            "description": "Liquidity covenant is only 'commercially reasonable efforts'.",
            "expect": {"term": "G4.min_liquidity", "status": "ambiguous"},
        },
    ],
    "recommendation": "decline",
    "clear_items": ["CR-02", "CR-03", "CR-06", "CR-08", "CR-10", "CR-12"],
}

if __name__ == "__main__":
    for data in (NORTHWIND, HARBOR):
        GoldCase.model_validate(data)
        path = ROOT / "samples" / data["case"] / "expected.json"
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print("wrote", path.relative_to(ROOT))
