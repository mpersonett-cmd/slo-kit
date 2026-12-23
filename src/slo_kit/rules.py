"""Prometheus recording and alerting rules for SLOs."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import yaml

from . import durations
from .burnrate import STANDARD_WINDOWS, fmt
from .model import SLO, Severity
from .promql import (
    BUDGET_REMAINING_RECORD,
    ERROR_BUDGET_RECORD,
    OBJECTIVE_RECORD,
    error_ratio,
    sli_error_record,
    slo_selector,
)

#: Long-period ratios are costly and change slowly, so they are evaluated less often.
PERIOD_EVALUATION_INTERVAL = "5m"


def windows_for(slo: SLO) -> list[str]:
    """Short windows that need a recording rule: the standard set plus any policy windows."""
    windows = set(STANDARD_WINDOWS)
    for severity in slo.alerting.active_severities:
        for window in severity.windows:
            windows.update((window.long, window.short))
    windows.discard(slo.period)
    return sorted(windows, key=durations.sort_key)


def rule_labels(slo: SLO) -> dict[str, str]:
    return {"slo_service": slo.service, "slo_name": slo.name, **slo.labels}


def _record(name: str, expr: str, labels: dict[str, str]) -> dict[str, Any]:
    return {"record": name, "expr": expr, "labels": dict(labels)}


def recording_groups(slo: SLO) -> list[dict[str, Any]]:
    labels = rule_labels(slo)
    sli_rules = [
        _record(sli_error_record(window), error_ratio(slo, window), labels)
        for window in windows_for(slo)
    ]
    budget = fmt(slo.error_budget)
    selector = slo_selector(slo)
    period_rules = [
        _record(sli_error_record(slo.period), error_ratio(slo, slo.period), labels),
        _record(OBJECTIVE_RECORD, f"vector({fmt(slo.objective / 100)})", labels),
        _record(ERROR_BUDGET_RECORD, f"vector({budget})", labels),
        _record(
            BUDGET_REMAINING_RECORD,
            f"1 - ({sli_error_record(slo.period)}{selector} / {budget})",
            labels,
        ),
    ]
    prefix = f"slo-kit:{slo.service}:{slo.name}"
    return [
        {"name": f"{prefix}:sli", "rules": sli_rules},
        {"name": f"{prefix}:period", "interval": PERIOD_EVALUATION_INTERVAL, "rules": period_rules},
    ]


def alert_expr(slo: SLO, severity: Severity) -> str:
    """OR of every window pair; each pair ANDs a long and a short window over the threshold."""
    budget = fmt(slo.error_budget)
    selector = slo_selector(slo)
    clauses = []
    for window in severity.windows:
        limit = f"({fmt(window.burn_rate)} * {budget})"
        clauses.append(
            "(\n"
            f"  {sli_error_record(window.long)}{selector} > {limit}\n"
            "and\n"
            f"  {sli_error_record(window.short)}{selector} > {limit}\n"
            ")"
        )
    return "\nor\n".join(clauses)


def _default_summary(slo: SLO) -> str:
    return f"{slo.service} {slo.name} SLO is burning its error budget too fast"


def _default_description(slo: SLO, severity: Severity) -> str:
    windows = ", ".join(
        f"{fmt(w.burn_rate)}x over {w.long} and {w.short}" for w in severity.windows
    )
    return (
        f"{slo.service}/{slo.name} (objective {fmt(slo.objective)}% over {slo.period}, "
        f"error budget {fmt(slo.error_budget * 100)}%) is burning budget faster than "
        f"the {severity.name} policy allows ({windows}). "
        "Current long-window error ratio: {{ $value | humanizePercentage }}."
    )


def alert_rule(slo: SLO, severity: Severity) -> dict[str, Any]:
    alerting = slo.alerting
    annotations = {
        "summary": alerting.summary or _default_summary(slo),
        "description": alerting.description or _default_description(slo, severity),
    }
    if alerting.runbook_url:
        annotations["runbook_url"] = alerting.runbook_url
    annotations.update(alerting.annotations)
    return {
        "alert": alerting.name,
        "expr": alert_expr(slo, severity),
        "labels": {**alerting.labels, **severity.labels},
        "annotations": annotations,
    }


def alert_group(slo: SLO) -> dict[str, Any] | None:
    severities = slo.alerting.active_severities
    if not severities:
        return None
    return {
        "name": f"slo-kit:{slo.service}:{slo.name}:alerts",
        "rules": [alert_rule(slo, severity) for severity in severities],
    }


def rule_file(slos: Iterable[SLO]) -> dict[str, Any]:
    groups: list[dict[str, Any]] = []
    for slo in slos:
        groups.extend(recording_groups(slo))
        alerts = alert_group(slo)
        if alerts:
            groups.append(alerts)
    return {"groups": groups}


class _Dumper(yaml.SafeDumper):
    """Block style for multi-line strings so PromQL stays readable."""


def _str_representer(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str_representer)


def dump_yaml(document: Any, header: str = "") -> str:
    body = yaml.dump(
        document,
        Dumper=_Dumper,
        sort_keys=False,
        default_flow_style=False,
        width=1000,
        allow_unicode=True,
    )
    return header + body
