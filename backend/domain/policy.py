"""Load the YAML credit policy and check it against the term taxonomy."""

from __future__ import annotations

import ast
from pathlib import Path

import yaml

from backend.domain.models import Policy
from backend.domain.taxonomy import TERMS_BY_KEY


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


def _is_test(node: ast.expr) -> bool:
    """A comparison, or comparisons joined by and / or / not. Anything else, such as a bare number, would
    count as true for almost every deal."""
    if isinstance(node, ast.BoolOp):
        return all(_is_test(v) for v in node.values)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _is_test(node.operand)
    return isinstance(node, ast.Compare)


def _expression_problems(expr: str) -> list[str]:
    tree = ast.parse(expr, mode="eval")
    out = [] if _is_test(tree.body) else [f"'{expr}' is not a yes or no test"]
    for cmp in (n for n in ast.walk(tree) if isinstance(n, ast.Compare)):
        names = {n.id for n in ast.walk(cmp) if isinstance(n, ast.Name)} & set(TERMS_BY_KEY)
        words = [n.value for n in ast.walk(cmp) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        for name in sorted(names):
            allowed = TERMS_BY_KEY[name].enum_values
            out += [
                f"{name} is never '{w}' (it can be {', '.join(allowed)})"
                for w in words
                if allowed and w not in allowed
            ]
    return out


def check_policy(policy: Policy) -> list[str]:
    """Every term a rule names must exist, expressions may only use the rule's own terms, and no rule may be
    written so that it can only pass."""
    problems: list[str] = [] if policy.rules else ["the rule set has no rules"]
    for rule in policy.rules:
        if not rule.requires:
            problems.append(f"{rule.id}: requires no term, so there is nothing to check")
        for key in rule.requires:
            if key not in TERMS_BY_KEY:
                problems.append(f"{rule.id}: unknown term '{key}'")
        if rule.expression:
            try:
                unknown = names_in(rule.expression) - set(rule.requires)
                problems += [f"{rule.id}: {p}" for p in _expression_problems(rule.expression)]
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
                problems += [f"{rule.id}: applies_if: {p}" for p in _expression_problems(rule.applies_if)]
            except SyntaxError as exc:
                problems.append(f"{rule.id}: applies_if does not parse ({exc.msg})")
    return problems
