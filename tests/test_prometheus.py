import socket

import pytest

from conftest import vector
from slo_kit.prometheus import PrometheusClient, PrometheusError


def test_vector_result(fake_prometheus):
    fake_prometheus.answer = lambda q: vector("0.0042")
    client = PrometheusClient(fake_prometheus.url + "/", headers={"Authorization": "Bearer t"})
    assert client.query("up") == pytest.approx(0.0042)
    assert fake_prometheus.queries == ["up"]
    assert fake_prometheus.headers[0]["authorization"] == "Bearer t"
    assert fake_prometheus.headers[0]["user-agent"].startswith("slo-kit/")


def test_scalar_result(fake_prometheus):
    fake_prometheus.answer = lambda q: {"resultType": "scalar", "result": [1, "0.5"]}
    assert PrometheusClient(fake_prometheus.url).query("0.5") == 0.5


@pytest.mark.parametrize("raw", ["NaN", "+Inf"])
def test_nan_and_inf_mean_no_data(fake_prometheus, raw):
    fake_prometheus.answer = lambda q: vector(raw)
    assert PrometheusClient(fake_prometheus.url).query("x") is None


def test_empty_result_means_no_data(fake_prometheus):
    assert PrometheusClient(fake_prometheus.url).query("x") is None


def test_several_series_is_an_error(fake_prometheus):
    fake_prometheus.answer = lambda q: {
        "resultType": "vector",
        "result": [
            {"metric": {"a": "1"}, "value": [1, "1"]},
            {"metric": {"a": "2"}, "value": [1, "2"]},
        ],
    }
    with pytest.raises(PrometheusError, match="returned 2 series"):
        PrometheusClient(fake_prometheus.url).query("x")


def test_matrix_is_an_error(fake_prometheus):
    fake_prometheus.answer = lambda q: {"resultType": "matrix", "result": []}
    with pytest.raises(PrometheusError, match="unexpected result type"):
        PrometheusClient(fake_prometheus.url).query("x[5m]")


def test_api_error_body_is_reported(fake_prometheus):
    fake_prometheus.answer = lambda q: (
        400,
        {"status": "error", "errorType": "bad_data", "error": "parse error"},
    )
    with pytest.raises(PrometheusError, match="bad_data: parse error"):
        PrometheusClient(fake_prometheus.url).query("sum(")


def test_non_json_http_error(fake_prometheus):
    fake_prometheus.answer = lambda q: (502, None)
    with pytest.raises(PrometheusError, match="HTTP 502"):
        PrometheusClient(fake_prometheus.url).query("x")


def test_non_json_success(fake_prometheus):
    fake_prometheus.answer = lambda q: (200, None)
    with pytest.raises(PrometheusError, match="not JSON"):
        PrometheusClient(fake_prometheus.url).query("x")


def test_unreachable():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with pytest.raises(PrometheusError, match="cannot reach"):
        PrometheusClient(f"http://127.0.0.1:{port}", timeout=2).query("x")
