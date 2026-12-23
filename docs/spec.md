# Spec reference

An slo-kit spec is a YAML file that describes one service and its SLOs. The machine-readable
definition is [`schema/slo.schema.json`](../schema/slo.schema.json) (JSON Schema 2020-12);
`slo-kit validate` checks it and then applies the semantic rules listed at the end of this page.

Editors that understand JSON Schema (for example VS Code with the YAML extension) can validate
as you type if you add this first line to a spec:

```yaml
# yaml-language-server: $schema=../schema/slo.schema.json
```

## Complete example

```yaml
version: 1
service: checkout-api
description: Public checkout API.
labels:                      # added to every rule and alert of this service
  team: payments
slos:
  - name: availability
    description: Share of requests that do not fail with a server error.
    objective: 99.9          # percent
    period: 30d              # rolling window; default 30d
    labels: {tier: "1"}      # merged over the service labels
    sli:
      ratio:
        bad: sum(rate(http_requests_total{job="checkout-api",code=~"5.."}[{{window}}]))
        total: sum(rate(http_requests_total{job="checkout-api"}[{{window}}]))
    alerting:
      name: CheckoutAvailabilityBurn          # default: CheckoutApiAvailabilityErrorBudgetBurn
      summary: Checkout is failing requests
      description: Optional; a useful default is generated.
      runbook_url: https://runbooks.example.com/checkout-api/availability
      labels: {component: api}                # on both page and ticket alerts
      annotations: {dashboard: https://grafana.example.com/d/slo-kit-checkout-api}
      page:
        labels: {severity: critical}          # default severity label is "page"
      ticket:
        windows:                              # replaces the default ticket windows
          - {long: 3d, short: 6h, budget_consumed: 10}
```

## Top level

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `version` | `1` | yes | Spec format version. |
| `service` | name | yes | Service name. Lower case letters, digits, `-` and `_`, up to 63 characters. Used in rule group names, the `slo_service` label, the default alert name and the dashboard file name. |
| `description` | string | no | Shown on the dashboard. |
| `labels` | map | no | Labels added to every recording rule (and therefore every alert) of the service. |
| `slos` | list | yes | One or more SLOs. |

Several files may describe the same service; their SLOs end up in one rules file and one
dashboard. An SLO (`service/name`) may only be defined once.

## SLO

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | name | yes | Unique within the service. Becomes the `slo_name` label. |
| `objective` | number | yes | Target percentage of good events, greater than 0 and less than 100. `99.9` means an error budget of 0.1%. |
| `period` | duration | no | Rolling compliance period. Default `30d`. |
| `description` | string | no | Shown on the dashboard. |
| `labels` | map | no | Merged over the service labels. |
| `sli` | object | yes | Exactly one of `ratio` or `latency`. |
| `alerting` | object | no | Alert settings. Alerts are on by default. |

**Durations** use a positive integer and one unit: `s`, `m`, `h`, `d` or `w` (`5m`, `6h`, `28d`).
Compound durations such as `1h30m` are not accepted, because the value becomes part of a
recording rule name.

## SLI: `ratio`

An events-based SLI from two PromQL queries: `total` and exactly one of `good` or `bad`.

```yaml
sli:
  ratio:
    good: sum(rate(jobs_total{outcome="success"}[{{window}}]))
    total: sum(rate(jobs_total[{{window}}]))
```

- Every query must contain `{{window}}`, which slo-kit replaces with each window (`5m`, `1h`,
  ... and the period).
- Each query should return **one series** per SLO (wrap it in `sum(...)`). If both queries return
  the same label sets the rules still work, with one alert per series, but `report` needs a
  single series.
- The error ratio is `bad / total`, or `1 - good / total`.
- If the `bad` series may not exist yet (no errors ever recorded), write
  `(sum(rate(errors_total[{{window}}])) or vector(0))`, otherwise the ratio has no data.

### Template variables

| Variable | Value |
| --- | --- |
| `{{window}}` | The window being recorded, e.g. `5m` or `30d`. Required in every query. |
| `{{service}}` | The service name. |
| `{{slo}}` | The SLO name. |

Whitespace inside the braces is allowed (`{{ window }}`). Unknown variables are an error.

## SLI: `latency`

The share of requests served within a threshold, from a Prometheus histogram.

```yaml
sli:
  latency:
    metric: http_request_duration_seconds   # base name, without _bucket or _count
    threshold: "0.3"                        # le value of the bucket that counts as good
    selector: job="search",route="/q"       # optional label matchers, braces optional
```

This generates:

```promql
1 - (
  sum(rate(http_request_duration_seconds_bucket{job="search",route="/q",le="0.3"}[5m]))
  /
  sum(rate(http_request_duration_seconds_count{job="search",route="/q"}[5m]))
)
```

- `threshold` must be an existing bucket boundary, written **exactly as the `le` label value
  appears in Prometheus**. Prefer a string. Prometheus 3 normalises `le` values to float
  format, so a boundary of 1 is stored as `le="1.0"`; Prometheus 2 kept whatever the client
  exposed (often `le="1"`). A number is rendered as Python prints it (`0.25`, `1.0`).
- Do not match on `le` in `selector`; `validate` rejects it.
- Native histograms are not supported yet (see the roadmap).

## Alerting

| Field | Type | Description |
| --- | --- | --- |
| `enabled` | bool | Default `true`. `false` generates recording rules and a dashboard but no alerts. |
| `name` | string | Alert name, shared by the page and the ticket rule. Default `<Service><Slo>ErrorBudgetBurn`. |
| `summary` | string | `summary` annotation. A default is generated. |
| `description` | string | `description` annotation. The default explains the objective, the policy and the current error ratio. |
| `runbook_url` | URL | `runbook_url` annotation. `validate` warns when it is missing. |
| `labels` | map | Added to both alerts. |
| `annotations` | map | Extra annotations for both alerts. |
| `page` | severity | Page policy. |
| `ticket` | severity | Ticket policy. |

### Severity (`page`, `ticket`)

| Field | Type | Description |
| --- | --- | --- |
| `enabled` | bool | Default `true`. |
| `labels` | map | Merged over `{severity: page}` or `{severity: ticket}`. |
| `windows` | list | Replaces the default windows for this severity. |

Defaults (SRE Workbook, see [ADR 0001](adr/0001-multi-window-multi-burn-rate-alerting.md)):

| Severity | Long | Short | Burn rate |
| --- | --- | --- | --- |
| page | 1h | 5m | 14.4 |
| page | 6h | 30m | 6 |
| ticket | 1d | 2h | 3 |
| ticket | 3d | 6h | 1 |

### Window

| Field | Type | Description |
| --- | --- | --- |
| `long` | duration | Long window. |
| `short` | duration | Short window; must be shorter than `long`. About 1/12 of `long` works well. |
| `burn_rate` | number | Fire when errors arrive this many times faster than the budget allows. |
| `budget_consumed` | number | Alternative to `burn_rate`: fire when this percentage of the period's budget would be spent within `long`. The burn rate is derived as `budget_consumed / 100 * period / long`. |

Give exactly one of `burn_rate` or `budget_consumed`. A window fires when both
`error_ratio[long] > burn_rate * error_budget` and `error_ratio[short] > burn_rate * error_budget`.

## Generated names

| Name | Kind | Value |
| --- | --- | --- |
| `slo_kit:sli_error:ratio_rate<window>` | recording rule | Error ratio over the window, 0 to 1. |
| `slo_kit:objective:ratio` | recording rule | Objective as a ratio (`0.999`). |
| `slo_kit:error_budget:ratio` | recording rule | Error budget as a ratio (`0.001`). |
| `slo_kit:error_budget_remaining:ratio` | recording rule | `1 - error_ratio[period] / budget`. Negative once the budget is spent. |
| `slo-kit:<service>:<slo>:sli` | rule group | Window ratios, default evaluation interval. |
| `slo-kit:<service>:<slo>:period` | rule group | Period ratio and budget rules, evaluated every 5m. |
| `slo-kit:<service>:<slo>:alerts` | rule group | The page and ticket alerts. |

Every recorded series carries `slo_service`, `slo_name` and the spec's labels. Those two label
names are reserved.

Output files: `<out>/rules/<service>.rules.yaml` and `<out>/dashboards/<service>.json`.

## Semantic checks

Beyond the schema, `validate` reports:

- duplicate SLO names in a service, or the same `service/name` in two files;
- reserved labels (`slo_service`, `slo_name`) in `labels`;
- queries without `{{window}}`, or with unknown template variables;
- `le` in a latency `selector`;
- a `short` window that is not shorter than its `long` window;
- a `long` window longer than the period;
- a threshold that can never be crossed (`burn_rate * error_budget >= 1`);
- a `runbook_url` that is not an http(s) URL;
- (warning) alerts without a `runbook_url`. `--strict` turns warnings into errors.
