# slo-kit

[![CI](https://github.com/<YOUR_GITHUB_USER>/slo-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/<YOUR_GITHUB_USER>/slo-kit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**SLOs as code for Prometheus.** Write a service level objective in a dozen lines of YAML and
slo-kit generates everything you need to run it: recording rules for the SLI over every window,
multi-window multi-burn-rate alerts from the Google SRE Workbook with thresholds derived from
your objective, a Grafana dashboard per service, and an error budget report you can run in a
terminal or a CI pipeline. The output is plain Prometheus and Grafana configuration, checked
into git and reviewed like any other change. No operator, no database, no lock-in.

```text
$ slo-kit report --prometheus-url http://prometheus:9090 examples/*.yaml
SERVICE                SLO           OBJECTIVE  PERIOD  SLI      BUDGET USED  REMAINING  BURN 1h  BURN 6h  BURN 1d  BURN 3d  STATUS
checkout-api           availability  99.9%      30d     99.958%  42.0%        58.0%      0.35x    0.45x    0.50x    0.48x    OK
checkout-api           latency       99%        30d     99.390%  61.0%        39.0%      3.30x    3.40x    3.35x    2.10x    TICKET
order-events-consumer  processing    99.5%      30d     99.590%  82.0%        18.0%      0.62x    0.60x    0.72x    0.78x    LOW
search                 latency       99.5%      28d     99.710%  58.0%        42.0%      14.40x   6.20x    2.40x    1.20x    PAGE
```

## Why multi-window, multi-burn-rate alerts

Most SLO alerting is either too noisy or too late. "Error rate over 5 minutes is above the
budget" pages you for blips that cost almost nothing. "The 30 day SLI is below target" tells you
after the budget is already gone.

The [SRE Workbook](https://sre.google/workbook/alerting-on-slos/) fixes this by alerting on
**burn rate**: how fast you are spending the error budget compared with the pace that would
spend exactly all of it over the period. slo-kit uses its recommended policy:

| Severity | Fires when the error ratio exceeds | over the long window | AND the short window | i.e. budget spent |
| --- | --- | --- | --- | --- |
| page | 14.4 × budget | 1h | 5m | 2% in an hour |
| page | 6 × budget | 6h | 30m | 5% in six hours |
| ticket | 3 × budget | 1d | 2h | 10% in a day |
| ticket | 1 × budget | 3d | 6h | 10% in three days |

The long window proves enough budget is at stake; the short window makes the alert stop within
minutes of recovery. Because thresholds are `burn_rate × (1 − objective)`, one policy works for a
99% batch job and a 99.99% payment API. You can override the windows per severity, either as a
burn rate or as "percent of budget spent", in which case the burn rate is derived from your period.
The reasoning is recorded in [ADR 0001](docs/adr/0001-multi-window-multi-burn-rate-alerting.md).

## Quick start

```bash
git clone https://github.com/<YOUR_GITHUB_USER>/slo-kit && cd slo-kit
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/slo-kit validate examples/*.yaml
.venv/bin/slo-kit generate examples/*.yaml --out out/
.venv/bin/slo-kit report --from-file examples/snapshot.json examples/*.yaml
```

Then point Prometheus at `out/rules/*.yaml` (`rule_files:`) and import `out/dashboards/*.json`
into Grafana, or run the [demo](#demo) to see it all wired together.

## From spec to output

A spec ([`examples/checkout-api.yaml`](examples/checkout-api.yaml), trimmed):

```yaml
version: 1
service: checkout-api
labels:
  team: payments
slos:
  - name: availability
    objective: 99.9
    period: 30d
    sli:
      ratio:
        bad: sum(rate(http_requests_total{job="checkout-api",code=~"5.."}[{{window}}]))
        total: sum(rate(http_requests_total{job="checkout-api"}[{{window}}]))
    alerting:
      runbook_url: https://runbooks.example.com/checkout-api/availability
```

becomes, in [`examples/generated/rules/checkout-api.rules.yaml`](examples/generated/rules/checkout-api.rules.yaml),
one recording rule per window:

```yaml
- record: slo_kit:sli_error:ratio_rate1h
  expr: |-
    (sum(rate(http_requests_total{job="checkout-api",code=~"5.."}[1h])))
    /
    (sum(rate(http_requests_total{job="checkout-api"}[1h])))
  labels:
    slo_service: checkout-api
    slo_name: availability
    team: payments
```

error budget rules (`slo_kit:error_budget_remaining:ratio` and friends), and two alerts:

```yaml
- alert: CheckoutApiAvailabilityErrorBudgetBurn
  expr: |-
    (
      slo_kit:sli_error:ratio_rate1h{slo_service="checkout-api",slo_name="availability"} > (14.4 * 0.001)
    and
      slo_kit:sli_error:ratio_rate5m{slo_service="checkout-api",slo_name="availability"} > (14.4 * 0.001)
    )
    or
    (
      slo_kit:sli_error:ratio_rate6h{slo_service="checkout-api",slo_name="availability"} > (6 * 0.001)
    and
      slo_kit:sli_error:ratio_rate30m{slo_service="checkout-api",slo_name="availability"} > (6 * 0.001)
    )
  labels:
    severity: page
  annotations:
    summary: Checkout API is failing requests fast enough to threaten its 99.9% SLO
    description: 'checkout-api/availability (objective 99.9% over 30d, error budget 0.1%) is burning budget faster than the page policy allows (14.4x over 1h and 5m, 6x over 6h and 30m). Current long-window error ratio: {{ $value | humanizePercentage }}.'
    runbook_url: https://runbooks.example.com/checkout-api/availability
# ...and the same alert with severity: ticket for the 1d/2h and 3d/6h windows.
```

plus [`dashboards/checkout-api.json`](examples/generated/dashboards/checkout-api.json): a row per
SLO with the objective, SLI over the period, error budget remaining, current burn rates, and
burn rate history with the alert thresholds drawn in.

Latency SLOs take a histogram and a bucket boundary instead of queries:

```yaml
sli:
  latency:
    metric: search_request_duration_seconds
    threshold: "0.3"        # the le="0.3" bucket counts as good
    selector: job="search-api"
```

The full format is in the [spec reference](docs/spec.md).

## How it fits together

```mermaid
flowchart LR
  spec["SLO specs<br/>(YAML in git)"] --> validate["slo-kit validate<br/>JSON Schema + semantic checks"]
  validate --> generate["slo-kit generate"]
  generate --> rules["rules/&lt;service&gt;.rules.yaml<br/>recording rules + burn-rate alerts"]
  generate --> dash["dashboards/&lt;service&gt;.json<br/>Grafana"]
  rules --> prom[("Prometheus")]
  app["Your services<br/>/metrics"] --> prom
  prom --> am["Alertmanager<br/>page / ticket"]
  prom --> grafana["Grafana"]
  dash --> grafana
  prom --> report["slo-kit report<br/>table / Markdown / JSON"]
  snapshot["saved snapshot"] -.-> report
```

The CLI is a pure function from specs to files, so the natural home for it is CI: validate on
every pull request, fail if the committed output is stale (`generate --check`), and deploy the
rules with whatever already ships your Prometheus configuration.

## CLI reference

```text
slo-kit validate FILE... [--strict] [-q]
slo-kit generate FILE... --out DIR [--check]
slo-kit report   FILE... (--prometheus-url URL | --from-file PATH)
                 [--format table|markdown|json] [--save-snapshot PATH]
                 [--use-recording-rules] [--header 'Name: value']... [--timeout S]
                 [--fail-on page|exhausted|ticket|low]
```

**`validate`** checks each file against [`schema/slo.schema.json`](schema/slo.schema.json), then
semantic rules: `{{window}}` present in every query, short window shorter than long, no window
longer than the period, no alert that can never fire (`burn_rate × budget ≥ 1`), unique SLO names,
reserved labels. Errors print as `file:path: message`:

```text
payments.yaml:slos[0].sli.ratio.bad: query must use {{window}} as its range, e.g. rate(x[{{window}}])
payments.yaml:slos[1].alerting.page.windows[0]: burn rate 14.4 x error budget 0.1 = 1.44: the error ratio can never exceed 1, so this alert can never fire; lower the burn rate or override the windows
payments.yaml:slos[1].alerting.runbook_url: warning: no runbook_url: responders will not know what to do
```

Exit code 1 on errors (or warnings with `--strict`).

**`generate`** writes `rules/<service>.rules.yaml` and `dashboards/<service>.json` under `--out`.
Output is deterministic. `--check` writes nothing and exits 1 if any file differs, so CI can
catch hand edits and forgotten regenerations.

**`report`** prints, per SLO, the objective, SLI over the period, budget used and remaining,
burn rates and a status: `PAGE` or `TICKET` when the alert policy would fire, `EXHAUSTED` when the
budget is spent, `LOW` under 25% remaining, otherwise `OK`.

- By default it runs the raw SLI queries, so it works before the rules are deployed.
  `--use-recording-rules` queries the `slo_kit:*` series instead (cheaper on large setups).
- `--save-snapshot` stores the query results; `--from-file` reports from one offline. Useful for
  weekly SLO reviews, tests, and sharing a point-in-time view.
- `--format markdown` pastes straight into a review doc or a pull request comment.
- `--fail-on exhausted` exits 1 when any budget is spent or an SLO is burning fast enough to
  page: a one-line error budget policy gate for a deploy pipeline. Statuses rank
  `page > exhausted > ticket > low > ok`.
- `--header` adds HTTP headers (auth, multi-tenant `X-Scope-OrgID`). `PROMETHEUS_URL` is read
  from the environment.

## Demo

[`demo/`](demo/) runs the whole loop locally with Docker Compose: a small Python service with a
tunable error rate and latency, a load generator, Prometheus loaded with rules generated from
[`demo/slo/demo-app.yaml`](demo/slo/demo-app.yaml), and Grafana with the generated dashboard.

```bash
cd demo && docker compose up -d
open http://localhost:3000         # Grafana: SLOs / demo-app (anonymous admin)
open http://localhost:9090/alerts  # Prometheus alerts
```

Now break something and watch the budget burn:

```bash
curl 'http://localhost:8080/admin?error_rate=0.02'   # 2% errors = 20x burn: pages within minutes
curl 'http://localhost:8080/admin?latency_ms=120'    # ~12% of requests over 250ms: latency SLO burns
curl 'http://localhost:8080/admin?error_rate=0.0005&latency_ms=40'   # recover; the page resolves
slo-kit report --prometheus-url http://localhost:9090 demo/slo/demo-app.yaml
```

The period-long budget panels fill in after the first 5 minute evaluation of the period group.
After changing the spec, run `slo-kit generate demo/slo/demo-app.yaml --out demo/generated` and
`curl -X POST http://localhost:9090/-/reload`. `docker compose down -v` cleans up.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
make check      # ruff, pytest (150+ tests, ~99% coverage), validate, generate --check
make promtool   # promtool check rules + promtool unit tests of the generated alerts
```

Tests cover the burn-rate maths, threshold derivation, schema and semantic errors, golden files
for generated rules and dashboards ([`tests/golden/`](tests/golden/)), the CLI end to end against
a fake Prometheus HTTP server, and report rendering from fixtures. The
[`tests/promtool/`](tests/promtool/) suites feed synthetic series to the generated rules inside
Prometheus' own rule engine and assert that pages and tickets fire, and resolve, when they should.
CI runs all of it on Python 3.11 to 3.13 plus `promtool` from the official image.

## Roadmap

- Native histogram support for latency SLIs (`histogram_fraction`).
- Alertmanager inhibition snippet so a page silences the matching ticket.
- Time-slice ("good minutes") SLIs and composite SLOs across services.
- Cheaper long-period ratios built from the short-window recording rules.
- Low-traffic safeguards (minimum request count before an alert can fire).
- OpenSLO import.

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Changes to generated
output are reviewed as golden-file diffs, and alert changes come with a promtool test.

## License

[MIT](LICENSE)
