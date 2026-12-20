"""Load the YAML credit policy and check it against the term taxonomy."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from deal_review.domain.models import Policy
from deal_review.domain.taxonomy import TERMS_BY_KEY


class PolicyError(ValueError):
    pass


def load_policy(path: Path) -> Policy:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    policy = Policy.model_validate(data)
    problems = check_policy(policy)
    if problems:
        raise PolicyError("; ".join(problems))
    return policy


def names_in(expr: str) -> set[str]:
    return {n.id for n in ast.walk(ast.parse(expr, mode="eval")) if isinstance(n, ast.Name)}


def check_policy(policy: Policy) -> list[str]:
    """Every term a rule names must exist, and expressions may only use the rule's own terms."""
    problems: list[str] = []
    for rule in policy.rules:
        for key in rule.requires:
            if key not in TERMS_BY_KEY:
                problems.append(f"{rule.id}: unknown term '{key}'")
        if rule.expression:
            try:
                unknown = names_in(rule.expression) - set(rule.requires)
            except SyntaxError as exc:
                problems.append(f"{rule.id}: expression does not parse ({exc.msg})")
                continue
            if unknown:
                problems.append(f"{rule.id}: expression uses terms not in requires: {sorted(unknown)}")
        if rule.applies_if:
            try:
                for key in names_in(rule.applies_if):
                    if key not in TERMS_BY_KEY:
                        problems.append(f"{rule.id}: applies_if uses unknown term '{key}'")
            except SyntaxError as exc:
                problems.append(f"{rule.id}: applies_if does not parse ({exc.msg})")
    return problems
