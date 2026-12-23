"""Turn a value copied from the document ("value_text") into a typed value, in code, never in the model.

The model returns value_text exactly as written. This module converts it, and A3 checks the result.
`normalize` returns all the readings it found. When a text carries two readings that disagree
("two hundred seventy-five basis points (2.50%)"), the result is not consistent, and A3 raises a
`value_mismatch` instead of picking one.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from backend.domain.taxonomy import TermSpec

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}  # fmt: skip
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}  # fmt: skip
_SCALES = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
_SCALE_SHORT = {"k": 1_000, "mm": 1_000_000, "mn": 1_000_000, "bn": 1_000_000_000}
# a number with one of these in it is not the whole number the other words spell
_PARTS = {"half", "halves", "third", "thirds", "quarter", "quarters", "fourths", "eighth", "eighths", "point"}
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], start=1)}  # fmt: skip
_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_START = r"(?<![\d.,/\u2044])"  # not the tail of a longer number: the 2 in "7 1/2" or the 5 in "3.5"
_NUMBER_WORDS = rf"(?:(?:{'|'.join([*_UNITS, *_TENS, *_SCALES, 'hundred', 'and'])})[\s\-]+)+"
_PART_OF_ONE = re.compile(  # "one-half of one percent", "1/2 of 1%": only a figure in brackets counts
    r"(?:\b(?:half|thirds?|quarters?|fourths?|eighths?)|\d\s*[/\u2044]\s*\d|[\u00bc-\u00be\u215b-\u215e])"
    r"\s+of\s+(?:one|1(?:\.0+)?)\s*(?:%|percent|per cent)(?:\s*\(1(?:\.0+)?%\))?",
    re.I,
)


def words_to_number(text: str) -> int | None:
    """'two hundred seventy-five' -> 275. None if the text is not a number in words."""
    tokens = re.findall(r"[a-z]+", text.lower().replace("-", " "))
    if _PARTS & set(tokens):
        return None
    total, current, seen = 0, 0, False
    for tok in tokens:
        if tok in _UNITS:
            current += _UNITS[tok]
        elif tok in _TENS:
            current += _TENS[tok]
        elif tok == "hundred":
            current = max(current, 1) * 100
        elif tok in _SCALES:
            total += max(current, 1) * _SCALES[tok]
            current = 0
        else:
            continue
        seen = True
    return total + current if seen else None


def _num(s: str) -> float:
    return float(s.replace(",", ""))


@dataclass
class Normalized:
    value: Any = None
    readings: list[Any] = field(default_factory=list)  # every value the text can be read as

    @property
    def ok(self) -> bool:
        return self.value is not None

    @property
    def consistent(self) -> bool:
        return self.ok and all(_same(r, self.readings[0]) for r in self.readings)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, int | float) and isinstance(b, int | float):
        return abs(a - b) < 1e-9
    return bool(a == b)


def _percent(text: str) -> list[float]:
    text = _PART_OF_ONE.sub(" ", text)
    out = [_num(m) for m in re.findall(rf"{_START}({_NUM})\s*(?:%|percent|per cent)", text, re.I)]
    out += [_num(m) / 100 for m in re.findall(rf"{_START}({_NUM})\s*(?:basis points?|bps)", text, re.I)]
    m = re.search(r"((?:[a-z\-]+\s+){1,6}?)(?:basis points?|bps)", text, re.I)
    if m and not re.search(rf"({_NUM})\s*(?:basis points?|bps)", text, re.I):
        n = words_to_number(m[1])
        if n is not None:
            out.append(n / 100)
    m = re.search(r"((?:[a-z\-]+\s+){1,4}?)(?:percent|per cent)\b", text, re.I)
    if m and not re.search(rf"({_NUM})\s*(?:%|percent)", text, re.I):
        n = words_to_number(m[1])
        if n is not None:
            out.append(float(n))
    return out


def _ratio(text: str) -> list[float]:
    out = []
    for left, right in re.findall(rf"{_START}({_NUM})\s*:\s*({_NUM})", text):
        if _num(right):
            out.append(_num(left) / _num(right))
    out += [_num(m) for m in re.findall(rf"{_START}({_NUM})\s*x\b", text, re.I)]
    pairs = re.findall(rf"{_START}({_NUM})\s+to\s+({_NUM})", text, re.I)
    out += [_num(a) / _num(b) for a, b in pairs if _num(b)]
    return out


def _money(text: str) -> list[float]:
    out = []
    for m in re.finditer(rf"\$\s*({_NUM})(?:\s*([a-z]+))?", text, re.I):
        unit = (m[2] or "").lower()
        if unit in ("m", "b"):
            continue  # "M" is thousand to some lenders and million to others: not for code to choose
        out.append(_num(m[1]) * (_SCALES.get(unit) or _SCALE_SHORT.get(unit) or 1))
    dm = re.search(r"^(.*?)\s*(?:dollars|usd|us dollars)", text, re.I)
    spelled = re.sub(r"\(.*?\)", "", dm[1]) if dm else ""
    if spelled and not re.search(r"\d", spelled):
        words = words_to_number(spelled)
        if words is not None and not any(abs(words - o) < 1e-9 for o in out):
            out.append(float(words))  # words and figures that disagree are caught by `consistent`
    return out


def _duration(text: str, days: bool) -> list[float]:
    """Only a number that stands right before its unit counts: "seven and a half years" is not seven years,
    and "forty-five Business Days" is not forty-five days."""
    unit = r"(?:calendar\s+|consecutive\s+)?(days?)" if days else r"(years?|months?)"

    def in_unit(number: float, name: str) -> float:
        return number * (12 if name.lower().startswith("year") else 1)

    out = [
        in_unit(_num(m[1] or m[2]), m[3])
        for m in re.finditer(
            rf"(?:\(\s*({_NUM})\s*(?:st|nd|rd|th)?\s*\)|\b{_START}({_NUM}))[-\s]*{unit}\b", text, re.I
        )
    ]
    for m in re.finditer(rf"\b({_NUMBER_WORDS})(?:\(\s*\d+\s*\)\s*)?{unit}\b", text, re.I):
        words = words_to_number(m[1])
        if words is not None:
            out.append(float(in_unit(words, m[2])))
    return out


def _date(text: str) -> list[str]:
    out = []
    for m in re.finditer(r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", text):
        month = _MONTHS.get(m[1].lower())
        if month:
            with contextlib.suppress(ValueError):
                out.append(date(int(m[3]), month, int(m[2])).isoformat())
    for m in re.finditer(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?([A-Za-z]+),?\s+(\d{4})", text
    ):  # "19 October 2023", "19th day of October, 2023"
        month = _MONTHS.get(m[2].lower())
        if month:
            with contextlib.suppress(ValueError):
                out.append(date(int(m[3]), month, int(m[1])).isoformat())
    return out


_SPV = re.compile(
    r"\b(?:special|single|limited) purpose\b|\bspvs?\b|\bspe\b|\bbankruptcy remote\b|\bsingle asset\b"
    r"|\bholding vehicle\b"
)
_OPERATING = re.compile(r"\boperating (?:company|business|entity)\b")
_NOT = r"\b(?:not|no|nor|non|never|without)\b(?:\s+(?:a|an|any|be|is|the))*\s+$"


def _enum(text: str, spec: TermSpec) -> list[str]:
    """The kind of borrower, or [] when the words do not settle it. "Other" is never a guess: reading an
    unknown wording as "other" would switch off a rule that applies only to an SPV."""
    t = " ".join(text.lower().replace("-", " ").split())
    if t.replace(" ", "_") in spec.enum_values:
        return [t.replace(" ", "_")]
    for pattern, kind in ((_SPV, "spv"), (_OPERATING, "operating_company")):
        m = pattern.search(t)
        if m and kind in spec.enum_values:
            return [] if re.search(_NOT, t[: m.start()]) else [kind]
    return []


_OPEN = re.compile(
    r"\bto be (?:agreed|determined|confirmed|advised|decided)\b|\bt\.?b\.?[adc]\b|\[[\s\u25cf\u2022_]*\]",
    re.I,
)


def normalize(spec: TermSpec, value_text: str | None) -> Normalized:
    """Convert value_text for a term of the given type. Not ok if it can't be converted."""
    if value_text is None or not value_text.strip():
        return Normalized()
    t = spec.type
    readings: list[Any]
    if t == "percent":
        readings = _percent(value_text)
    elif t == "ratio":
        readings = _ratio(value_text)
    elif t == "money":
        readings = [{"amount": a, "currency": "USD"} for a in _money(value_text)]
    elif t == "duration":
        readings = _duration(value_text, days=False)
    elif t == "duration_days":
        readings = _duration(value_text, days=True)
    elif t == "date":
        readings = _date(value_text)
    elif t == "enum":
        readings = _enum(value_text, spec)
    elif t in {"party", "text"} and _OPEN.search(value_text):
        readings = []  # "a rate to be agreed" is a blank, not a value
    else:  # party, text, clause: kept as written
        readings = [" ".join(value_text.split())]
    if t in {"duration", "duration_days"}:
        readings = [int(r) if float(r).is_integer() else r for r in readings]
    return Normalized(readings[0] if readings else None, readings)


_UNIT_AFTER = re.compile(
    r"\s*(?:calendar\s+)?(?:days?|months?|years?|%|percent|basis points|x\b|to 1(?:\.0+)?)", re.I
)


def with_unit(spec: TermSpec, value_text: str, quote: str) -> str:
    """'ninety (90)' quoted from 'within ninety (90) days after' -> 'ninety (90) days'.

    Only words that follow the value in the quote are added, so the result is still the document's text.
    """
    if normalize(spec, value_text).ok:
        return value_text
    q, v = normalize_text_for_match(quote), normalize_text_for_match(value_text)
    at = q.lower().find(v.lower())
    unit = _UNIT_AFTER.match(q, at + len(v)) if v and at >= 0 else None
    longer = q[at : unit.end()] if unit else value_text
    return longer if normalize(spec, longer).ok else value_text


_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"})
_QUOTES = str.maketrans({"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'"})


def normalize_text_for_match(text: str) -> str:
    """Whitespace, quote marks and dashes made uniform, for exact-substring comparison (A3)."""
    return " ".join(text.translate(_QUOTES).translate(_DASHES).split())


def find_value(value: str, text: str) -> re.Match[str] | None:
    """Where `text` states `value` as a whole: "5 years" is not in "15 years", nor "$10" in "$10,000"."""
    needle = normalize_text_for_match(value).lower()
    if not needle:
        return None
    before = r"(?<!\w)(?<!\d[.,])" if needle[0].isalnum() else ""
    after = r"(?!\w)" if re.search(r"\d", needle) and needle[-1].isalnum() else ""
    after += r"(?![.,]\d)" if needle[-1].isdigit() else ""
    return re.search(before + re.escape(needle) + after, normalize_text_for_match(text).lower())


def same_value(spec: TermSpec, a: Any, b: Any) -> bool:
    """Whether two normalized values agree. A name may be written shorter in one place than in another:
    "Term SOFR" and "Term SOFR for an Interest Period of one month" are one benchmark."""
    if spec.type in ("party", "text") and isinstance(a, str) and isinstance(b, str):
        return bool(find_value(a, b) or find_value(b, a))
    return _same(a, b)
