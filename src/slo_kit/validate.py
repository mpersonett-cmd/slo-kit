"""Schema and semantic validation of SLO spec files."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from . import durations
from .model import SLO, LatencySLI, RatioSLI, Spec, build_spec
from .promql import TEMPLATE_VARIABLES, template_variables
from .schema import load_schema

ERROR = "error"
WARNING = "warning"

#: Labels slo-kit sets itself; specs may not override them.
RESERVED_LABELS = frozenset({"slo_service", "slo_name"})


@dataclass(frozen=True)
class Diagnostic:
    file: str
    path: str
    message: str
    level: str = ERROR

    def __str__(self) -> str:
        location = f"{self.file}:{self.path}" if self.path else self.file
        prefix = "warning: " if self.level == WARNING else ""
        return f"{location}: {prefix}{self.message}"


@dataclass
class LoadResult:
    specs: list[Spec]
    diagnostics: list[Diagnostic]

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.level == ERROR]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.level == WARNING]

    @property
    def slos(self) -> list[SLO]:
        return [slo for spec in self.specs for slo in spec.slos]


def format_path(parts: Iterable[Any]) -> str:
    """``["slos", 0, "sli"]`` -> ``slos[0].sli``."""
    text = ""
    for part in parts:
        if isinstance(part, int):
            text += f"[{part}]"
        else:
            text += f".{part}" if text else str(part)
    return text


_ONE_OF_HINTS = (
    ({"ratio", "latency"}, "sli needs exactly one of 'ratio' or 'latency'"),
    ({"good", "bad"}, "give 'total' and exactly one of 'good' or 'bad'"),
    ({"burn_rate", "budget_consumed"}, "give exactly one of 'burn_rate' or 'budget_consumed'"),
)


def _most_specific(error: ValidationError) -> ValidationError:
    """Descend into oneOf branches when one of them fails deeper in the document."""
    while error.context:
        deepest = max(error.context, key=lambda e: len(e.absolute_path))
        if len(deepest.absolute_path) <= len(error.absolute_path):
            break
        error = deepest
    return error


def _schema_message(error: ValidationError) -> str:
    if error.validator == "oneOf":
        # Name the alternatives from the branches' required keys rather than the raw schema.
        alternatives = {
            key for branch in error.validator_value for key in branch.get("required", [])
        }
        for options, hint in _ONE_OF_HINTS:
            if options <= alternatives:
                return hint
    return error.message


def schema_errors(document: Any, file: str) -> list[Diagnostic]:
    validator = Draft202012Validator(load_schema())
    found = []
    for error in validator.iter_errors(document):
        error = _most_specific(error)
        found.append(Diagnostic(file, format_path(error.absolute_path), _schema_message(error)))
    return sorted(set(found), key=lambda d: (d.path, d.message))


def _queries(slo: SLO) -> dict[str, str]:
    if isinstance(slo.sli, RatioSLI):
        return {f"sli.ratio.{key}": value for key, value in slo.sli.queries.items()}
    return {}


def semantic_errors(spec: Spec, file: str) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    seen: set[str] = set()
    reserved = sorted(RESERVED_LABELS & set(spec.labels))
    if reserved:
        found.append(Diagnostic(file, "labels", f"reserved label(s): {', '.join(reserved)}"))

    for slo in spec.slos:
        base = f"slos[{slo.index}]"

        def err(path: str, message: str, level: str = ERROR, base: str = base) -> None:
            found.append(Diagnostic(file, f"{base}.{path}" if path else base, message, level))

        if slo.name in seen:
            err("name", f"duplicate SLO name {slo.name!r} in service {spec.service!r}")
        seen.add(slo.name)

        # Service labels are merged into each SLO's; report those once, above.
        reserved = sorted((RESERVED_LABELS & set(slo.labels)) - set(spec.labels))
        if reserved:
            err("labels", f"reserved label(s): {', '.join(reserved)}")

        for path, query in _queries(slo).items():
            variables = template_variables(query)
            unknown = sorted(variables - TEMPLATE_VARIABLES)
            if unknown:
                names = ", ".join("{{" + name + "}}" for name in unknown)
                known = ", ".join("{{" + name + "}}" for name in sorted(TEMPLATE_VARIABLES))
                err(path, f"unknown template variable(s) {names}; known: {known}")
            if "window" not in variables:
                err(path, "query must use {{window}} as its range, e.g. rate(x[{{window}}])")

        if isinstance(slo.sli, LatencySLI) and "le=" in slo.sli.selector.replace(" ", ""):
            err("sli.latency.selector", "do not match on 'le'; set 'threshold' instead")

        period_seconds = durations.parse(slo.period)
        budget = slo.error_budget
        alerting = slo.alerting
        if alerting.enabled and not alerting.runbook_url:
            err(
                "alerting.runbook_url",
                "no runbook_url: responders will not know what to do",
                WARNING,
            )
        if alerting.runbook_url and not alerting.runbook_url.startswith(("http://", "https://")):
            err("alerting.runbook_url", "runbook_url must be an http(s) URL")

        for severity in alerting.active_severities:
            for i, window in enumerate(severity.windows):
                path = f"alerting.{severity.name}.windows[{i}]"
                long_s, short_s = durations.parse(window.long), durations.parse(window.short)
                if short_s >= long_s:
                    err(
                        path,
                        f"short window {window.short} must be shorter than long window "
                        f"{window.long}",
                    )
                if long_s > period_seconds:
                    err(path, f"long window {window.long} is longer than the period {slo.period}")
                limit = window.burn_rate * budget
                if limit >= 1:
                    err(
                        path,
                        f"burn rate {window.burn_rate} x error budget {budget} = {limit}: "
                        "the error ratio can never exceed 1, so this alert can never fire; "
                        "lower the burn rate or override the windows",
                    )
    return found


def load_document(path: Path) -> tuple[Any, list[Diagnostic]]:
    file = str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, [Diagnostic(file, "", f"cannot read file: {exc.strerror or exc}")]
    try:
        document = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"{mark.line + 1}:{mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        return None, [Diagnostic(file, where, f"invalid YAML: {problem}")]
    if document is None:
        return None, [Diagnostic(file, "", "file is empty")]
    return document, []


def load(paths: Sequence[str | Path]) -> LoadResult:
    """Load, validate and model every file. Files with errors are left out of ``specs``."""
    specs: list[Spec] = []
    diagnostics: list[Diagnostic] = []
    owners: dict[str, str] = {}
    for raw_path in paths:
        path = Path(raw_path)
        file = str(raw_path)
        document, problems = load_document(path)
        diagnostics.extend(problems)
        if problems:
            continue
        problems = schema_errors(document, file)
        diagnostics.extend(problems)
        if problems:
            continue
        spec = build_spec(document, source=file)
        problems = semantic_errors(spec, file)
        for slo in spec.slos:
            if slo.key in owners and owners[slo.key] != file:
                message = f"SLO {slo.key} is already defined in {owners[slo.key]}"
                problems.append(Diagnostic(file, f"slos[{slo.index}].name", message))
            owners.setdefault(slo.key, file)
        diagnostics.extend(problems)
        if not any(d.level == ERROR for d in problems):
            specs.append(spec)
    return LoadResult(specs, diagnostics)
