import json
import shutil

import pytest

from conftest import EXAMPLE_SPECS, EXAMPLES, FIXTURES, vector
from slo_kit import __version__
from slo_kit.cli import main

SNAPSHOT = str(EXAMPLES / "snapshot.json")
INVALID = str(FIXTURES / "invalid" / "semantic-errors.yaml")


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"slo-kit {__version__}"


def test_no_command_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


class TestValidate:
    def test_ok(self, capsys):
        assert main(["validate", *EXAMPLE_SPECS]) == 0
        out = capsys.readouterr().out
        assert out.strip() == "OK: 3 file(s), 4 valid SLO(s), 0 error(s), 0 warning(s)"

    def test_errors(self, capsys):
        assert main(["validate", INVALID]) == 1
        captured = capsys.readouterr()
        assert captured.out.startswith("FAIL:")
        assert f"{INVALID}:slos[0].alerting.runbook_url: runbook_url must be" in captured.err

    def test_strict_fails_on_warnings(self, tmp_path, capsys):
        spec = tmp_path / "s.yaml"
        spec.write_text(
            "version: 1\nservice: s\nslos:\n- name: a\n  objective: 99\n  sli:\n    ratio:\n"
            "      bad: x[{{window}}]\n      total: y[{{window}}]\n"
        )
        assert main(["validate", str(spec)]) == 0
        assert main(["validate", "--strict", "-q", str(spec)]) == 1
        captured = capsys.readouterr()
        assert "warning: no runbook_url" in captured.err
        assert captured.out.count("OK:") == 1  # -q printed nothing


class TestGenerate:
    def test_writes_files(self, tmp_path, capsys):
        assert main(["generate", *EXAMPLE_SPECS, "--out", str(tmp_path)]) == 0
        written = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.*"))
        assert written == [
            "dashboards/checkout-api.json",
            "dashboards/order-events-consumer.json",
            "dashboards/search.json",
            "rules/checkout-api.rules.yaml",
            "rules/order-events-consumer.rules.yaml",
            "rules/search.rules.yaml",
        ]
        assert capsys.readouterr().out.count("wrote ") == 6

    def test_check(self, tmp_path, capsys):
        assert main(["generate", *EXAMPLE_SPECS, "-o", str(EXAMPLES / "generated"), "--check"]) == 0
        shutil.copytree(EXAMPLES / "generated", tmp_path / "out")
        (tmp_path / "out" / "rules" / "search.rules.yaml").write_text("groups: []\n")
        assert main(["generate", *EXAMPLE_SPECS, "-o", str(tmp_path / "out"), "--check"]) == 1
        assert "search.rules.yaml: out of date" in capsys.readouterr().err

    def test_refuses_invalid_specs(self, tmp_path, capsys):
        assert main(["generate", INVALID, "--out", str(tmp_path)]) == 1
        assert "nothing was done" in capsys.readouterr().err
        assert list(tmp_path.iterdir()) == []


class TestReport:
    def test_table_from_file(self, capsys):
        assert main(["report", "--from-file", SNAPSHOT, *EXAMPLE_SPECS]) == 0
        out = capsys.readouterr().out
        assert out.startswith("SERVICE")
        assert "PAGE" in out

    @pytest.mark.parametrize(("fmt", "start"), [("json", "{"), ("markdown", "| SERVICE")])
    def test_formats(self, capsys, fmt, start):
        assert main(["report", "--from-file", SNAPSHOT, "--format", fmt, *EXAMPLE_SPECS]) == 0
        assert capsys.readouterr().out.startswith(start)

    @pytest.mark.parametrize(("level", "code"), [("page", 1), ("exhausted", 1), ("low", 1)])
    def test_fail_on(self, capsys, level, code):
        args = ["report", "--from-file", SNAPSHOT, "--fail-on", level, *EXAMPLE_SPECS]
        assert main(args) == code
        assert "search/latency (page)" in capsys.readouterr().err

    def test_fail_on_passes_when_healthy(self, capsys):
        spec = str(EXAMPLES / "checkout-api.yaml")
        assert main(["report", "--from-file", SNAPSHOT, "--fail-on", "exhausted", spec]) == 0

    def test_needs_a_source(self, monkeypatch, capsys):
        monkeypatch.delenv("PROMETHEUS_URL", raising=False)
        with pytest.raises(SystemExit) as exc:
            main(["report", *EXAMPLE_SPECS])
        assert exc.value.code == 2
        assert "--prometheus-url" in capsys.readouterr().err

    def test_bad_snapshot(self, tmp_path, capsys):
        bad = tmp_path / "bad.json"
        bad.write_text("{}")
        assert main(["report", "--from-file", str(bad), *EXAMPLE_SPECS]) == 1
        assert "not a slo-kit snapshot" in capsys.readouterr().err

    def test_warns_about_slos_missing_from_snapshot(self, tmp_path, capsys):
        snap = tmp_path / "s.json"
        snap.write_text(json.dumps({"version": 1, "slos": {}}))
        assert main(["report", "--from-file", str(snap), *EXAMPLE_SPECS]) == 0
        assert "no data for search/latency" in capsys.readouterr().err

    def test_live_prometheus_and_save_snapshot(self, fake_prometheus, tmp_path, capsys):
        fake_prometheus.answer = lambda q: vector("0.02" if "[1h]" in q or "[5m]" in q else "0")
        saved = tmp_path / "snap.json"
        spec = str(EXAMPLES / "checkout-api.yaml")
        args = [
            "report",
            "--prometheus-url",
            fake_prometheus.url,
            "--save-snapshot",
            str(saved),
            "--header",
            "X-Scope-OrgID: tenant-a",
            "--format",
            "json",
            spec,
        ]
        assert main(args) == 0
        document = json.loads(capsys.readouterr().out)
        assert [s["status"] for s in document["slos"]] == ["page", "ok"]
        assert len(fake_prometheus.queries) == 16
        assert fake_prometheus.headers[0]["x-scope-orgid"] == "tenant-a"
        # The saved snapshot reproduces the same report offline.
        assert main(["report", "--from-file", str(saved), "--format", "json", spec]) == 0
        offline = json.loads(capsys.readouterr().out)
        assert offline["slos"] == document["slos"]

    def test_prometheus_url_from_environment(self, fake_prometheus, monkeypatch, capsys):
        monkeypatch.setenv("PROMETHEUS_URL", fake_prometheus.url)
        from slo_kit.cli import build_parser

        args = build_parser().parse_args(["report", str(EXAMPLES / "search.yaml")])
        assert args.prometheus_url == fake_prometheus.url

    def test_prometheus_errors_are_reported(self, fake_prometheus, capsys):
        fake_prometheus.answer = lambda q: (
            400,
            {"status": "error", "errorType": "bad_data", "error": "boom"},
        )
        args = ["report", "--prometheus-url", fake_prometheus.url, str(EXAMPLES / "search.yaml")]
        assert main(args) == 1
        assert "bad_data: boom" in capsys.readouterr().err

    def test_bad_header(self, capsys):
        args = [
            "report",
            "--prometheus-url",
            "http://127.0.0.1:1",
            "--header",
            "nocolon",
            str(EXAMPLES / "search.yaml"),
        ]
        assert main(args) == 1
        assert "--header must look like" in capsys.readouterr().err
