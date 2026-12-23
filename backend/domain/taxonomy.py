"""The 34 terms the extraction agent looks for (PDR §22.1).

Each term has a key (used in rule expressions) and a term ID "<group>.<key>"
(used in state and reports). The type decides how value_text is normalized
by code; the model never converts values itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

TermType = Literal[
    "money", "percent", "ratio", "duration", "duration_days", "date", "enum", "party", "text", "clause"
]

GROUP_NAMES: dict[str, str] = {
    "G1": "Parties and deal",
    "G2": "Dates and tenor",
    "G3": "Pricing",
    "G4": "Covenants",
    "G5": "Security",
    "G6": "Legal",
}


_CUES: dict[str, tuple[str, ...]] = {
    "borrower": ("borrower",),
    "lender": ("lender", "bank"),
    "agent": ("agent",),
    "guarantor": ("guarant",),
    "facility_type": ("loan", "facility"),
    "loan_amount": ("loan", "commitment", "principal"),
    "currency": ("dollar", "currency", "lawful money"),
    "signing_date": ("dated", "entered into", "as of"),
    "effective_date": ("effective", "closing"),
    "maturity_date": ("matur", "final payment"),
    "tenor_months": ("term", "tenor", "matur"),
    "availability_period": ("availab", "draw"),
    "benchmark": ("interest", "benchmark", "rate"),
    "margin": ("margin",),
    "default_rate": ("default",),
    "fees": ("fee",),
    "interest_period": ("interest period",),
    "max_leverage_ratio": ("leverage",),
    "min_dscr": ("coverage",),
    "min_liquidity": ("liquid",),
    "reporting_days_quarterly": ("quarter",),
    "collateral_value": ("collateral", "apprais"),
    # not "laws of": a borrower is also "organized under the laws of" some state
    "governing_law": ("governed by", "governing law", "construed"),
    "jurisdiction": ("jurisdiction", "court"),
}


@dataclass(frozen=True)
class TermSpec:
    group: str
    key: str
    type: TermType
    definition: str
    schedule_allowed: bool = False
    enum_values: tuple[str, ...] = ()
    notes: str = ""

    @property
    def cues(self) -> tuple[str, ...]:
        """Lower-case word starts a clause must use before code accepts it as stating this term."""
        return _CUES.get(self.key, (self.key.replace("_", " "),))

    @property
    def term_id(self) -> str:
        return f"{self.group}.{self.key}"


TERMS: tuple[TermSpec, ...] = (
    # G1 Parties and deal
    TermSpec("G1", "borrower", "party", "The legal name of the borrower."),
    TermSpec(
        "G1",
        "borrower_type",
        "enum",
        "What kind of entity the borrower is.",
        enum_values=("operating_company", "spv", "other"),
        notes="'spv' if the borrower is described as a special purpose or single purpose entity, "
        "or a holding vehicle. A legal form alone (LLC, corporation) does not say which kind it is: "
        "answer 'ambiguous'.",
    ),
    TermSpec("G1", "lender", "party", "The legal name of the lender."),
    TermSpec(
        "G1",
        "agent",
        "party",
        "The administrative agent, if any.",
        notes="Often missing in a bilateral loan; that is not a gap.",
    ),
    TermSpec(
        "G1",
        "guarantor",
        "party",
        "A party that guarantees the borrower's obligations.",
        notes="'missing' is a valid answer, not an error.",
    ),
    TermSpec("G1", "facility_type", "text", "The kind of facility: term loan, bridge loan, revolver."),
    TermSpec("G1", "loan_amount", "money", "The commitment amount of the loan."),
    TermSpec("G1", "currency", "text", "The currency of the loan."),
    # G2 Dates and tenor
    TermSpec("G2", "signing_date", "date", "The date the agreement is dated or signed."),
    TermSpec("G2", "effective_date", "date", "The date the agreement takes effect, or the closing date."),
    TermSpec("G2", "maturity_date", "date", "The final date by which the loan must be repaid."),
    TermSpec(
        "G2",
        "tenor_months",
        "duration",
        "The term of the loan.",
        notes="If not stated, code derives it from maturity minus effective date and marks it derived.",
    ),
    TermSpec("G2", "availability_period", "text", "The period in which the loan can be drawn."),
    # G3 Pricing
    TermSpec(
        "G3",
        "benchmark",
        "text",
        "The base rate the interest is set over, e.g. Term SOFR.",
        notes="'TBD' or 'to be agreed' is ambiguous.",
    ),
    TermSpec(
        "G3",
        "margin",
        "percent",
        "The margin added to the benchmark.",
        schedule_allowed=True,
        notes="A pricing grid by leverage is a schedule.",
    ),
    TermSpec("G3", "default_rate", "percent", "The extra interest charged after a default."),
    TermSpec("G3", "fees", "text", "Upfront, commitment or prepayment fees."),
    TermSpec("G3", "interest_period", "text", "How often interest is set and paid."),
    # G4 Covenants
    TermSpec(
        "G4",
        "max_leverage_ratio",
        "ratio",
        "The maximum leverage (debt to EBITDA) covenant.",
        schedule_allowed=True,
        notes="Step-downs are a schedule, not a conflict.",
    ),
    TermSpec(
        "G4",
        "min_dscr",
        "ratio",
        "The minimum debt service coverage ratio covenant.",
        schedule_allowed=True,
        notes="If there is no DSCR covenant, a minimum fixed charge coverage ratio is the closest "
        "equivalent: report that one.",
    ),
    TermSpec(
        "G4",
        "min_liquidity",
        "money",
        "The minimum liquidity covenant.",
        notes="Vague wording such as 'adequate liquidity' is ambiguous.",
    ),
    TermSpec(
        "G4",
        "reporting_days_quarterly",
        "duration_days",
        "Days after each quarter end by which quarterly financial statements are due.",
    ),
    TermSpec(
        "G4", "negative_covenants", "clause", "Restrictions on the borrower, e.g. on debt, liens or sales."
    ),
    # G5 Security
    TermSpec("G5", "collateral_description", "clause", "What assets secure the loan."),
    TermSpec(
        "G5",
        "collateral_perfection",
        "clause",
        "How the lender's security interest is perfected: filing, recording, registration or control.",
    ),
    TermSpec(
        "G5",
        "collateral_value",
        "money",
        "The stated value of the collateral.",
        notes="'To be determined' is missing; keep the sentence as evidence of why.",
    ),
    # G6 Legal
    TermSpec("G6", "conditions_precedent", "clause", "Conditions that must be met before the first loan."),
    TermSpec(
        "G6",
        "kyc_aml_condition",
        "clause",
        "A know-your-customer or anti-money-laundering condition among the conditions precedent.",
    ),
    TermSpec("G6", "events_of_default", "clause", "The events of default."),
    TermSpec("G6", "cross_default", "clause", "An event of default triggered by default on other debt."),
    TermSpec(
        "G6",
        "change_of_control",
        "clause",
        "A change of ownership or control of the borrower as a default or a mandatory prepayment.",
    ),
    TermSpec("G6", "governing_law", "text", "The law that governs the agreement."),
    TermSpec("G6", "jurisdiction", "text", "The courts that have jurisdiction."),
    TermSpec("G6", "exclusions", "clause", "Carve-outs or exclusions worth a reader's attention."),
)

TERMS_BY_KEY: dict[str, TermSpec] = {t.key: t for t in TERMS}
TERMS_BY_ID: dict[str, TermSpec] = {t.term_id: t for t in TERMS}


def terms_in_group(group: str) -> list[TermSpec]:
    return [t for t in TERMS if t.group == group]
