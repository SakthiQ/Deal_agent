"""A small synthetic deal and a scripted model, to run the whole graph offline on one planted problem."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agents.compliance import JudgeCited, JudgeOutput
from agents.ingestion import ingest
from agents.risk_summary import ModelRisk, SummaryOutput
from backend.config import DEFAULT_POLICY
from backend.domain.extraction_io import (
    EvidenceBatch,
    ExtractionOutput,
    ModelEvidence,
    ModelStep,
    ModelTerm,
    RuleEvidence,
)
from backend.domain.models import InputsMeta, Policy, Report, RuleResult
from backend.domain.policy import load_policy
from backend.domain.taxonomy import TERMS
from backend.infrastructure.llm import UsageMeter
from backend.orchestration.graph import Context, open_saver, run_graph

SECTIONS = {
    "1.1": "Section 1.1 Parties. This Agreement is entered into between Alder Foods, Inc., an operating "
    "company, as Borrower, and First Test Bank, as Lender.",
    "2.1": "Section 2.1 Commitment. The Lender agrees to make a term loan to the Borrower in the principal "
    "amount of $10,000,000.",
    "2.2": "Section 2.2 Maturity. The term of the Loan is five (5) years from the Closing Date.",
    "3.1": "Section 3.1 Interest. The Loan bears interest at Term SOFR plus a margin of 2.75% per annum.",
    "4.1": "Section 4.1 Leverage. The Borrower shall not permit the Leverage Ratio to exceed 3.50 to 1.00.",
    "4.2": "Section 4.2 Coverage. The Borrower shall maintain a Debt Service Coverage Ratio of at least "
    "1.30 to 1.00.",
    "4.3": "Section 4.3 Reporting. The Borrower shall deliver quarterly financial statements within thirty "
    "(30) days after each quarter end.",
    "5.1": "Section 5.1 Collateral. The Loan is secured by a first priority security interest in all "
    "equipment and inventory of the Borrower, perfected by filing a UCC financing statement. The appraised "
    "collateral value is $20,000,000.",
    "6.1": "Section 6.1 Conditions. Before the first Loan the Lender shall have received all "
    "know-your-customer and anti-money laundering documentation.",
    "7.1": "Section 7.1 Default. It is an Event of Default if the Borrower defaults on any other "
    "indebtedness, or if a change of control of the Borrower occurs.",
    "8.1": "Section 8.1 Law. This Agreement is governed by the laws of the State of New York, and its courts "
    "have exclusive jurisdiction.",
}
# term -> (the section that states it, the value as written); None = the clause itself is the answer
ANSWERS: dict[str, tuple[str, str | None]] = {
    "borrower": ("1.1", "Alder Foods, Inc."),
    "borrower_type": ("1.1", "an operating company"),
    "lender": ("1.1", "First Test Bank"),
    "loan_amount": ("2.1", "$10,000,000"),
    "tenor_months": ("2.2", "five (5) years"),
    "benchmark": ("3.1", "Term SOFR"),
    "margin": ("3.1", "2.75%"),
    "max_leverage_ratio": ("4.1", "3.50 to 1.00"),
    "min_dscr": ("4.2", "1.30 to 1.00"),
    "reporting_days_quarterly": ("4.3", "thirty (30) days"),
    "collateral_description": ("5.1", None),
    "collateral_perfection": ("5.1", None),
    "collateral_value": ("5.1", "$20,000,000"),
    "conditions_precedent": ("6.1", None),
    "kyc_aml_condition": ("6.1", None),
    "cross_default": ("7.1", None),
    "change_of_control": ("7.1", None),
    "governing_law": ("8.1", "New York"),
    "jurisdiction": ("8.1", "courts"),
}
Entry = tuple[str, str | None]


def found(key: str, value: str | None, *places: Any, **kw: Any) -> ModelTerm:
    """A model answer. Each place is a section, or (section, the value as written there)."""
    ev = [p if isinstance(p, tuple) else (p, None) for p in places]
    status = kw.pop("status", "found")
    # the section number stands in for the chunk ID until the document has been read
    evidence = [ModelEvidence(chunk_id=s, quote="@", value_text=v) for s, v in ev]
    return ModelTerm(key=key, status=status, value_text=value, summary="s", evidence=evidence, **kw)


def missing(key: str) -> ModelTerm:
    return ModelTerm(key=key, status="missing")


class ScriptedModel:
    model = "scripted"

    def __init__(self, doc: Path, answers: dict[str, list[ModelTerm]], **script: Any) -> None:
        self.by_section = {}
        for c in ingest(doc).chunks:
            self.by_section.setdefault(c.section, c)
        self.answers, self.script, self.calls = answers, script, []  # type: ignore[var-annotated]

    def place(self, term: ModelTerm) -> ModelTerm:
        """Point each quote at the clause of its section; a quote of "@" means the clause itself."""
        ev = []
        for e in term.evidence:
            c = self.by_section.get(e.chunk_id)
            text = c.text[:300] if c and e.quote == "@" else e.quote
            ev.append(e.model_copy(update={"chunk_id": c.chunk_id if c else e.chunk_id, "quote": text}))
        return term.model_copy(update={"evidence": ev})

    def invoke(self, prompt: str, schema: type, *, purpose: str) -> Any:
        self.calls.append(purpose)
        if schema is ExtractionOutput:
            again = self.script.get("on_retry", {}) if purpose == "extract.retry" else {}
            said = {**self.answers, **{k: [t] for k, t in again.items()}}
            keys = [t.key for t in TERMS if f"- {t.key} (" in prompt]
            return ExtractionOutput(terms=[self.place(m) for k in keys for m in said.get(k, [missing(k)])])
        if schema is EvidenceBatch:
            asked = re.findall(r"^- (\S+?): ", prompt, re.M)
            reply: Callable[[str], RuleEvidence | None] = self.script.get("evidence") or (
                lambda rid: RuleEvidence(rule_id=rid, result="absent", sections_searched=["all"])
            )
            given = [a for a in map(reply, asked) if a]
            return EvidenceBatch(
                answers=[a.model_copy(update={"terms": [self.place(t) for t in a.terms]}) for a in given]
            )
        if schema is JudgeOutput:
            clause = re.search(r"\]\] quote: (.*)", prompt)
            cited = self.script.get("judge_quote", clause[1][:80] if clause else "")
            return JudgeOutput(
                answer="meets", cited_quotes=[JudgeCited(chunk_id="x", quote=cited)], rationale="ok"
            )
        assert schema is SummaryOutput
        return SummaryOutput(
            narrative=self.script.get("narrative", "n"),
            recommendation=self.script.get("recommendation", "approve"),
            risks=self.script.get("risks", []),
        )


class Reviewed:
    def __init__(self, report: Report, model: ScriptedModel) -> None:
        self.report, self.model = report, model
        self.terms = {t.key: t for t in report.extracted_terms}

    def rule(self, rule_id: str) -> RuleResult:
        return next(r for r in self.report.compliance_matrix if r.rule_id == rule_id)

    @property
    def recommendation(self) -> str:
        assert self.report.executive_summary
        return self.report.executive_summary.recommendation


def review(
    folder: Path,
    text: dict[str, str] | None = None,
    answers: dict[str, Entry | ModelTerm | list[ModelTerm]] | None = None,
    policy: Policy | None = None,
    doc: Path | None = None,
    **script: Any,
) -> Reviewed:
    """Review the synthetic deal with some sections and some model answers replaced."""
    if doc is None:
        folder.mkdir(exist_ok=True)
        doc = folder / "deal.md"
        doc.write_text("\n\n".join({**SECTIONS, **(text or {})}.values()), encoding="utf-8")
    said: dict[str, list[ModelTerm]] = {}
    for key, a in {**ANSWERS, **(answers or {})}.items():
        if isinstance(a, tuple):
            a = found(key, a[1], a[0])
        said[key] = a if isinstance(a, list) else [a]
    model = ScriptedModel(doc, said, **script)
    ctx = Context(llm=model, policy=policy or load_policy(DEFAULT_POLICY), run_id="r", meter=UsageMeter())
    inputs = InputsMeta(file=str(doc), sha256="a", policy_file="p", policy_version="1")
    with open_saver(folder / "checkpoints.sqlite") as saver:
        return Reviewed(run_graph(ctx, inputs, saver), model)


__all__ = ["SECTIONS", "ModelRisk", "ModelStep", "RuleEvidence", "found", "missing", "review"]
