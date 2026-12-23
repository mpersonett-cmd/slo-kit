import pytest

from conftest import make_slo
from slo_kit import promql
from slo_kit.model import threshold_text


def test_render_replaces_all_variables(slo):
    query = 'sum(rate(x{job="{{service}}",slo="{{ slo }}"}[{{window}}]))'
    assert (
        promql.render(query, window="5m", slo=slo)
        == 'sum(rate(x{job="svc",slo="availability"}[5m]))'
    )


def test_render_unknown_variable(slo):
    with pytest.raises(KeyError, match="unknown template variable"):
        promql.render("x[{{nope}}]", window="5m", slo=slo)


def test_template_variables():
    assert promql.template_variables("a[{{window}}] {{ service }} {{window}}") == {
        "window",
        "service",
    }


def test_bad_total_ratio(slo):
    assert promql.error_ratio(slo, "1h") == (
        '(sum(rate(req_total{code=~"5.."}[1h])))\n/\n(sum(rate(req_total[1h])))'
    )


def test_good_total_ratio():
    slo = make_slo(
        sli={"ratio": {"good": "sum(rate(ok[{{window}}]))", "total": "sum(rate(all[{{window}}]))"}}
    )
    assert promql.error_ratio(slo, "30m") == (
        "1 - (\n  (sum(rate(ok[30m])))\n  /\n  (sum(rate(all[30m])))\n)"
    )


def test_latency_ratio():
    slo = make_slo(
        sli={"latency": {"metric": "rpc_seconds", "threshold": "0.25", "selector": 'job="api"'}}
    )
    assert promql.error_ratio(slo, "5m") == (
        "1 - (\n"
        '  sum(rate(rpc_seconds_bucket{job="api",le="0.25"}[5m]))\n'
        "  /\n"
        '  sum(rate(rpc_seconds_count{job="api"}[5m]))\n'
        ")"
    )


def test_latency_without_selector_has_no_empty_braces():
    slo = make_slo(sli={"latency": {"metric": "rpc_seconds", "threshold": 1}})
    expr = promql.error_ratio(slo, "5m")
    assert 'rpc_seconds_bucket{le="1"}[5m]' in expr
    assert "rpc_seconds_count[5m]" in expr


@pytest.mark.parametrize(
    ("value", "text"), [("0.3", "0.3"), (0.3, "0.3"), (1, "1"), (1.0, "1.0"), ("+Inf", "+Inf")]
)
def test_threshold_text(value, text):
    assert threshold_text(value) == text


def test_names_and_selector(slo):
    assert promql.sli_error_record("6h") == "slo_kit:sli_error:ratio_rate6h"
    assert promql.slo_selector(slo) == '{slo_service="svc",slo_name="availability"}'
