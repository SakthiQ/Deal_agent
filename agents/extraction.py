"""A2 Term Extraction: the model finds and quotes; code converts, flags and derives (architecture 5.3).

Three modes, one prompt family: a full pass (one call per term group), a retry for terms A3
rejected, and an evidence search for a rule A4 could not satisfy. A2 is never told the policy
thresholds, so it cannot bend a value towards passing.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date

from agents.grounding import ground
from agents.prompts import load_prompt
from backend.domain.extraction_io import (
    EvidenceBatch,
    ExtractionOutput,
    ModelEvidence,
    ModelTerm,
    RuleEvidence,
)
from backend.domain.models import (
    MAX_QUOTE_CHARS,
    AgentError,
    AgentMessage,
    Chunk,
    Evidence,
    ExtractedTerm,
    PolicyRule,
    ScheduleStep,
)
from backend.domain.normalize import find_value, normalize, normalize_text_for_match, same_value, with_unit
from backend.domain.taxonomy import GROUP_NAMES, TERMS, TERMS_BY_KEY, TermSpec
from backend.infrastructure.llm import StructuredLLM

_ANGLE = re.compile(r"</?document>", re.I)


def render_chunks(chunks: list[Chunk]) -> str:
    """The document as the model sees it: each chunk under its ID. Tags in the text are defused."""
    return "\n\n".join(f"[[{c.chunk_id}]]\n{_ANGLE.sub('', c.text)}" for c in chunks)


def _term_lines(specs: list[TermSpec]) -> str:
    lines = []
    for s in specs:
        extra = f" Allowed values: {', '.join(s.enum_values)}." if s.enum_values else ""
        sched = " May have a schedule." if s.schedule_allowed else ""
        notes = f" {s.notes}" if s.notes else ""
        lines.append(f"- {s.key} ({s.type}): {s.definition}{extra}{sched}{notes}")
    return "\n".join(lines)


def _fill(template: str, **values: str) -> str:
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", v)
    return template


def _trim_quote(q: str) -> str:
    # "...the words" and "one part ... another part": keep the longest run that can be word for word
    q = max((p.strip() for p in re.split(r"\s*(?:\.{3,}|\u2026)\s*", q)), key=len)
    return q if len(q) <= MAX_QUOTE_CHARS else q[:MAX_QUOTE_CHARS].rsplit(" ", 1)[0]


def build_terms(
    model_terms: list[ModelTerm], specs: list[TermSpec], chunks: dict[str, Chunk]
) -> list[ExtractedTerm]:
    """Model answers -> ExtractedTerm: one per spec, in spec order. Code converts and flags."""
    said: dict[str, list[ModelTerm]] = {}
    for t in model_terms:
        said.setdefault(t.key, []).append(t)
    answers = {k: _one_answer(ts) for k, ts in said.items() if k in TERMS_BY_KEY}
    out = []
    for spec in specs:
        mt = answers.get(spec.key)
        if mt is None:
            out.append(ExtractedTerm(term_id=spec.term_id, name=spec.key, group=spec.group, status="missing"))  # type: ignore[arg-type]
            continue
        out.append(ground(_build_one(mt, spec, chunks), list(chunks.values())))
    return out


def _one_answer(entries: list[ModelTerm]) -> ModelTerm:
    """Several entries for one term become one, with each value kept beside its own quote. Keeping only the
    last would hide a conflict."""
    given = [e for e in entries if e.status != "missing"]
    if len(given) < 2:
        return (given or entries)[0]
    evidence = [
        ev.model_copy(update={"value_text": ev.value_text or e.value_text})
        for e in given
        for ev in e.evidence
    ]
    differ = len({e.value_text for e in given}) > 1 or len({str(e.schedule) for e in given}) > 1
    return given[0].model_copy(
        update={"evidence": evidence, "status": "conflicting" if differ else given[0].status}
    )


def resolve_chunk_id(raw: str, chunks: dict[str, Chunk], quote: str = "") -> str:
    """Map what the model wrote to a real chunk ID.

    Models copy the prompt's [[id]] brackets, pad page numbers (p015) or mistype an ID. Fix the
    shape first; if the ID is still unknown, accept the one chunk that contains the quote. A3 still
    checks the quote and the value afterwards, so this only repairs the pointer, never the evidence.
    """
    cleaned = re.sub(r"[\[\]`'\"\s]", "", raw)
    if cleaned in chunks:
        return cleaned
    m = re.fullmatch(r"[pP]0*(\d+)(.*)", cleaned)
    if m and f"p{int(m[1]):02d}{m[2]}" in chunks:
        return f"p{int(m[1]):02d}{m[2]}"
    if quote:
        needle = normalize_text_for_match(quote)
        hits = [c.chunk_id for c in chunks.values() if needle and needle in normalize_text_for_match(c.text)]
        if len(hits) == 1:
            return hits[0]
    return cleaned or raw


def _evidence(me: ModelEvidence, chunks: dict[str, Chunk], term_value: str | None) -> Evidence | None:
    quote = _trim_quote(me.quote)
    if not quote:
        return None
    chunk_id = resolve_chunk_id(me.chunk_id, chunks, quote)
    c = chunks.get(chunk_id)
    own = me.value_text if me.value_text and me.value_text != term_value else None
    return Evidence(
        chunk_id=chunk_id,
        page=c.page if c else 0,
        section=(f"{c.section} {c.section_title}".strip() if c and c.section else None),
        clause=c.clause if c else None,
        quote=quote,
        value_text=own,
    )


def _build_one(mt: ModelTerm, spec: TermSpec, chunks: dict[str, Chunk]) -> ExtractedTerm:
    if mt.value_text and spec.type == "text" and len(mt.value_text) > MAX_QUOTE_CHARS:
        # a value longer than the longest quote allowed could never be shown to be in its quote
        mt = mt.model_copy(update={"value_text": _trim_quote(mt.value_text)})
    if mt.value_text and mt.evidence and spec.type not in ("clause", "text", "party", "enum"):
        mt = mt.model_copy(update={"value_text": with_unit(spec, mt.value_text, mt.evidence[0].quote)})
    evidence = [e for e in (_evidence(me, chunks, mt.value_text) for me in mt.evidence) if e]
    status = mt.status
    term = ExtractedTerm(
        term_id=spec.term_id,
        name=spec.key,
        group=spec.group,  # type: ignore[arg-type]
        value_text=mt.value_text if status != "missing" else None,
        status=status,
        evidence=evidence,
    )
    if status == "missing":
        return term
    if spec.type == "clause":
        term.normalized_value = {"present": True, "summary": mt.summary or ""}
        return term
    n = normalize(spec, mt.value_text)
    term.normalized_value = n.value
    if n.value is None and not mt.schedule and status != "missing" and len(evidence) > 1:
        # no value for the term as a whole, but each place has its own: that is a conflict, not vagueness
        own = [(e.value_text, normalize(spec, e.value_text).value) for e in evidence if e.value_text]
        stated = [(text, v) for text, v in own if v is not None]
        if any(not same_value(spec, v, stated[0][1]) for _, v in stated):
            term.status, term.normalized_value = "conflicting", None
            return term
        if stated and status != "ambiguous":
            shortest = min((text for text, _ in stated), key=len)  # the part every place has in common
            return _build_one(mt.model_copy(update={"value_text": shortest}), spec, chunks)
    if status in ("found", "conflicting") and n.value is None and not (spec.schedule_allowed and mt.schedule):
        # stated, but not as a value we can use ("to be determined"): ambiguous, never a made-up number
        term.status = "ambiguous"
        return term
    if spec.schedule_allowed and mt.schedule:
        steps = []
        for st in mt.schedule:
            sn = normalize(spec, st.value_text)
            steps.append(
                ScheduleStep(value_text=st.value_text, normalized_value=sn.value, applies=st.applies)
            )
        term.schedule = steps
        if term.status == "conflicting":
            # steps set out in one clause are a schedule; a different value in another clause is a conflict
            cited = [chunks[e.chunk_id].text for e in evidence if e.chunk_id in chunks]
            if any(all(find_value(s.value_text, text) for s in steps) for text in cited):
                term.status = "found"
            else:
                term.normalized_value = None
                return term
        if term.normalized_value is None and steps:
            term.normalized_value = steps[0].normalized_value
        return term
    if status in ("found", "conflicting") and evidence:
        # what each place says: its own value_text, else the term's. Differing values: a conflict.
        values: list[object] = []
        for me in mt.evidence:
            v = normalize(spec, me.value_text or mt.value_text).value
            if v is not None and not any(same_value(spec, v, seen) for seen in values):
                values.append(v)
        two_readings = not n.consistent and len(evidence) > 1  # one text carrying two different values
        if len(values) > 1 or two_readings:
            term.status = "conflicting"
            term.normalized_value = None
            for ev, me in zip(term.evidence, [m for m in mt.evidence if m.quote.strip()], strict=False):
                ev.value_text = me.value_text
        elif status == "conflicting":
            term.status = "found"  # the model called it a conflict, but every place says the same thing
    return term


def derive_tenor(terms: list[ExtractedTerm]) -> list[ExtractedTerm]:
    """If the tenor is not stated but both dates are found, work it out in code and mark it derived.

    "60 months" that no quote contains is the model's own arithmetic: code's replaces it. A tenor that is
    stated but does not fit the dates is a conflict in the document.
    """
    by_key = {t.key: t for t in terms}
    tenor, eff, mat = by_key.get("tenor_months"), by_key.get("effective_date"), by_key.get("maturity_date")
    if not tenor or not eff or not mat or tenor.derived:
        return terms
    stated = any(find_value(tenor.value_text or "", e.quote) for e in tenor.evidence)
    if tenor.status not in ("missing", "found"):
        return terms
    if eff.status != "found" or mat.status != "found" or not eff.evidence or not mat.evidence:
        return terms
    try:
        d0, d1 = date.fromisoformat(eff.normalized_value), date.fromisoformat(mat.normalized_value)
    except TypeError, ValueError:
        return terms
    months = (d1.year - d0.year) * 12 + (d1.month - d0.month)
    if d1.day < min(d0.day, monthrange(d1.year, d1.month)[1]):
        months -= 1
    if tenor.status == "found" and stated:
        if not isinstance(tenor.normalized_value, int) or abs(tenor.normalized_value - months) <= 1:
            return terms
        dates = [e.model_copy(update={"value_text": None}) for e in eff.evidence + mat.evidence]
        clash = {"status": "conflicting", "normalized_value": None, "evidence": [*tenor.evidence, *dates]}
        return [t.model_copy(update=clash) if t.term_id == tenor.term_id else t for t in terms]
    derived = tenor.model_copy(
        update={
            "status": "found",
            "derived": True,
            "normalized_value": months,
            "value_text": f"{months} months, from {eff.value_text} to {mat.value_text}",
            "unit": "months",
            "evidence": [e.model_copy() for e in eff.evidence + mat.evidence],
        }
    )
    return [derived if t.term_id == tenor.term_id else t for t in terms]


class ExtractionAgent:
    def __init__(self, llm: StructuredLLM, chunks: list[Chunk]) -> None:
        self.llm = llm
        self.chunks = chunks
        self.by_id = {c.chunk_id: c for c in chunks}
        self._doc = render_chunks(chunks)
        self.failures: list[AgentError] = []  # calls that failed while the rest of the pass went on

    @property
    def document_text(self) -> str:
        return self._doc

    # ---- mode 1: full pass, one call per group
    def _ask(self, group_id: str, specs: list[TermSpec], purpose: str) -> list[ModelTerm]:
        _, template = load_prompt("extraction.full")
        prompt = _fill(
            template, group_id=group_id, group_name=GROUP_NAMES[group_id],
            terms=_term_lines(specs), chunks=self._doc,
        )  # fmt: skip
        return self.llm.invoke(prompt, ExtractionOutput, purpose=purpose).terms

    def extract_group(self, group_id: str) -> list[ExtractedTerm]:
        specs = [t for t in TERMS if t.group == group_id]
        answered = self._ask(group_id, specs, f"extract.{group_id}")
        # A term the model left out is not the same as one it called "missing": ask once more for those.
        left_out = [s for s in specs if s.key not in {t.key for t in answered}]
        if left_out:
            answered += self._ask(group_id, left_out, f"extract.{group_id}.omitted")
        return build_terms(answered, specs, self.by_id)

    def extract_all(self) -> list[ExtractedTerm]:
        terms: list[ExtractedTerm] = []
        for gid in GROUP_NAMES:
            try:
                terms += self.extract_group(gid)
            except Exception as exc:  # noqa: BLE001 - recorded; the other groups are still worth having
                self.record_failure(f"extraction.{gid}", exc)
                terms += build_terms([], [t for t in TERMS if t.group == gid], self.by_id)
                if len(self.failures) == len(GROUP_NAMES):
                    raise  # nothing was read at all: the step itself failed
        return derive_tenor(terms)

    def record_failure(self, where: str, exc: Exception) -> None:
        self.failures.append(AgentError(node=where, error_type=type(exc).__name__, message=str(exc)[:500]))

    # ---- mode 2: retry the terms A3 rejected
    def retry(self, requests: list[AgentMessage]) -> list[ExtractedTerm]:
        if not requests:
            return []
        specs = [TERMS_BY_KEY[m.subject_ref.split(".", 1)[1]] for m in requests]
        items = []
        for m in requests:
            p = m.typed_payload()
            items.append(
                f"- {m.subject_ref}: reason {p.reason}; "  # type: ignore[attr-defined]
                f"your value_text: {p.previous_value_text!r}; your quote: {p.previous_quote!r}; "  # type: ignore[attr-defined]
                f"closest real text: {p.closest_text!r}"  # type: ignore[attr-defined]
            )
        _, template = load_prompt("extraction.retry")
        prompt = _fill(template, items="\n".join(items), terms=_term_lines(specs), chunks=self._doc)
        out = self.llm.invoke(prompt, ExtractionOutput, purpose="extract.retry")
        return build_terms(out.terms, specs, self.by_id)

    # ---- mode 3: search for the evidence rules need, all in one call (each call carries the whole document)
    def answer_evidence(self, asked: list[tuple[AgentMessage, PolicyRule]]) -> list[AgentMessage]:
        """One EvidenceReply per rule the model answered. A rule it left out gets no reply, never "absent"."""
        if not asked:
            return []
        keys = {r.subject_ref: list(r.typed_payload().need) for r, _ in asked}  # type: ignore[attr-defined]
        wanted = list(dict.fromkeys(k for ks in keys.values() for k in ks))
        items = "\n".join(
            f"- {rule.id}: {rule.title}. Needs: {', '.join(keys[rule.id])}. "
            f"Criteria: {' '.join((rule.criteria or 'none').split())}"
            for _, rule in asked
        )
        _, template = load_prompt("extraction.evidence")
        prompt = _fill(
            template, rules=items, terms=_term_lines([TERMS_BY_KEY[k] for k in wanted]), chunks=self._doc
        )
        out = self.llm.invoke(prompt, EvidenceBatch, purpose="extract.evidence")
        answers = {a.rule_id.strip().upper(): a for a in out.answers}
        replies = [
            self._reply(request, keys[rule.id], answers[rule.id.upper()])
            for request, rule in asked
            if rule.id.upper() in answers
        ]
        return [r for r in replies if r]

    def _reply(self, request: AgentMessage, keys: list[str], answer: RuleEvidence) -> AgentMessage | None:
        """The model's answer as a message, or None if it contradicts itself ("found" but no term, "absent"
        but with one): that is no answer, and must not count as a sign of absence."""
        terms = build_terms(answer.terms, [TERMS_BY_KEY[k] for k in keys], self.by_id)
        present = [t for t in terms if t.status != "missing"]
        if (answer.result == "found") != bool(present):
            return None
        absent = answer.result == "absent"
        return AgentMessage(
            msg_id=f"{request.msg_id}-reply",
            kind="EvidenceReply",
            sender="extraction",
            recipient="compliance",
            subject_ref=request.subject_ref,
            in_reply_to=request.msg_id,
            payload={
                "result": answer.result,
                "sections_searched": answer.sections_searched if absent else [],
                "terms": [t.model_dump() for t in present],
            },
        )
