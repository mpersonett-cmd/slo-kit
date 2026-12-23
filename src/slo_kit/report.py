"""Error budget status, live from Prometheus or from a saved snapshot."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from . import durations
from .burnrate import fmt
from .model import SLO
from .promql import error_ratio, sli_error_record, slo_selector
from .rules import windows_for

SNAPSHOT_VERSION = 1
TABLE_BURN_WINDOWS = ("1h", "6h", "1d", "3d")
LOW_BUDGET = 0.25

#: Status values, most severe first.
STATUSES = ("page", "exhausted", "ticket", "low", "ok", "no data")


class Querier(Protocol):
    def query(self, expr: str) -> float | None: ...


@dataclass
class Status:
    service: str
    slo: str
    objective: float
    period: str
    sli: float | None
    budget_consumed: float | None
    budget_remaining: float | None
    burn_rates: dict[str, float | None] = field(default_factory=dict)
    firing: list[str] = field(default_factory=list)
    status: str = "no data"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def report_windows(slo: SLO) -> list[str]:
    return [slo.period, *windows_for(slo)]


def collect(
    slos: Sequence[SLO],
    querier: Querier,
    *,
    use_recording_rules: bool = False,
    source: str = "",
) -> dict[str, Any]:
    """Query every window of every SLO and return a snapshot document."""
    results: dict[str, Any] = {}
    for slo in slos:
        ratios: dict[str, float | None] = {}
        for window in report_windows(slo):
            if use_recording_rules:
                expr = f"{sli_error_record(window)}{slo_selector(slo)}"
            else:
                expr = error_ratio(slo, window)
            ratios[window] = querier.query(expr)
        results[slo.key] = {"error_ratio": ratios}
    return {
        "version": SNAPSHOT_VERSION,
        "taken_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "source": source,
        "slos": results,
    }


def load_snapshot(text: str) -> dict[str, Any]:
    document = json.loads(text)
    if not isinstance(document, dict) or document.get("version") != SNAPSHOT_VERSION:
        raise ValueError(f"not a slo-kit snapshot (expected version {SNAPSHOT_VERSION})")
    if not isinstance(document.get("slos"), dict):
        raise ValueError("snapshot has no 'slos' object")
    return document


def _over(value: float | None, limit: float) -> bool:
    return value is not None and value > limit


def evaluate(slo: SLO, ratios: dict[str, float | None]) -> Status:
    """Compute budget figures and the alert policy outcome from error ratios by window."""
    budget = float(slo.error_budget)
    period_ratio = ratios.get(slo.period)
    sli = consumed = remaining = None
    if period_ratio is not None:
        sli = 1 - period_ratio
        consumed = period_ratio / budget
        remaining = 1 - consumed
    windows = sorted(ratios, key=durations.sort_key)
    burn_rates = {w: (None if ratios[w] is None else ratios[w] / budget) for w in windows}

    firing = []
    for severity in slo.alerting.active_severities:
        for window in severity.windows:
            limit = float(window.burn_rate) * budget
            if _over(ratios.get(window.long), limit) and _over(ratios.get(window.short), limit):
                firing.append(severity.name)
                break

    if "page" in firing:
        status = "page"
    elif remaining is not None and remaining <= 0:
        status = "exhausted"
    elif "ticket" in firing:
        status = "ticket"
    elif remaining is None:
        status = "no data"
    elif remaining < LOW_BUDGET:
        status = "low"
    else:
        status = "ok"
    return Status(
        service=slo.service,
        slo=slo.name,
        objective=float(slo.objective),
        period=slo.period,
        sli=sli,
        budget_consumed=consumed,
        budget_remaining=remaining,
        burn_rates=burn_rates,
        firing=firing,
        status=status,
    )


def statuses(slos: Sequence[SLO], snapshot: dict[str, Any]) -> tuple[list[Status], list[str]]:
    """Evaluate every SLO against a snapshot. Also returns the keys missing from it."""
    found, missing = [], []
    for slo in slos:
        entry = snapshot["slos"].get(slo.key)
        if entry is None:
            missing.append(slo.key)
            entry = {"error_ratio": {}}
        found.append(evaluate(slo, dict(entry.get("error_ratio", {}))))
    return found, missing


# Rendering ---------------------------------------------------------------------------------


def _pct(value: float | None, digits: int = 1) -> str:
    return "-" if value is None else f"{value * 100:.{digits}f}%"


def _rate(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}x"


def _objective(value: float) -> str:
    return fmt(Decimal(str(value))) + "%"


HEADERS = (
    "SERVICE",
    "SLO",
    "OBJECTIVE",
    "PERIOD",
    "SLI",
    "BUDGET USED",
    "REMAINING",
    *(f"BURN {w}" for w in TABLE_BURN_WINDOWS),
    "STATUS",
)


def rows(items: Sequence[Status]) -> list[list[str]]:
    table = []
    for item in items:
        table.append(
            [
                item.service,
                item.slo,
                _objective(item.objective),
                item.period,
                _pct(item.sli, 3),
                _pct(item.budget_consumed),
                _pct(item.budget_remaining),
                *(_rate(item.burn_rates.get(w)) for w in TABLE_BURN_WINDOWS),
                item.status.upper(),
            ]
        )
    return table


def render_table(items: Sequence[Status]) -> str:
    table = [list(HEADERS), *rows(items)]
    widths = [max(len(row[i]) for row in table) for i in range(len(HEADERS))]
    lines = [
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip() for row in table
    ]
    return "\n".join(lines) + "\n"


def render_markdown(items: Sequence[Status]) -> str:
    numeric = set(range(2, len(HEADERS) - 1))
    head = "| " + " | ".join(HEADERS) + " |"
    rule = "|" + "|".join("---:" if i in numeric else "---" for i in range(len(HEADERS))) + "|"
    body = ["| " + " | ".join(row) + " |" for row in rows(items)]
    return "\n".join([head, rule, *body]) + "\n"


def render_json(items: Sequence[Status], snapshot: dict[str, Any]) -> str:
    document = {
        "taken_at": snapshot.get("taken_at"),
        "source": snapshot.get("source", ""),
        "slos": [item.to_dict() for item in items],
    }
    return json.dumps(document, indent=2) + "\n"
