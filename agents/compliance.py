"""A4 Compliance Review: a rule engine plus a gated model judge (PDR section 9.3).

Thresholds are evaluated in code on verified, normalized values. Presence rules need a verified
clause; a clause that is merely unverified is never called absent. A clause the extractor never
found goes through one evidence round, and absence needs two signs: A2's reply says absent AND a
keyword scan of every chunk finds nothing. Model verdicts pass three gates (verified quotes, not
"unclear", same answer on a second read with the evidence reversed) or they go to a human.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel
from simpleeval import EvalWithCompoundTypes

from agents.prompts import load_prompt
from agents.verification import term_is_verified, verify_terms
from backend.domain.models import (
    MAX_QUOTE_CHARS,
    MIN_QUOTE_CHARS,
    AbsenceEvidence,
    AgentError,
    AgentMessage,
    Chunk,
    Evidence,
    ExtractedTerm,
    Policy,
    PolicyRule,
    ReasonCode,
    RuleResult,
)
from backend.domain.normalize import normalize_text_for_match
from backend.domain.policy import names_in
from backend.infrastructure.llm import StructuredLLM

MAX_DEFINITIONS = 3
_DEFINITION = re.compile(
    r"\s*[\u201c\"]([^\u201d\"]{2,60})[\u201d\"][^.]{0,40}?\b(?:means|shall mean|has the meaning)\b"
)

TermState = Literal["ok", "missing", "ambiguous", "conflicting", "unverified", "mismatch"]


class JudgeCited(BaseModel):
    chunk_id: str
    quote: str


class JudgeOutput(BaseModel):
    answer: Literal["meets", "does_not_meet", "unclear"]
    cited_quotes: list[JudgeCited] = []
    rationale: str = ""


def term_state(term: ExtractedTerm | None) -> TermState:
    if term is None or term.status == "missing":
        return "missing"
    if term.status == "conflicting":
        return "conflicting"
    if term.status == "ambiguous":
        return "ambiguous"
    if any(e.found_in_chunk for e in term.evidence):
        return "mismatch"
    return "ok" if term_is_verified(term) else "unverified"


def _usable_value(term: ExtractedTerm) -> Any:
    v = term.normalized_value
    return v["amount"] if isinstance(v, dict) and "amount" in v else v


def _applies(rule: PolicyRule, by_key: dict[str, ExtractedTerm]) -> tuple[bool | None, list[str]]:
    """(True/False, []) if decidable; (None, keys that are not yet known) otherwise."""
    if not rule.applies_if:
        return True, []
    keys = sorted(names_in(rule.applies_if))
    unknown = [k for k in keys if term_state(by_key.get(k)) != "ok"]
    if unknown:
        return None, unknown
    names = {k: _usable_value(by_key[k]) for k in keys}
    return bool(EvalWithCompoundTypes(names=names).eval(rule.applies_if)), []


def keyword_scan(rule: PolicyRule, chunks: list[Chunk]) -> list[tuple[str, str]]:
    """The code half of the absence check: (keyword, chunk_id) for every hit in the whole document."""
    texts = [(c.chunk_id, normalize_text_for_match(c.text)) for c in chunks]
    return [(kw, cid) for kw in rule.absence_keywords for cid, text in texts if _keyword(kw).search(text)]


def _keyword(kw: str) -> re.Pattern[str]:
    """A keyword in any form it takes: "guarantor" also finds "Guarantors", and "cross-default" finds
    "cross default". Short ones ("KYC", "AML") must be whole words."""
    words = r"[\s\-]+".join(re.escape(w) for w in re.split(r"[\s\-]+", normalize_text_for_match(kw)))
    return re.compile(r"(?<!\w)" + words + (r"(?!\w)" if len(kw) < 5 else ""), re.I)


def plan_evidence_requests(policy: Policy, terms: list[ExtractedTerm], next_msg: int) -> list[AgentMessage]:
    """One EvidenceRequest per rule whose required terms were never found (one round per run)."""
    by_key = {t.key: t for t in terms}
    out: list[AgentMessage] = []
    for rule in policy.rules:
        applies, unknown = _applies(rule, by_key)
        if applies is False:
            continue
        need = [k for k in rule.requires if term_state(by_key.get(k)) == "missing"]
        need += [k for k in unknown if term_state(by_key.get(k)) == "missing" and k not in need]
        if need:
            out.append(
                AgentMessage(
                    msg_id=f"M-{next_msg + len(out):02d}",
                    kind="EvidenceRequest",
                    sender="compliance",
                    recipient="extraction",
                    subject_ref=rule.id,
                    payload={"rule_id": rule.id, "need": need},
                )
            )
    return out


def apply_replies(
    terms: list[ExtractedTerm], replies: list[AgentMessage], chunks: list[Chunk]
) -> list[ExtractedTerm]:
    """Merge terms A2 found in the evidence round. They go through A3 like any other evidence."""
    by_id = {t.term_id: t for t in terms}
    for reply in replies:
        p = reply.typed_payload()
        if p.result != "found":  # type: ignore[attr-defined]
            continue
        checked, _ = verify_terms(list(p.terms), chunks, check_pass=0, next_msg=0)  # type: ignore[attr-defined]
        for t in checked:
            if by_id.get(t.term_id) is None or by_id[t.term_id].status == "missing":
                by_id[t.term_id] = t
    return [by_id[t.term_id] for t in terms]


# ------------------------------------------------------------------ the judge


class ClauseJudge:
    def __init__(self, llm: StructuredLLM, chunks: list[Chunk], second_read: bool = True) -> None:
        self.llm, self.second_read = llm, second_read
        self.by_id = {c.chunk_id: c for c in chunks}
        self.norm = {c.chunk_id: normalize_text_for_match(c.text) for c in chunks}
        # the lead-in of each section ("Each of the following is an Event of Default:"), so a lettered
        # clause is judged with what it sits under
        self.lead: dict[str, Chunk] = {}
        # some agreements have no lettered clauses to go by: there, the last "... the following:" counts
        self.lead_before: dict[str, Chunk] = {}
        self.definitions: dict[str, Chunk] = {}
        opened: dict[str, Chunk] = {}
        for c in chunks:
            m = _DEFINITION.match(c.text)
            if m:
                self.definitions.setdefault(m[1].strip(), c)
            if not c.section:
                continue
            if c.section in opened:
                self.lead_before[c.chunk_id] = opened[c.section]
            if c.clause is None:
                self.lead.setdefault(c.section, c)
                if c.text.rstrip().endswith(":") and "following" in c.text.lower():
                    opened[c.section] = c

    def _related(self, rule: PolicyRule, chunk_id: str) -> tuple[Chunk | None, list[Chunk]]:
        """What a reader needs beside the clause: its lead-in, and what its defined terms mean."""
        c = self.by_id[chunk_id]
        lead = self.lead.get(c.section or "") if c.clause else self.lead_before.get(chunk_id)
        if lead and lead.chunk_id == chunk_id:
            lead = None
        used = [
            name
            for name, d in self.definitions.items()
            if d.chunk_id != chunk_id and " " in name and re.search(rf"\b{re.escape(name)}\b", c.text)
        ]
        used.sort(key=lambda n: (not _mentions(rule, n), -len(n)))  # what the rule is about comes first
        return lead, [self.definitions[n] for n in used[:MAX_DEFINITIONS]]

    def _context(self, rule: PolicyRule, chunk_id: str) -> str:
        lead, defined = self._related(rule, chunk_id)
        out = f"full chunk: {self.by_id[chunk_id].text}"
        if lead:
            out += f"\nsection lead-in [[{lead.chunk_id}]]: {lead.text}"
        for d in defined:
            out += f"\ndefinition [[{d.chunk_id}]]: {d.text}"
        return out

    def _ask(self, rule: PolicyRule, evidence: list[Evidence], purpose: str) -> JudgeOutput:
        _, template = load_prompt("compliance.judge")
        items = "\n".join(
            f"[[{e.chunk_id}]] quote: {e.quote}\n{self._context(rule, e.chunk_id)}"
            for e in evidence
            if e.chunk_id in self.by_id
        )
        prompt = (
            template.replace("{{rule_id}}", rule.id)
            .replace("{{title}}", rule.title)
            .replace("{{criteria}}", " ".join((rule.criteria or "").split()))
            .replace("{{evidence}}", items)
        )
        return self.llm.invoke(prompt, JudgeOutput, purpose=purpose)

    def judge(self, rule: PolicyRule, evidence: list[Evidence]) -> tuple[JudgeOutput, list[str]]:
        # a quote may come from any text the judge was shown: the clauses, their lead-ins, the definitions
        shown = {e.chunk_id for e in evidence if e.chunk_id in self.by_id}
        for i in list(shown):
            lead, defined = self._related(rule, i)
            shown |= {c.chunk_id for c in [*([lead] if lead else []), *defined]}
        shown_text = " ".join(self.norm[i] for i in shown if i in self.norm)
        first = self._ask(rule, evidence, "compliance.judge")
        failed: list[str] = []
        if first.answer == "unclear":
            failed.append("answered_unclear")
        cited = [normalize_text_for_match(c.quote) for c in first.cited_quotes]
        if not cited or any(len(q) < MIN_QUOTE_CHARS or q not in shown_text for q in cited):
            failed.append("citation_unverified")
        if self.second_read and not failed:
            again = self._ask(rule, list(reversed(evidence)), "compliance.second_read")
            if again.answer != first.answer:
                failed.append("second_read_disagreed")
        return first, failed


# ------------------------------------------------------------------ the rules


_SAY = {"min_dscr": "minimum DSCR", "max_leverage_ratio": "maximum leverage ratio", 
        "kyc_aml_condition": "KYC/AML condition",
        "tenor_months": "tenor in months", "reporting_days_quarterly": "days to deliver quarterly reports",
        "min_liquidity": "minimum liquidity"}  # fmt: skip


def _say(keys: list[str]) -> str:
    """Term keys as words for the people who read the rationale."""
    return ", ".join(_SAY.get(k, k.replace("_", " ")) for k in keys)


_GATE = {"answered_unclear": "it was unsure",
         "citation_unverified": "its quote is not in the clauses it was shown",
         "second_read_disagreed": "a second read gave a different answer"}  # fmt: skip


def _evidence_of(terms: list[ExtractedTerm]) -> list[Evidence]:
    return [e for t in terms for e in t.evidence]


def _result(rule: PolicyRule, verdict: str, rationale: str, **kw: Any) -> RuleResult:
    return RuleResult(
        rule_id=rule.id,
        title=rule.title,
        rule_type=rule.type,
        verdict=verdict,  # type: ignore[arg-type]
        method="deterministic" if rule.check == "deterministic" else "llm",
        rationale=rationale,
        required_terms=list(rule.requires),
        **kw,
    )


def _review(rule: PolicyRule, code: ReasonCode, why: str, terms: list[ExtractedTerm]) -> RuleResult:
    return _result(rule, "needs_human_review", why, reason_codes=[code], evidence=_evidence_of(terms))


def _evaluate_threshold(rule: PolicyRule, terms: dict[str, ExtractedTerm]) -> RuleResult:
    assert rule.expression
    used = sorted(names_in(rule.expression))
    values: dict[str, list[Any]] = {}
    for k in used:
        t = terms[k]
        steps = [s.normalized_value for s in t.schedule] if t.schedule else [_usable_value(t)]
        steps = [s["amount"] if isinstance(s, dict) and "amount" in s else s for s in steps]
        if any(s is None for s in steps):
            return _review(
                rule,
                "LOW_CONFIDENCE",
                f"The {_say([k])} could not be read as a number.",
                list(terms.values()),
            )
        values[k] = steps
    n = max(len(v) for v in values.values())
    outcomes = []
    for i in range(n):
        names = {k: v[min(i, len(v) - 1)] for k, v in values.items()}
        outcomes.append((names, bool(EvalWithCompoundTypes(names=names).eval(rule.expression))))
    ok = all(o for _, o in outcomes)
    detail = "; ".join(
        ", ".join(
            f"{_say([k])} is {v:,g}" if isinstance(v, int | float) else f"{_say([k])} is {v}"
            for k, v in nm.items()
        )
        + f": {'meets' if o else 'does not meet'} the rule ({rule.expression})"
        for nm, o in outcomes
    )
    return _result(
        rule, "pass" if ok else "fail", detail, evidence=_evidence_of([terms[k] for k in rule.requires])
    )


def _mentions(rule: PolicyRule, text: str) -> bool:
    text = normalize_text_for_match(text)
    return any(_keyword(kw).search(text) for kw in rule.absence_keywords)


def _on_topic_evidence(rule: PolicyRule, evidence: list[Evidence], chunks: list[Chunk]) -> list[Evidence]:
    """Show the judge the cited clause, plus the keyword clauses if the cited text never uses the keywords.

    A2 sometimes describes the right clause but cites a neighbouring one (a cross-default quote for a
    change-of-control term). A3 only proves the quote exists, so a judge shown only the wrong clause would
    fail a rule the deal satisfies. But the cited clause can also be right and just worded differently from
    the policy's keywords (a cross-default clause that says "Indebtedness of Borrower", not "other
    indebtedness"). Replacing it then shows the judge an unrelated covenant and fails a rule the deal
    satisfies, as happened on the SEC EDGAR case. So the cited clause stays, and the keyword clauses are
    added after it (the quote is the clause's own text, so it still verifies).
    """
    if not rule.absence_keywords:
        return evidence
    by_id = {c.chunk_id: c for c in chunks}
    if any(_mentions(rule, by_id[e.chunk_id].text) for e in evidence if e.chunk_id in by_id):
        return evidence
    cited = {e.chunk_id for e in evidence}
    hit_ids = [i for i in dict.fromkeys(c for _, c in keyword_scan(rule, chunks)) if i not in cited][:3]
    if not hit_ids:
        return evidence
    return evidence + [
        Evidence(
            chunk_id=c.chunk_id, page=c.page, section=c.section, clause=c.clause,
            quote=c.text[:MAX_QUOTE_CHARS], verified=True,
        )
        for c in (by_id[i] for i in hit_ids)
    ]  # fmt: skip


def evaluate_rule(
    rule: PolicyRule,
    terms: list[ExtractedTerm],
    chunks: list[Chunk],
    replies: dict[str, AgentMessage],
    judge: ClauseJudge | None,
) -> RuleResult:
    by_key = {t.key: t for t in terms}
    applies, unknown = _applies(rule, by_key)
    if applies is False:
        return _result(
            rule, "pass", f"Not applicable to this deal: the rule covers only deals where {rule.applies_if}."
        )
    if applies is None:
        return _review(
            rule,
            "MISSING_REQUIRED",
            f"Cannot tell whether the rule applies: {_say(unknown)} not established.",
            [],
        )
    req = [by_key[k] for k in rule.requires if k in by_key]
    states = {k: term_state(by_key.get(k)) for k in rule.requires}

    bad = {k: s for k, s in states.items() if s in ("conflicting", "mismatch", "unverified")}
    if bad:
        if any(s == "conflicting" for s in bad.values()):
            return _review(
                rule, "CONFLICT", f"The document gives conflicting values for {_say(sorted(bad))}.", req
            )
        code: ReasonCode = "CITATION_MISMATCH" if "mismatch" in bad.values() else "UNVERIFIED_EVIDENCE"
        return _review(
            rule, code, f"The evidence for {_say(sorted(bad))} could not be matched to the document.", req
        )

    missing = [k for k, s in states.items() if s == "missing"]
    ambiguous = [k for k, s in states.items() if s == "ambiguous"]
    if rule.type == "threshold":
        if missing or ambiguous:
            return _review(
                rule,
                "MISSING_REQUIRED",
                f"No usable value for {_say(missing + ambiguous)}, even after a second search.",
                req,
            )
        return _evaluate_threshold(rule, by_key)

    # presence rules
    if missing:
        reply = replies.get(rule.id)
        answer: Any = reply.typed_payload() if reply else None
        if answer is None or answer.result != "absent":
            why = "gave no answer" if answer is None else "found only part of what the rule needs"
            return _review(
                rule, "MISSING_REQUIRED", f"Not found: {_say(missing)}. The second search {why}.", req
            )
        sections = answer.sections_searched
        hits = keyword_scan(rule, chunks)
        absence = AbsenceEvidence(
            sections_searched=sections, keywords_scanned=rule.absence_keywords, chunks_scanned=len(chunks)
        )
        if hits:
            where = ", ".join(sorted({c for _, c in hits})[:4])
            r = _review(
                rule,
                "ABSENCE_UNCONFIRMED",
                f"The search found no {_say(missing)}, but related words appear in {where}.",
                req,
            )
            r.absence = absence
            return r
        return _result(
            rule, "fail",
            f"Absent: the search found no {_say(missing)}, and none of the {len(chunks)} passages "
            f"uses any of: {', '.join(rule.absence_keywords)}.",
            evidence=_evidence_of(req), absence=absence,
        )  # fmt: skip
    if ambiguous:
        return _review(rule, "LOW_CONFIDENCE", f"Stated too vaguely to judge: {_say(ambiguous)}.", req)
    if rule.check == "deterministic" and not any(
        _mentions(rule, c.text) for c in chunks if c.chunk_id in {e.chunk_id for e in _evidence_of(req)}
    ):
        # the quote is real, but "New York" in a notices address says nothing about the governing law
        return _review(rule, "LOW_CONFIDENCE", "The clause that was cited is not about this rule.", req)
    if rule.check == "deterministic" or judge is None:
        return _result(rule, "pass", "Present, with a verified quote.", evidence=_evidence_of(req))
    evidence = _on_topic_evidence(rule, _evidence_of(req), chunks)
    out, failed = judge.judge(rule, evidence)
    if failed:
        r = _review(
            rule,
            "LOW_CONFIDENCE",
            f"The model's verdict was not accepted: {'; '.join(_GATE[g] for g in failed)}.",
            req,
        )
        r.gates_failed = failed
        return r
    verdict = "pass" if out.answer == "meets" else "fail"
    return _result(rule, verdict, out.rationale or out.answer, evidence=_evidence_of(req))


def evaluate_policy(
    policy: Policy,
    terms: list[ExtractedTerm],
    chunks: list[Chunk],
    replies: list[AgentMessage],
    judge: ClauseJudge | None,
    errors: list[AgentError] | None = None,
) -> list[RuleResult]:
    """One result per rule. A rule whose check fails goes to a person; the other rules are unaffected."""
    by_rule = {r.subject_ref: r for r in replies}
    out: list[RuleResult] = []
    for rule in policy.rules:
        try:
            out.append(evaluate_rule(rule, terms, chunks, by_rule, judge))
        except Exception as exc:  # noqa: BLE001 - recorded in errors, and the rule goes to review
            why = f"{type(exc).__name__}: {str(exc)[:200]}"
            out.append(_review(rule, "AGENT_FAILURE", f"The check could not be completed ({why}).", []))
            if errors is not None:
                errors.append(
                    AgentError(
                        node=f"compliance.{rule.id}", error_type=type(exc).__name__, message=str(exc)[:500]
                    )
                )
    return out
