import json

import pytest

from conftest import FIXTURES
from slo_kit.dashboard import dashboard
from slo_kit.validate import load


@pytest.fixture
def board():
    result = load([FIXTURES / "valid" / "kitchen-sink.yaml"])
    return dashboard("kitchen-sink", result.slos)


def _cells(panel):
    g = panel["gridPos"]
    return {(x, y) for x in range(g["x"], g["x"] + g["w"]) for y in range(g["y"], g["y"] + g["h"])}


def test_one_row_per_slo(board):
    rows = [p["title"] for p in board["panels"] if p["type"] == "row"]
    assert rows == [
        "availability-good: 99.95% over 30d",
        "availability-bad: 99% over 7d",
        "latency: 99% over 30d",
    ]


def test_panels_have_unique_ids_and_do_not_overlap(board):
    ids = [p["id"] for p in board["panels"]]
    assert len(ids) == len(set(ids))
    seen: set = set()
    for panel in board["panels"]:
        cells = _cells(panel)
        assert not cells & seen, panel["title"]
        assert all(0 <= x < 24 for x, _ in cells)
        seen |= cells


def test_every_query_targets_the_datasource_variable(board):
    names = [v["name"] for v in board["templating"]["list"]]
    assert names == ["datasource"]
    for panel in board["panels"]:
        for target in panel.get("targets", []):
            assert target["datasource"]["uid"] == "${datasource}"
            assert 'slo_service="kitchen-sink"' in target["expr"] or "vector(" in target["expr"]


def test_burn_rate_thresholds_follow_policy(board):
    burn = [p for p in board["panels"] if p["title"] == "Burn rate by window"]
    steps = burn[1]["fieldConfig"]["defaults"]["thresholds"]["steps"]
    # availability-bad: page 10x, ticket 20% of a 7d budget in 1d = 1.4x.
    assert steps == [
        {"color": "green", "value": None},
        {"color": "orange", "value": 1.4},
        {"color": "red", "value": 10.0},
    ]
    # Alerting disabled: no threshold lines beyond the base colour.
    assert burn[2]["fieldConfig"]["defaults"]["thresholds"]["steps"] == [
        {"color": "green", "value": None}
    ]


def test_dashboard_metadata(board):
    assert board["uid"] == "slo-kit-kitchen-sink"
    assert len(board["uid"]) <= 40
    assert board["title"] == "SLOs / kitchen-sink"
    json.dumps(board)  # serialisable


def test_uid_is_truncated_for_long_service_names():
    assert len(dashboard("a" * 60, [])["uid"]) == 40
