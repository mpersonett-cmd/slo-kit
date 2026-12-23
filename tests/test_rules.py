import yaml

from conftest import make_slo
from slo_kit import rules


def test_standard_windows_are_recorded(slo):
    assert rules.windows_for(slo) == ["5m", "30m", "1h", "2h", "6h", "1d", "3d"]


def test_policy_windows_are_added_and_period_is_separate():
    slo = make_slo(
        period="7d",
        alerting={
            "page": {"windows": [{"long": "2h", "short": "10m", "burn_rate": 10}]},
            "ticket": {"windows": [{"long": "4d", "short": "8h", "burn_rate": 1}]},
        },
    )
    assert rules.windows_for(slo) == ["5m", "10m", "30m", "1h", "2h", "6h", "8h", "1d", "3d", "4d"]
    groups = rules.recording_groups(slo)
    period_records = [r["record"] for r in groups[1]["rules"]]
    assert period_records[0] == "slo_kit:sli_error:ratio_rate7d"
    assert groups[1]["interval"] == "5m"


def test_period_equal_to_a_standard_window_is_recorded_once():
    slo = make_slo(period="3d", alerting={"ticket": {"enabled": False}})
    records = [r["record"] for g in rules.recording_groups(slo) for r in g["rules"]]
    assert records.count("slo_kit:sli_error:ratio_rate3d") == 1


def test_recording_rule_labels_merge_service_and_slo_labels():
    doc_slo = make_slo(labels={"tier": "1"})
    assert rules.rule_labels(doc_slo) == {
        "slo_service": "svc",
        "slo_name": "availability",
        "tier": "1",
    }


def test_budget_rules(slo):
    period = {r["record"]: r["expr"] for r in rules.recording_groups(slo)[1]["rules"]}
    assert period["slo_kit:objective:ratio"] == "vector(0.999)"
    assert period["slo_kit:error_budget:ratio"] == "vector(0.001)"
    assert period["slo_kit:error_budget_remaining:ratio"] == (
        '1 - (slo_kit:sli_error:ratio_rate30d{slo_service="svc",slo_name="availability"} / 0.001)'
    )


def test_default_page_alert_expression(slo):
    page = slo.alerting.severities[0]
    sel = '{slo_service="svc",slo_name="availability"}'
    assert rules.alert_expr(slo, page) == (
        "(\n"
        f"  slo_kit:sli_error:ratio_rate1h{sel} > (14.4 * 0.001)\n"
        "and\n"
        f"  slo_kit:sli_error:ratio_rate5m{sel} > (14.4 * 0.001)\n"
        ")\n"
        "or\n"
        "(\n"
        f"  slo_kit:sli_error:ratio_rate6h{sel} > (6 * 0.001)\n"
        "and\n"
        f"  slo_kit:sli_error:ratio_rate30m{sel} > (6 * 0.001)\n"
        ")"
    )


def test_alert_labels_and_annotations():
    slo = make_slo(
        alerting={
            "runbook_url": "https://r.example.com/x",
            "labels": {"team": "a"},
            "annotations": {"dashboard": "https://g.example.com"},
            "page": {"labels": {"severity": "critical"}},
        }
    )
    page, ticket = (rules.alert_rule(slo, s) for s in slo.alerting.severities)
    assert page["alert"] == "SvcAvailabilityErrorBudgetBurn"
    assert page["labels"] == {"team": "a", "severity": "critical"}
    assert ticket["labels"] == {"team": "a", "severity": "ticket"}
    assert page["annotations"]["runbook_url"] == "https://r.example.com/x"
    assert page["annotations"]["dashboard"] == "https://g.example.com"
    assert "14.4x over 1h and 5m" in page["annotations"]["description"]
    assert "for" not in page


def test_disabled_alerting_has_no_alert_group():
    assert rules.alert_group(make_slo(alerting={"enabled": False})) is None
    only_ticket = rules.alert_group(make_slo(alerting={"page": {"enabled": False}}))
    assert [r["labels"]["severity"] for r in only_ticket["rules"]] == ["ticket"]


def test_dump_yaml_round_trips_and_uses_block_style(slo):
    text = rules.dump_yaml(rules.rule_file([slo]))
    assert "expr: |-\n" in text
    assert yaml.safe_load(text) == rules.rule_file([slo])
