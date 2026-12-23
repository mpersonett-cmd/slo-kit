"""Typed model of an SLO spec, built from a schema-valid document."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from . import burnrate
from .burnrate import DEFAULT_PERIOD, DEFAULT_POLICY

SEVERITIES = ("page", "ticket")


@dataclass(frozen=True)
class RatioSLI:
    total: str
    good: str | None = None
    bad: str | None = None

    @property
    def queries(self) -> dict[str, str]:
        found = {"good": self.good, "bad": self.bad, "total": self.total}
        return {key: value for key, value in found.items() if value is not None}


@dataclass(frozen=True)
class LatencySLI:
    metric: str
    threshold: str
    selector: str = ""


SLI = RatioSLI | LatencySLI


@dataclass(frozen=True)
class BurnWindow:
    """One AND-ed pair of windows: fire when both exceed ``burn_rate * budget``."""

    long: str
    short: str
    burn_rate: Decimal
    #: Set when the spec gave the window as a share of budget rather than a burn rate.
    budget_consumed: Decimal | None = None


@dataclass(frozen=True)
class Severity:
    name: str
    enabled: bool
    labels: dict[str, str]
    windows: tuple[BurnWindow, ...]


@dataclass(frozen=True)
class Alerting:
    enabled: bool
    name: str
    summary: str | None
    description: str | None
    runbook_url: str | None
    labels: dict[str, str]
    annotations: dict[str, str]
    severities: tuple[Severity, ...]

    @property
    def active_severities(self) -> tuple[Severity, ...]:
        if not self.enabled:
            return ()
        return tuple(severity for severity in self.severities if severity.enabled)


@dataclass(frozen=True)
class SLO:
    service: str
    name: str
    objective: Decimal
    period: str
    sli: SLI
    alerting: Alerting
    description: str = ""
    labels: dict[str, str] = field(default_factory=dict)
    source: str = "<memory>"
    index: int = 0

    @property
    def error_budget(self) -> Decimal:
        return burnrate.error_budget(self.objective)

    @property
    def key(self) -> str:
        return f"{self.service}/{self.name}"


@dataclass(frozen=True)
class Spec:
    service: str
    slos: tuple[SLO, ...]
    description: str = ""
    labels: dict[str, str] = field(default_factory=dict)
    source: str = "<memory>"


def camel(text: str) -> str:
    """``checkout-api`` -> ``CheckoutApi``."""
    parts = text.replace("_", "-").split("-")
    return "".join(part[:1].upper() + part[1:] for part in parts if part)


def threshold_text(value: Any) -> str:
    """Render a latency threshold as the ``le`` label value to match."""
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    return repr(float(value))


def _windows(raw: list[dict[str, Any]], period: str) -> tuple[BurnWindow, ...]:
    windows = []
    for item in raw:
        if "budget_consumed" in item:
            consumed = burnrate.to_decimal(item["budget_consumed"])
            rate = burnrate.burn_rate_for_budget(consumed, period, item["long"])
            windows.append(BurnWindow(item["long"], item["short"], rate, consumed))
        else:
            rate = burnrate.to_decimal(item["burn_rate"])
            windows.append(BurnWindow(item["long"], item["short"], rate))
    return tuple(windows)


def _alerting(raw: dict[str, Any], service: str, slo_name: str, period: str) -> Alerting:
    severities = []
    for name in SEVERITIES:
        sev_raw = raw.get(name, {})
        if "windows" in sev_raw:
            windows = _windows(sev_raw["windows"], period)
        else:
            windows = tuple(BurnWindow(w.long, w.short, w.burn_rate) for w in DEFAULT_POLICY[name])
        labels = {"severity": name, **sev_raw.get("labels", {})}
        severities.append(Severity(name, sev_raw.get("enabled", True), labels, windows))
    return Alerting(
        enabled=raw.get("enabled", True),
        name=raw.get("name", f"{camel(service)}{camel(slo_name)}ErrorBudgetBurn"),
        summary=raw.get("summary"),
        description=raw.get("description"),
        runbook_url=raw.get("runbook_url"),
        labels=dict(raw.get("labels", {})),
        annotations=dict(raw.get("annotations", {})),
        severities=tuple(severities),
    )


def _sli(raw: dict[str, Any]) -> SLI:
    if "ratio" in raw:
        ratio = raw["ratio"]
        return RatioSLI(
            total=ratio["total"].strip(),
            good=ratio["good"].strip() if "good" in ratio else None,
            bad=ratio["bad"].strip() if "bad" in ratio else None,
        )
    latency = raw["latency"]
    return LatencySLI(
        metric=latency["metric"],
        threshold=threshold_text(latency["threshold"]),
        selector=latency.get("selector", "").strip().strip("{}").strip(),
    )


def build_spec(document: dict[str, Any], source: str = "<memory>") -> Spec:
    """Build a :class:`Spec` from a document that already passed schema validation."""
    service = document["service"]
    service_labels = dict(document.get("labels", {}))
    slos = []
    for index, raw in enumerate(document["slos"]):
        period = raw.get("period", DEFAULT_PERIOD)
        slos.append(
            SLO(
                service=service,
                name=raw["name"],
                objective=burnrate.to_decimal(raw["objective"]),
                period=period,
                sli=_sli(raw["sli"]),
                alerting=_alerting(raw.get("alerting", {}), service, raw["name"], period),
                description=raw.get("description", "").strip(),
                labels={**service_labels, **raw.get("labels", {})},
                source=source,
                index=index,
            )
        )
    return Spec(
        service=service,
        slos=tuple(slos),
        description=document.get("description", "").strip(),
        labels=service_labels,
        source=source,
    )
