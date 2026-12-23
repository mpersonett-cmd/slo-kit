# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed

- promtool unit tests no longer fail at random. Each test file now sets `group_eval_order`, so the
  ratio groups run before the alerts that read them.

## [0.1.0] - 2026-12-23

First release.

### Added

- YAML SLO spec (version 1) with a JSON Schema at `schema/slo.schema.json`.
- SLI types: `ratio` (good/total or bad/total PromQL) and `latency` (histogram bucket
  threshold). Query templates support `{{window}}`, `{{service}}` and `{{slo}}`.
- `slo-kit validate`: schema and semantic checks with `file:path: message` errors, warnings
  for missing runbooks, and `--strict`.
- `slo-kit generate`: Prometheus recording rules for the SLI error ratio over 5m, 30m, 1h, 2h,
  6h, 1d, 3d and the SLO period; error budget recording rules; multi-window, multi-burn-rate
  alerts (SRE Workbook defaults, overridable per severity by burn rate or by share of budget);
  one Grafana dashboard per service. `--check` fails when committed output is stale.
- `slo-kit report`: error budget status from Prometheus or a saved snapshot, as a table,
  Markdown or JSON, with `--fail-on` for pipeline gates.
- Examples with committed generated output, promtool unit tests for the generated alerts, and
  a Docker Compose demo (sample app, load generator, Prometheus, Grafana).

[Unreleased]: https://github.com/mpersonett-cmd/slo-kit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mpersonett-cmd/slo-kit/releases/tag/v0.1.0
