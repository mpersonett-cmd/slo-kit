"""Grafana dashboards: one per service, one row of panels per SLO."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from .burnrate import fmt
from .model import SLO
from .promql import BUDGET_REMAINING_RECORD, sli_error_record, slo_selector

DATASOURCE = {"type": "prometheus", "uid": "${datasource}"}
BURN_RATE_WINDOWS = ("5m", "1h", "6h", "1d", "3d")


class _Ids:
    def __init__(self) -> None:
        self.value = 0

    def next(self) -> int:
        self.value += 1
        return self.value


def _target(expr: str, legend: str, ref: str = "A") -> dict[str, Any]:
    return {
        "datasource": DATASOURCE,
        "expr": expr,
        "legendFormat": legend,
        "range": True,
        "refId": ref,
    }


def _thresholds(steps: Sequence[tuple[float | None, str]]) -> dict[str, Any]:
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for v, c in steps]}


def _stat(
    ids: _Ids,
    title: str,
    expr: str,
    grid: dict[str, int],
    *,
    unit: str,
    thresholds: Sequence[tuple[float | None, str]],
    decimals: int,
    description: str,
) -> dict[str, Any]:
    return {
        "id": ids.next(),
        "type": "stat",
        "title": title,
        "description": description,
        "datasource": DATASOURCE,
        "gridPos": grid,
        "targets": [_target(expr, title)],
        "fieldConfig": {
            "defaults": {
                "unit": unit,
                "decimals": decimals,
                "color": {"mode": "thresholds"},
                "thresholds": _thresholds(thresholds),
            },
            "overrides": [],
        },
        "options": {
            "colorMode": "value",
            "graphMode": "area",
            "justifyMode": "auto",
            "textMode": "auto",
            "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        },
    }


def _timeseries(
    ids: _Ids,
    title: str,
    targets: list[dict[str, Any]],
    grid: dict[str, int],
    *,
    unit: str,
    description: str,
    thresholds: Sequence[tuple[float | None, str]] | None = None,
) -> dict[str, Any]:
    custom: dict[str, Any] = {
        "drawStyle": "line",
        "lineWidth": 1,
        "fillOpacity": 10,
        "showPoints": "never",
        "spanNulls": True,
    }
    defaults: dict[str, Any] = {"unit": unit, "custom": custom}
    if thresholds:
        custom["thresholdsStyle"] = {"mode": "dashed"}
        defaults["thresholds"] = _thresholds(thresholds)
    return {
        "id": ids.next(),
        "type": "timeseries",
        "title": title,
        "description": description,
        "datasource": DATASOURCE,
        "gridPos": grid,
        "targets": targets,
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"},
        },
    }


def _burn_rate_steps(slo: SLO) -> list[tuple[float | None, str]]:
    colors = {"page": "red", "ticket": "orange"}
    steps: dict[float, str] = {}
    for severity in slo.alerting.active_severities:
        for window in severity.windows:
            rate = float(window.burn_rate)
            # A page threshold wins over a ticket threshold at the same rate.
            if steps.get(rate) != "red":
                steps[rate] = colors.get(severity.name, "orange")
    return [(None, "green"), *sorted(steps.items())]


def slo_panels(slo: SLO, ids: _Ids, y: int) -> tuple[list[dict[str, Any]], int]:
    """Return the panels for one SLO starting at row ``y`` and the next free row."""
    sel = slo_selector(slo)
    budget = fmt(slo.error_budget)
    objective = float(slo.objective) / 100
    period_ratio = f"{sli_error_record(slo.period)}{sel}"
    title = f"{slo.name}: {fmt(slo.objective)}% over {slo.period}"
    panels: list[dict[str, Any]] = [
        {
            "id": ids.next(),
            "type": "row",
            "title": title,
            "collapsed": False,
            "gridPos": {"h": 1, "w": 24, "x": 0, "y": y},
            "panels": [],
        }
    ]
    y += 1
    sli_steps = [(None, "red"), (objective, "green")]
    budget_steps = [(None, "red"), (0, "orange"), (0.25, "green")]
    burn_steps = _burn_rate_steps(slo)
    panels += [
        _stat(
            ids,
            "Objective",
            f"vector({fmt(slo.objective / 100)})",
            {"h": 4, "w": 4, "x": 0, "y": y},
            unit="percentunit",
            thresholds=[(None, "blue")],
            decimals=3,
            description=slo.description or "Target share of good events.",
        ),
        _stat(
            ids,
            f"SLI ({slo.period})",
            f"1 - {period_ratio}",
            {"h": 4, "w": 5, "x": 4, "y": y},
            unit="percentunit",
            thresholds=sli_steps,
            decimals=3,
            description="Share of good events over the SLO period.",
        ),
        _stat(
            ids,
            "Error budget remaining",
            f"{BUDGET_REMAINING_RECORD}{sel}",
            {"h": 4, "w": 5, "x": 9, "y": y},
            unit="percentunit",
            thresholds=budget_steps,
            decimals=1,
            description="Share of the period's error budget not yet spent.",
        ),
        _stat(
            ids,
            "Burn rate (1h)",
            f"{sli_error_record('1h')}{sel} / {budget}",
            {"h": 4, "w": 5, "x": 14, "y": y},
            unit="x",
            thresholds=burn_steps,
            decimals=2,
            description="1 means the budget lasts exactly the period.",
        ),
        _stat(
            ids,
            "Burn rate (6h)",
            f"{sli_error_record('6h')}{sel} / {budget}",
            {"h": 4, "w": 5, "x": 19, "y": y},
            unit="x",
            thresholds=burn_steps,
            decimals=2,
            description="1 means the budget lasts exactly the period.",
        ),
    ]
    y += 4
    panels += [
        _timeseries(
            ids,
            "SLI",
            [
                _target(f"1 - {sli_error_record('5m')}{sel}", "5m", "A"),
                _target(f"1 - {sli_error_record('1h')}{sel}", "1h", "B"),
            ],
            {"h": 8, "w": 12, "x": 0, "y": y},
            unit="percentunit",
            thresholds=sli_steps,
            description="Dashed line: the objective.",
        ),
        _timeseries(
            ids,
            "Error budget remaining",
            [_target(f"{BUDGET_REMAINING_RECORD}{sel}", "remaining", "A")],
            {"h": 8, "w": 12, "x": 12, "y": y},
            unit="percentunit",
            thresholds=budget_steps,
            description="Below zero the SLO is breached.",
        ),
    ]
    y += 8
    burn_targets = [
        _target(f"{sli_error_record(w)}{sel} / {budget}", w, chr(ord("A") + i))
        for i, w in enumerate(BURN_RATE_WINDOWS)
    ]
    panels.append(
        _timeseries(
            ids,
            "Burn rate by window",
            burn_targets,
            {"h": 8, "w": 24, "x": 0, "y": y},
            unit="x",
            thresholds=burn_steps,
            description="Dashed lines: alert burn-rate thresholds (red pages, orange tickets).",
        )
    )
    return panels, y + 8


def dashboard(service: str, slos: Sequence[SLO], description: str = "") -> dict[str, Any]:
    ids = _Ids()
    panels: list[dict[str, Any]] = []
    y = 0
    for slo in slos:
        new, y = slo_panels(slo, ids, y)
        panels.extend(new)
    return {
        "uid": f"slo-kit-{service}"[:40],
        "title": f"SLOs / {service}",
        "description": description or f"Service level objectives for {service}.",
        "tags": ["slo", "slo-kit", service],
        "editable": True,
        "graphTooltip": 1,
        "schemaVersion": 39,
        "version": 1,
        "refresh": "1m",
        "time": {"from": "now-7d", "to": "now"},
        "timezone": "browser",
        "annotations": {"list": []},
        "templating": {
            "list": [
                {
                    "name": "datasource",
                    "label": "Data source",
                    "type": "datasource",
                    "query": "prometheus",
                    "current": {},
                    "hide": 0,
                    "refresh": 1,
                    "regex": "",
                    "options": [],
                }
            ]
        },
        "panels": panels,
    }


def dump_json(document: Any) -> str:
    return json.dumps(document, indent=2, sort_keys=False) + "\n"
