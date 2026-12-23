# ADR 0001: Alert on error budget burn rate over multiple windows

- Status: accepted
- Date: 2026-12-23

## Context

slo-kit turns an SLO into alerts. The alerts have to page a human for incidents that threaten
the SLO, and only for those. The usual approaches each fail in a known way:

| Approach | Failure |
| --- | --- |
| Alert when the error ratio over a short window (say 5m) exceeds the error budget | Pages for blips that cost a trivial share of the budget. Precision is poor. |
| Alert when the SLI over the whole period drops below the objective | Fires only after the budget is gone, and keeps firing long after recovery. Detection is far too slow. |
| One burn-rate threshold over one window | Either fast and noisy (short window) or quiet and slow (long window), and slow to reset. |

Chapter 5 of the Google *SRE Workbook*, "Alerting on SLOs", compares these and recommends
**multiple burn rates, each checked over a long and a short window**. That approach scores
well on all four properties the chapter uses: precision, recall, detection time and reset time.

## Decision

1. **Measure burn rate, not raw error ratio.** Burn rate = observed error ratio / error budget.
   At 1x the budget lasts exactly the SLO period. Thresholds are written as
   `error_ratio > burn_rate * (1 - objective)`, so they **derive from the objective**: the same
   policy works for a 99% and a 99.99% SLO.

2. **Default policy** (Workbook table 5-8, for a 30 day period):

   | Severity | Long window | Short window | Burn rate | Budget spent when it fires |
   | --- | --- | --- | --- | --- |
   | page | 1h | 5m | 14.4x | 2% |
   | page | 6h | 30m | 6x | 5% |
   | ticket | 1d | 2h | 3x | 10% |
   | ticket | 3d | 6h | 1x | 10% |

   Each row fires only when **both** windows exceed the threshold (`and`); rows of the same
   severity are combined with `or` into a single alerting rule.

3. **The long window gives significance; the short window gives fast reset.** The long window
   makes sure enough budget is really at stake. The short window (1/12 of the long window, as
   the Workbook suggests) makes the alert stop within minutes once the problem is fixed,
   instead of firing for the rest of the long window.

4. **Precompute every window as a recording rule**: `slo_kit:sli_error:ratio_rate<window>` for
   5m, 30m, 1h, 2h, 6h, 1d, 3d, plus the SLO period and any window a custom policy uses.
   Alerts and dashboards then share one definition of the SLI, and alert evaluation stays cheap.

5. **Allow overriding the policy per severity**, either as `burn_rate` or as
   `budget_consumed` (percent of the period's budget spent within the long window). The second
   form derives the burn rate from the period: `burn_rate = consumed * period / long_window`,
   so "2% in 1h" is 14.4x at 30 days and 13.44x at 28 days.

6. **Reject policies that cannot fire.** If `burn_rate * error_budget >= 1` the error ratio
   can never cross the threshold (for example 14.4x on a 93% objective). `validate` reports it
   rather than generating a silent alert.

## Consequences

- Teams get a policy that is good by default without having to understand the maths first,
  and the maths is documented and tested when they do.
- Each SLO costs 7+ recording rules. That is cheap next to the raw queries they replace, but the
  period-long ratio (a `rate()` over 30 days) is expensive, so it lives in its own rule group
  evaluated every 5 minutes. Only the budget figures use it; no alert depends on it.
- Alerts carry no `for:` clause. The short window already filters blips, and `for:` would only
  delay detection. Alertmanager grouping and inhibition (for example, a page inhibiting the
  matching ticket) are left to the user's routing tree.
- Low-traffic services remain hard: a handful of failures can be a large error ratio. The
  Workbook's remedies (synthetic traffic, combining services, longer windows) are out of scope
  for 0.1.0; see the roadmap.

## References

- Betsy Beyer et al., *The Site Reliability Workbook*, O'Reilly, 2018. Chapter 5, "Alerting on
  SLOs". https://sre.google/workbook/alerting-on-slos/
- Prometheus documentation, "Recording rules" and "Alerting rules".
