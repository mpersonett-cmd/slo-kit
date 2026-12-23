from decimal import Decimal

import pytest

from slo_kit import burnrate
from slo_kit.burnrate import DEFAULT_POLICY, fmt


@pytest.mark.parametrize(
    ("objective", "budget"),
    [(99.9, "0.001"), (99.95, "0.0005"), (99, "0.01"), (99.999, "0.00001"), ("95", "0.05")],
)
def test_error_budget_is_exact(objective, budget):
    assert burnrate.error_budget(objective) == Decimal(budget)


@pytest.mark.parametrize("objective", [0, 100, 101, -5])
def test_error_budget_rejects_out_of_range(objective):
    with pytest.raises(ValueError, match="between 0 and 100"):
        burnrate.error_budget(objective)


def test_default_policy_matches_sre_workbook():
    rows = {
        name: [(w.long, w.short, fmt(w.burn_rate)) for w in windows]
        for name, windows in DEFAULT_POLICY.items()
    }
    assert rows == {
        "page": [("1h", "5m", "14.4"), ("6h", "30m", "6")],
        "ticket": [("1d", "2h", "3"), ("3d", "6h", "1")],
    }


@pytest.mark.parametrize(
    ("consumed", "long", "rate"),
    # Workbook table 5-8: budget spent within the long window of a 30 day period.
    [(2, "1h", "14.4"), (5, "6h", "6"), (10, "1d", "3"), (10, "3d", "1")],
)
def test_burn_rate_for_budget_reproduces_workbook(consumed, long, rate):
    assert burnrate.burn_rate_for_budget(consumed, "30d", long) == Decimal(rate)


def test_burn_rate_for_budget_depends_on_period():
    assert burnrate.burn_rate_for_budget(2, "28d", "1h") == Decimal("13.44")
    assert burnrate.burn_rate_for_budget(2, "7d", "1h") == Decimal("3.36")


def test_burn_rate_for_budget_rounds_repeating_decimals():
    assert burnrate.burn_rate_for_budget(10, "28d", "3d") == Decimal("0.9333")


@pytest.mark.parametrize(("rate", "long"), [("14.4", "1h"), ("6", "6h"), ("3", "1d"), ("1", "3d")])
def test_budget_consumed_is_inverse(rate, long):
    consumed = burnrate.budget_consumed_for(Decimal(rate), "30d", long)
    assert burnrate.burn_rate_for_budget(consumed, "30d", long) == Decimal(rate)


@pytest.mark.parametrize(
    ("objective", "rate", "expected"),
    [(99.9, "14.4", "0.0144"), (99.9, "6", "0.006"), (99, "14.4", "0.144"), (99.5, "1", "0.005")],
)
def test_threshold_derives_from_objective(objective, rate, expected):
    budget = burnrate.error_budget(objective)
    assert burnrate.threshold(Decimal(rate), budget) == Decimal(expected)


def test_observed_burn_rate():
    assert burnrate.burn_rate(0.0144, Decimal("0.001")) == pytest.approx(14.4)
    assert burnrate.burn_rate(0, 0.001) == 0
    assert burnrate.burn_rate(None, 0.001) is None


@pytest.mark.parametrize(
    ("value", "text"),
    [("0.0010", "0.001"), ("14.40", "14.4"), ("6", "6"), ("100", "100"), ("0.00001", "0.00001")],
)
def test_fmt(value, text):
    assert fmt(Decimal(value)) == text
