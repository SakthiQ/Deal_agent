"""The locked policy (PDR §22.2) loads and agrees with the term list."""

import pytest
from simpleeval import simple_eval

from backend.config import DEFAULT_POLICY
from backend.domain.models import Policy, PolicyRule
from backend.domain.policy import check_policy, load_policy


@pytest.fixture(scope="module")
def policy() -> Policy:
    return load_policy(DEFAULT_POLICY)


def test_twelve_rules(policy: Policy) -> None:
    assert [r.id for r in policy.rules] == [f"CR-{i:02d}" for i in range(1, 13)]


def test_rule_types(policy: Policy) -> None:
    threshold = {r.id for r in policy.rules if r.type == "threshold"}
    assert threshold == {"CR-01", "CR-02", "CR-03", "CR-04", "CR-05", "CR-08"}
    llm = {r.id for r in policy.rules if r.check == "llm"}
    assert llm == {"CR-06", "CR-07", "CR-10", "CR-11", "CR-12"}


def test_fail_scores_match_the_spec(policy: Policy) -> None:
    scores = {r.id: r.fail_score for r in policy.rules}
    assert scores["CR-11"] == 20  # Critical: SPV without a guarantor
    assert scores["CR-10"] == 9  # Medium
    assert scores["CR-08"] == 8  # Medium
    assert all(
        scores[r] == 12
        for r in ("CR-01", "CR-02", "CR-03", "CR-04", "CR-05", "CR-06", "CR-07", "CR-09", "CR-12")
    )


@pytest.mark.parametrize(
    ("rule_id", "values", "expected"),
    [
        ("CR-01", {"loan_amount": 5_000_000, "collateral_value": 8_000_000}, True),  # LTV 0.625
        ("CR-01", {"loan_amount": 7_000_000, "collateral_value": 8_000_000}, False),
        ("CR-02", {"max_leverage_ratio": 4.0}, True),
        ("CR-02", {"max_leverage_ratio": 4.5}, False),
        ("CR-03", {"min_dscr": 1.20}, False),
        ("CR-04", {"tenor_months": 108}, False),  # nine years
        ("CR-08", {"reporting_days_quarterly": 90}, False),
    ],
)
def test_expressions_evaluate(policy: Policy, rule_id: str, values: dict, expected: bool) -> None:
    rule = next(r for r in policy.rules if r.id == rule_id)
    assert rule.expression
    assert simple_eval(rule.expression, names=values) is expected


def test_checker_catches_unknown_terms() -> None:
    bad = Policy(
        rule_set="x",
        version="1",
        rules=[
            PolicyRule(
                id="X-1",
                title="t",
                category="financial",
                type="threshold",
                check="deterministic",
                requires=["no_such_term"],
                expression="no_such_term > other",
                severity_if_fail="low",
            )
        ],
    )
    problems = check_policy(bad)
    assert any("unknown term" in p for p in problems)
    assert any("not in requires" in p for p in problems)


def test_rule_shape_is_enforced() -> None:
    with pytest.raises(ValueError, match="needs an expression"):
        PolicyRule(
            id="X",
            title="t",
            category="legal",
            type="threshold",
            check="deterministic",
            requires=["margin"],
            severity_if_fail="low",
        )
    with pytest.raises(ValueError, match="needs criteria"):
        PolicyRule(
            id="X",
            title="t",
            category="legal",
            type="presence",
            check="llm",
            requires=["cross_default"],
            absence_keywords=["x"],
            severity_if_fail="low",
        )


def test_the_web_app_names_the_term_groups_as_the_term_list_does() -> None:
    from backend.config import PROJECT_DIR
    from backend.domain.taxonomy import GROUP_NAMES

    labels = (PROJECT_DIR / "frontend/src/lib/format.ts").read_text("utf-8")
    assert all(f'{gid}: "{name}"' in labels for gid, name in GROUP_NAMES.items())
