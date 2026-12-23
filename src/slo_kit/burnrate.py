"""Error budget and burn-rate math.

The burn rate is how fast a service spends its error budget compared with the rate that
would spend exactly the whole budget over the SLO period. A burn rate of 1 uses up the
budget at the end of the period; 14.4 uses it up in 1/14.4 of the period (about two days
of a 30 day period).

An alert window fires when the observed error ratio exceeds ``burn_rate * error_budget``.
Defaults follow chapter 5 of the Google SRE Workbook, "Alerting on SLOs".
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from . import durations

#: Windows that always get a recording rule, whatever the policy.
STANDARD_WINDOWS: tuple[str, ...] = ("5m", "30m", "1h", "2h", "6h", "1d", "3d")

DEFAULT_PERIOD = "30d"


@dataclass(frozen=True)
class DefaultWindow:
    long: str
    short: str
    burn_rate: Decimal


#: Multi-window, multi-burn-rate policy from the SRE Workbook (table 5-8).
#: At a 30 day period the four rows correspond to spending 2%, 5%, 10% and 10% of the budget.
DEFAULT_POLICY: dict[str, tuple[DefaultWindow, ...]] = {
    "page": (
        DefaultWindow("1h", "5m", Decimal("14.4")),
        DefaultWindow("6h", "30m", Decimal("6")),
    ),
    "ticket": (
        DefaultWindow("1d", "2h", Decimal("3")),
        DefaultWindow("3d", "6h", Decimal("1")),
    ),
}

_ONE_HUNDRED = Decimal(100)
_QUANTUM = Decimal("0.0001")


def to_decimal(value: float | int | str | Decimal) -> Decimal:
    """Convert without binary floating point noise (``99.9`` stays ``99.9``)."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def fmt(value: Decimal) -> str:
    """Render a decimal as plain PromQL-friendly text: ``0.001``, ``14.4``, ``6``."""
    return format(value.normalize(), "f")


def error_budget(objective_percent: float | Decimal) -> Decimal:
    """Allowed error ratio for an objective given in percent: 99.9 -> 0.001."""
    objective = to_decimal(objective_percent)
    if not Decimal(0) < objective < _ONE_HUNDRED:
        raise ValueError(f"objective must be between 0 and 100 (exclusive), got {objective}")
    return (_ONE_HUNDRED - objective) / _ONE_HUNDRED


def burn_rate_for_budget(
    budget_consumed_percent: float | Decimal, period: str, long: str
) -> Decimal:
    """Burn rate at which ``budget_consumed_percent`` of the budget is spent within ``long``.

    >>> burn_rate_for_budget(2, "30d", "1h")
    Decimal('14.4')
    """
    consumed = to_decimal(budget_consumed_percent) / _ONE_HUNDRED
    ratio = Decimal(durations.parse(period)) / Decimal(durations.parse(long))
    rate = (consumed * ratio).quantize(_QUANTUM, rounding=ROUND_HALF_EVEN)
    return rate.normalize()


def budget_consumed_for(burn_rate: float | Decimal, period: str, long: str) -> Decimal:
    """Percentage of the period's budget spent when burning at ``burn_rate`` for ``long``."""
    ratio = Decimal(durations.parse(long)) / Decimal(durations.parse(period))
    consumed = to_decimal(burn_rate) * ratio * _ONE_HUNDRED
    return consumed.quantize(_QUANTUM, rounding=ROUND_HALF_EVEN).normalize()


def threshold(burn_rate: float | Decimal, budget: Decimal) -> Decimal:
    """Error ratio above which a window is burning faster than ``burn_rate``."""
    return to_decimal(burn_rate) * budget


def burn_rate(error_ratio: float | None, budget: float | Decimal) -> float | None:
    """Observed burn rate for an error ratio, or ``None`` when there is no data."""
    if error_ratio is None:
        return None
    return error_ratio / float(budget)
