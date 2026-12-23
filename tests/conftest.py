from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from slo_kit.model import SLO, build_spec

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = Path(__file__).resolve().parent / "golden"
EXAMPLE_SPECS = sorted(str(p) for p in EXAMPLES.glob("*.yaml"))


def make_doc(**slo: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "availability",
        "objective": 99.9,
        "sli": {
            "ratio": {
                "bad": 'sum(rate(req_total{code=~"5.."}[{{window}}]))',
                "total": "sum(rate(req_total[{{window}}]))",
            }
        },
    }
    base.update(slo)
    return {"version": 1, "service": "svc", "slos": [base]}


def make_slo(**slo: Any) -> SLO:
    return build_spec(make_doc(**slo)).slos[0]


@pytest.fixture
def slo() -> SLO:
    return make_slo()


class FakePrometheus:
    """A local HTTP server speaking enough of the Prometheus query API for tests."""

    def __init__(self) -> None:
        import json
        import threading
        import urllib.parse
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.queries: list[str] = []
        self.headers: list[dict[str, str]] = []
        self.answer: Any = lambda query: {"resultType": "vector", "result": []}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                form = urllib.parse.parse_qs(self.rfile.read(length).decode())
                query = form["query"][0]
                fake.queries.append(query)
                fake.headers.append({k.lower(): v for k, v in self.headers.items()})
                status, payload = 200, fake.answer(query)
                if isinstance(payload, tuple):
                    status, payload = payload
                elif "status" not in payload:
                    payload = {"status": "success", "data": payload}
                body = json.dumps(payload).encode() if payload is not None else b"oops"
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def vector(value: str | float) -> dict[str, Any]:
    return {"resultType": "vector", "result": [{"metric": {}, "value": [1700000000, str(value)]}]}


@pytest.fixture
def fake_prometheus():
    server = FakePrometheus()
    yield server
    server.close()
