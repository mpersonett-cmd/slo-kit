"""Command line interface: ``slo-kit validate | generate | report``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from . import __version__, generate, report
from .prometheus import PrometheusClient, PrometheusError
from .validate import LoadResult, load

EXIT_OK = 0
EXIT_FAIL = 1


def _print_diagnostics(result: LoadResult, stream: TextIO) -> None:
    for diagnostic in result.diagnostics:
        print(diagnostic, file=stream)


def _load_or_fail(files: Sequence[str]) -> LoadResult | None:
    result = load(files)
    _print_diagnostics(result, sys.stderr)
    if result.errors:
        print(f"slo-kit: {len(result.errors)} error(s); nothing was done", file=sys.stderr)
        return None
    return result


def cmd_validate(args: argparse.Namespace) -> int:
    result = load(args.files)
    _print_diagnostics(result, sys.stderr)
    errors, warnings = len(result.errors), len(result.warnings)
    failed = errors > 0 or (args.strict and warnings > 0)
    if not args.quiet:
        verdict = "FAIL" if failed else "OK"
        print(
            f"{verdict}: {len(args.files)} file(s), {len(result.slos)} valid SLO(s), "
            f"{errors} error(s), {warnings} warning(s)"
        )
    return EXIT_FAIL if failed else EXIT_OK


def cmd_generate(args: argparse.Namespace) -> int:
    result = _load_or_fail(args.files)
    if result is None:
        return EXIT_FAIL
    files = generate.render(result.specs)
    out = Path(args.out)
    if args.check:
        changed = generate.stale(files, out)
        for relative in changed:
            print(f"{out / relative}: out of date", file=sys.stderr)
        if changed:
            print("slo-kit: run `slo-kit generate` and commit the result", file=sys.stderr)
            return EXIT_FAIL
        print(f"OK: {len(files)} file(s) in {out} are up to date")
        return EXIT_OK
    for path in generate.write(files, out):
        print(f"wrote {path}")
    return EXIT_OK


def _parse_headers(values: Sequence[str]) -> dict[str, str]:
    headers = {}
    for value in values:
        name, sep, content = value.partition(":")
        if not sep or not name.strip():
            raise argparse.ArgumentTypeError(
                f"--header must look like 'Name: value', got {value!r}"
            )
        headers[name.strip()] = content.strip()
    return headers


def cmd_report(args: argparse.Namespace) -> int:
    result = _load_or_fail(args.files)
    if result is None:
        return EXIT_FAIL
    slos = result.slos
    try:
        if args.from_file:
            snapshot = report.load_snapshot(Path(args.from_file).read_text(encoding="utf-8"))
        else:
            client = PrometheusClient(
                args.prometheus_url, timeout=args.timeout, headers=_parse_headers(args.header)
            )
            snapshot = report.collect(
                slos,
                client,
                use_recording_rules=args.use_recording_rules,
                source=args.prometheus_url,
            )
    except (OSError, ValueError, PrometheusError, argparse.ArgumentTypeError) as exc:
        print(f"slo-kit: {exc}", file=sys.stderr)
        return EXIT_FAIL

    if args.save_snapshot:
        Path(args.save_snapshot).write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
        print(f"saved snapshot to {args.save_snapshot}", file=sys.stderr)

    items, missing = report.statuses(slos, snapshot)
    for key in missing:
        print(f"warning: no data for {key} in snapshot", file=sys.stderr)
    if args.format == "json":
        sys.stdout.write(report.render_json(items, snapshot))
    elif args.format == "markdown":
        sys.stdout.write(report.render_markdown(items))
    else:
        sys.stdout.write(report.render_table(items))

    if args.fail_on:
        worst = report.STATUSES.index(args.fail_on)
        breached = [i for i in items if report.STATUSES.index(i.status) <= worst]
        if breached:
            names = ", ".join(f"{i.service}/{i.slo} ({i.status})" for i in breached)
            print(f"slo-kit: at or above '{args.fail_on}': {names}", file=sys.stderr)
            return EXIT_FAIL
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slo-kit",
        description="Define SLOs in YAML; generate Prometheus rules, burn-rate alerts and "
        "Grafana dashboards; report error budgets.",
    )
    parser.add_argument("--version", action="version", version=f"slo-kit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("validate", help="check spec files against the schema and SLO rules")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("--strict", action="store_true", help="treat warnings as errors")
    p.add_argument("-q", "--quiet", action="store_true", help="print only problems")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("generate", help="write recording rules, alerts and dashboards")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("-o", "--out", required=True, metavar="DIR", help="output directory")
    p.add_argument(
        "--check",
        action="store_true",
        help="write nothing; fail if the files in DIR differ from what would be generated",
    )
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("report", help="print error budget status")
    p.add_argument("files", nargs="+", metavar="FILE")
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "--prometheus-url",
        metavar="URL",
        default=os.environ.get("PROMETHEUS_URL"),
        help="Prometheus base URL (default: $PROMETHEUS_URL)",
    )
    source.add_argument("--from-file", metavar="PATH", help="read a saved snapshot instead")
    p.add_argument("--format", choices=("table", "json", "markdown"), default="table")
    p.add_argument("--save-snapshot", metavar="PATH", help="also save the raw query results")
    p.add_argument(
        "--use-recording-rules",
        action="store_true",
        help="query slo-kit recording rules instead of the raw SLI queries",
    )
    p.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="'NAME: VALUE'",
        help="extra HTTP header for Prometheus, e.g. for auth (repeatable)",
    )
    p.add_argument("--timeout", type=float, default=30.0, help="seconds per query (default 30)")
    p.add_argument(
        "--fail-on",
        choices=("page", "exhausted", "ticket", "low"),
        help="exit 1 if any SLO has this status or a more severe one",
    )
    p.set_defaults(func=cmd_report)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "report" and not (args.prometheus_url or args.from_file):
        parser.error("report needs --prometheus-url (or $PROMETHEUS_URL) or --from-file")
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
