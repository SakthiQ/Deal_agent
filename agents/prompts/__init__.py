"""Versioned prompt templates (PDR §22.7). The version is written to the audit log."""

from __future__ import annotations

import re

from backend.config import PROMPTS_DIR

PROMPT_NAMES = (
    "extraction.full",
    "extraction.retry",
    "extraction.recover",
    "extraction.evidence",
    "compliance.judge",
    "risk_summary",
)
_HEADER = re.compile(r"<!-- prompt: (?P<name>[\w.]+) \| version: (?P<version>v\d+)")


def load_prompt(name: str) -> tuple[str, str]:
    """Return (version, template text without the header comments)."""
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    m = _HEADER.search(text)
    if not m or m["name"] != name:
        raise ValueError(f"prompt {name} has no valid header")
    body = re.sub(r"<!--.*?-->\n?", "", text, flags=re.S).strip() + "\n"
    return m["version"], body
