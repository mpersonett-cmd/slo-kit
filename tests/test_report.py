import json

import pytest

from conftest import EXAMPLE_SPECS, EXAMPLES, make_slo
from slo_kit import report
from slo_kit.validate import load

HEALTHY = {
    "30d": 0.0004,
    "5m": 0.0,
    "30m": 0.0,
    "1h": 0.0001,
    "2h": 0.0,
    "6h": 0.0002,
    "1d": 0.0003,
    "3d": 0.0004,
}


def test_budget_math(slo):
    status = report.evaluate(slo, HEALTHY)
    assert status.sli == pytest.approx(0.9996)
    assert status.budget_consumed == pytest.approx(0.4)
    assert status.budget_remaining == pytest.approx(0.6)
    assert status.burn_rates["6h"] == pytest.approx(0.2)
    assert status.firing == []
    assert status.status == "ok"


@pytest.mark.parametrize(
    ("changes", "firing", "status"),
    [
        ({"1h": 0.015, "5m": 0.02}, ["page"], "page"),  # 15x and 20x > 14.4x
        ({"1h": 0.015, "5m": 0.001}, [], "ok"),  # short window recovered
        ({"6h": 0.007, "30m": 0.0065}, ["page"], "page"),  # > 6x
        ({"1d": 0.0035, "2h": 0.004}, ["ticket"], "ticket"),  # > 3x
        ({"3d": 0.0011, "6h": 0.0012}, ["ticket"], "ticket"),  # > 1x
        ({"3d": 0.001, "6h": 0.0012}, [], "ok"),  # exactly 1x does not fire
        ({"30d": 0.0008}, [], "low"),  # 20% left
        ({"30d": 0.0012}, [], "exhausted"),
        (
            {"30d": 0.0012, "1h": 0.02, "5m": 0.02, "1d": 0.02, "2h": 0.02},
            ["page", "ticket"],
            "page",
        ),
    ],
)
def test_status_follows_alert_policy(slo, changes, firing, status):
    result = report.evaluate(slo, {**HEALTHY, **changes})
    assert result.firing == firing
    assert result.status == status


def test_missing_windows_never_fire_and_report_no_data(slo):
    result = report.evaluate(slo, {"1h": 0.5})
    assert result.status == "no data"
    assert result.sli is None
    assert result.firing == []


def test_disabled_alerting_never_fires():
    slo = make_slo(alerting={"enabled": False})
    assert report.evaluate(slo, {**HEALTHY, "1h": 1, "5m": 1}).firing == []


class FakeQuerier:
    def __init__(self, value):
        self.value = value
        self.queries = []

    def query(self, expr):
        self.queries.append(expr)
        return self.value


def test_collect_queries_every_window(slo):
    querier = FakeQuerier(0.001)
    snapshot = report.collect([slo], querier, source="test")
    windows = snapshot["slos"]["svc/availability"]["error_ratio"]
    assert list(windows) == ["30d", "5m", "30m", "1h", "2h", "6h", "1d", "3d"]
    assert len(querier.queries) == 8
    assert "req_total[30d]" in querier.queries[0]
    assert snapshot["version"] == 1
    assert snapshot["source"] == "test"


def test_collect_with_recording_rules(slo):
    querier = FakeQuerier(None)
    report.collect([slo], querier, use_recording_rules=True)
    assert querier.queries[0] == (
        'slo_kit:sli_error:ratio_rate30d{slo_service="svc",slo_name="availability"}'
    )


def test_snapshot_round_trip(slo):
    snapshot = report.collect([slo], FakeQuerier(0.0005))
    loaded = report.load_snapshot(json.dumps(snapshot))
    (status,), missing = report.statuses([slo], loaded)
    assert missing == []
    assert status.budget_consumed == pytest.approx(0.5)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[]", "not a slo-kit snapshot"),
        ('{"version": 2}', "not a slo-kit snapshot"),
        ('{"version": 1}', "no 'slos'"),
    ],
)
def test_load_snapshot_rejects_bad_documents(text, error):
    with pytest.raises(ValueError, match=error):
        report.load_snapshot(text)


def test_statuses_lists_missing_slos(slo):
    items, missing = report.statuses([slo], {"slos": {}})
    assert missing == ["svc/availability"]
    assert items[0].status == "no data"


@pytest.fixture
def example_statuses():
    snapshot = report.load_snapshot((EXAMPLES / "snapshot.json").read_text())
    items, missing = report.statuses(load(EXAMPLE_SPECS).slos, snapshot)
    assert missing == []
    return items, snapshot


def test_example_snapshot_statuses(example_statuses):
    items, _ = example_statuses
    assert {f"{i.service}/{i.slo}": i.status for i in items} == {
        "checkout-api/availability": "ok",
        "checkout-api/latency": "ticket",
        "order-events-consumer/processing": "low",
        "search/latency": "page",
    }


def test_render_table(example_statuses):
    items, _ = example_statuses
    lines = report.render_table(items).splitlines()
    assert lines[0].split() == [
        "SERVICE",
        "SLO",
        "OBJECTIVE",
        "PERIOD",
        "SLI",
        "BUDGET",
        "USED",
        "REMAINING",
        "BURN",
        "1h",
        "BURN",
        "6h",
        "BURN",
        "1d",
        "BURN",
        "3d",
        "STATUS",
    ]
    assert lines[1].split() == [
        "checkout-api",
        "availability",
        "99.9%",
        "30d",
        "99.958%",
        "42.0%",
        "58.0%",
        "0.35x",
        "0.45x",
        "0.50x",
        "0.48x",
        "OK",
    ]
    assert len({line.index("STATUS") for line in lines[:1]}) == 1


def test_render_markdown(example_statuses):
    items, _ = example_statuses
    lines = report.render_markdown(items).splitlines()
    assert lines[0].startswith("| SERVICE | SLO |")
    assert lines[1].startswith("|---|---|---:|")
    assert "| search | latency | 99.5% | 28d | 99.710% | 58.0% | 42.0% | 14.40x |" in lines[-1]


def test_render_json(example_statuses):
    items, snapshot = example_statuses
    document = json.loads(report.render_json(items, snapshot))
    assert document["taken_at"] == "2026-12-01T09:00:00+00:00"
    search = document["slos"][-1]
    assert search["status"] == "page"
    assert search["firing"] == ["page", "ticket"]
    assert search["burn_rates"]["1h"] == pytest.approx(14.4)


def test_no_data_renders_as_dash(slo):
    table = report.render_table([report.evaluate(slo, {})])
    assert table.splitlines()[1].split()[4:] == ["-"] * 7 + ["NO", "DATA"]
