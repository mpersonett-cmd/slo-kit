import pytest

from conftest import EXAMPLE_SPECS, FIXTURES, make_doc
from slo_kit.schema import load_schema
from slo_kit.validate import Diagnostic, format_path, load, schema_errors

INVALID = FIXTURES / "invalid"


def messages(path):
    result = load([str(path)])
    return [f"{d.path}: {d.message}" for d in result.diagnostics]


def test_schema_is_a_valid_draft_2020_12_schema():
    from jsonschema import Draft202012Validator

    Draft202012Validator.check_schema(load_schema())


def test_examples_are_valid():
    result = load(EXAMPLE_SPECS)
    assert result.diagnostics == []
    assert len(result.slos) == 4


def test_kitchen_sink_is_valid():
    result = load([FIXTURES / "valid" / "kitchen-sink.yaml"])
    assert result.errors == []
    assert [s.name for s in result.slos] == ["availability-good", "availability-bad", "latency"]


def test_schema_errors_are_specific():
    assert messages(INVALID / "schema-errors.yaml") == [
        "service: 'Bad_Service' does not match '^[a-z0-9]([a-z0-9_-]{0,61}[a-z0-9])?$'",
        "slos[0].objective: 100.5 is greater than or equal to the maximum of 100",
        "slos[0].period: '30days' does not match '^[1-9][0-9]*(s|m|h|d|w)$'",
        "slos[0].sli.ratio: give 'total' and exactly one of 'good' or 'bad'",
        "slos[1].alerting.page.windows[0]: give exactly one of 'burn_rate' or 'budget_consumed'",
        "slos[1].sli.latency: 'threshold' is a required property",
        "slos[2].sli: sli needs exactly one of 'ratio' or 'latency'",
        "slos[3]: Additional properties are not allowed ('alertng' was unexpected)",
    ]


def test_semantic_errors():
    found = messages(INVALID / "semantic-errors.yaml")
    assert found == [
        "labels: reserved label(s): slo_service",
        "slos[0].sli.ratio.bad: query must use {{window}} as its range, e.g. rate(x[{{window}}])",
        "slos[0].sli.ratio.total: unknown template variable(s) {{windw}}; "
        "known: {{service}}, {{slo}}, {{window}}",
        "slos[0].sli.ratio.total: query must use {{window}} as its range, e.g. rate(x[{{window}}])",
        "slos[0].alerting.runbook_url: runbook_url must be an http(s) URL",
        "slos[0].alerting.ticket.windows[0]: short window 6h must be shorter than long window 6h",
        "slos[0].alerting.ticket.windows[1]: long window 14d is longer than the period 7d",
        "slos[1].name: duplicate SLO name 'availability' in service 'payments'",
        "slos[1].sli.latency.selector: do not match on 'le'; set 'threshold' instead",
        "slos[1].alerting.runbook_url: no runbook_url: responders will not know what to do",
        "slos[1].alerting.page.windows[0]: burn rate 14.4 x error budget 0.1 = 1.44: the error "
        "ratio can never exceed 1, so this alert can never fire; lower the burn rate or "
        "override the windows",
    ]


def test_files_with_errors_are_excluded_but_others_load():
    result = load([INVALID / "semantic-errors.yaml", *EXAMPLE_SPECS])
    assert {spec.service for spec in result.specs} == {
        "checkout-api",
        "search",
        "order-events-consumer",
    }


def test_diagnostic_format():
    assert str(Diagnostic("a.yaml", "slos[0].name", "bad")) == "a.yaml:slos[0].name: bad"
    assert str(Diagnostic("a.yaml", "", "bad")) == "a.yaml: bad"
    assert str(Diagnostic("a.yaml", "x", "hmm", "warning")) == "a.yaml:x: warning: hmm"


def test_format_path():
    assert format_path(["slos", 0, "sli", "ratio"]) == "slos[0].sli.ratio"
    assert format_path([]) == ""


def test_invalid_yaml_reports_line(tmp_path):
    path = tmp_path / "broken.yaml"
    path.write_text("version: 1\nservice: [unclosed\n")
    (diag,) = load([path]).diagnostics
    assert diag.message.startswith("invalid YAML")
    assert diag.path.startswith("3:")


def test_empty_and_missing_files(tmp_path):
    empty = tmp_path / "empty.yaml"
    empty.write_text("")
    result = load([empty, tmp_path / "missing.yaml"])
    assert result.errors[0].message == "file is empty"
    assert result.errors[1].message.startswith("cannot read file")


def test_duplicate_slo_across_files(tmp_path):
    text = (FIXTURES / "valid" / "kitchen-sink.yaml").read_text()
    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    first.write_text(text)
    second.write_text(text)
    result = load([first, second])
    assert len(result.specs) == 1
    assert any("already defined in" in d.message for d in result.errors)


def test_missing_runbook_is_a_warning_not_an_error(tmp_path):
    result = schema_errors(make_doc(), "x.yaml")
    assert result == []
    path = tmp_path / "x.yaml"
    import yaml

    path.write_text(yaml.safe_dump(make_doc()))
    loaded = load([path])
    assert loaded.errors == []
    assert [d.path for d in loaded.warnings] == ["slos[0].alerting.runbook_url"]


@pytest.mark.parametrize(
    ("slo", "expected"),
    [
        (
            {"objective": 99.9, "sli": {"ratio": {"total": "x[{{window}}]"}}},
            "give 'total' and exactly one of 'good' or 'bad'",
        ),
        ({"objective": "99.9"}, "'99.9' is not of type 'number'"),
        (
            {"alerting": {"page": {"windows": [{"long": "1h", "short": "5m"}]}}},
            "give exactly one of 'burn_rate' or 'budget_consumed'",
        ),
        ({"alerting": {"runbook_url": 5}}, "5 is not of type 'string'"),
    ],
)
def test_schema_error_messages(slo, expected):
    assert expected in [d.message for d in schema_errors(make_doc(**slo), "x.yaml")]
