"""PromQL rendering: template substitution, SLI error ratios and rule names."""

from __future__ import annotations

import re

from .model import SLO, LatencySLI, RatioSLI

#: Variables a query template may use.
TEMPLATE_VARIABLES = frozenset({"window", "service", "slo"})

_TEMPLATE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

OBJECTIVE_RECORD = "slo_kit:objective:ratio"
ERROR_BUDGET_RECORD = "slo_kit:error_budget:ratio"
BUDGET_REMAINING_RECORD = "slo_kit:error_budget_remaining:ratio"


def sli_error_record(window: str) -> str:
    """Name of the recording rule that holds the SLI error ratio over ``window``."""
    return f"slo_kit:sli_error:ratio_rate{window}"


def template_variables(query: str) -> set[str]:
    return set(_TEMPLATE.findall(query))


def render(query: str, *, window: str, slo: SLO) -> str:
    values = {"window": window, "service": slo.service, "slo": slo.name}

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise KeyError(f"unknown template variable {{{{{name}}}}}")
        return values[name]

    return _TEMPLATE.sub(replace, query)


def slo_selector(slo: SLO) -> str:
    """Label matchers that pick out one SLO's recorded series."""
    return f'{{slo_service="{slo.service}",slo_name="{slo.name}"}}'


def _join_matchers(*parts: str) -> str:
    matchers = ",".join(part for part in parts if part)
    return "{" + matchers + "}" if matchers else ""


def error_ratio(slo: SLO, window: str) -> str:
    """PromQL for the share of bad events over ``window``, between 0 and 1."""
    sli = slo.sli
    if isinstance(sli, RatioSLI):
        total = render(sli.total, window=window, slo=slo)
        if sli.bad is not None:
            bad = render(sli.bad, window=window, slo=slo)
            return f"({bad})\n/\n({total})"
        assert sli.good is not None
        good = render(sli.good, window=window, slo=slo)
        return f"1 - (\n  ({good})\n  /\n  ({total})\n)"
    if isinstance(sli, LatencySLI):
        le = sli.threshold.replace("\\", "\\\\").replace('"', '\\"')
        bucket = _join_matchers(sli.selector, f'le="{le}"')
        count = _join_matchers(sli.selector)
        good = f"sum(rate({sli.metric}_bucket{bucket}[{window}]))"
        total = f"sum(rate({sli.metric}_count{count}[{window}]))"
        return f"1 - (\n  {good}\n  /\n  {total}\n)"
    raise TypeError(f"unsupported SLI type {type(sli).__name__}")
