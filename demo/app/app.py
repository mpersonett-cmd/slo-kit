"""A tiny HTTP service that exposes Prometheus metrics with a tunable error rate and latency.

Standard library only, so the demo needs no image build.

    GET /            a simulated request (fails with 500 at ERROR_RATE, sleeps ~LATENCY_MS)
    GET /metrics     Prometheus text exposition
    GET /admin       show settings; change them with ?error_rate=0.05&latency_ms=120
"""

from __future__ import annotations

import os
import random
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


class Settings:
    def __init__(self) -> None:
        self.error_rate = float(os.environ.get("ERROR_RATE", "0.0005"))
        self.latency_ms = float(os.environ.get("LATENCY_MS", "40"))


class Metrics:
    """Counters and one histogram, guarded by a lock."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: dict[tuple[str, str], int] = {}
        self.bucket_counts = [0] * len(BUCKETS)
        self.duration_sum = 0.0
        self.duration_count = 0

    def observe(self, route: str, code: int, seconds: float) -> None:
        with self.lock:
            key = (route, str(code))
            self.requests[key] = self.requests.get(key, 0) + 1
            for i, bound in enumerate(BUCKETS):
                if seconds <= bound:
                    self.bucket_counts[i] += 1
            self.duration_sum += seconds
            self.duration_count += 1

    def render(self) -> str:
        with self.lock:
            lines = [
                "# HELP http_requests_total Requests handled, by route and status code.",
                "# TYPE http_requests_total counter",
            ]
            for (route, code), value in sorted(self.requests.items()):
                lines.append(f'http_requests_total{{route="{route}",code="{code}"}} {value}')
            lines += [
                "# HELP http_request_duration_seconds Request latency.",
                "# TYPE http_request_duration_seconds histogram",
            ]
            for bound, count in zip(BUCKETS, self.bucket_counts, strict=True):
                lines.append(
                    f'http_request_duration_seconds_bucket{{route="/",le="{bound}"}} {count}'
                )
            lines.append(
                f'http_request_duration_seconds_bucket{{route="/",le="+Inf"}} {self.duration_count}'
            )
            lines.append(f'http_request_duration_seconds_sum{{route="/"}} {self.duration_sum}')
            lines.append(f'http_request_duration_seconds_count{{route="/"}} {self.duration_count}')
            return "\n".join(lines) + "\n"


SETTINGS = Settings()
METRICS = Metrics()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str, content_type: str = "text/plain") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        url = urllib.parse.urlparse(self.path)
        if url.path == "/metrics":
            self._send(200, METRICS.render(), "text/plain; version=0.0.4")
        elif url.path == "/admin":
            params = urllib.parse.parse_qs(url.query)
            if "error_rate" in params:
                SETTINGS.error_rate = min(max(float(params["error_rate"][0]), 0.0), 1.0)
            if "latency_ms" in params:
                SETTINGS.latency_ms = max(float(params["latency_ms"][0]), 0.0)
            self._send(200, f"error_rate={SETTINGS.error_rate} latency_ms={SETTINGS.latency_ms}\n")
        elif url.path == "/":
            start = time.monotonic()
            # Exponential latency: with a 40ms mean about 0.2% of requests exceed 250ms.
            if SETTINGS.latency_ms > 0:
                time.sleep(random.expovariate(1000.0 / SETTINGS.latency_ms))
            code = 500 if random.random() < SETTINGS.error_rate else 200
            METRICS.observe("/", code, time.monotonic() - start)
            self._send(code, "ok\n" if code == 200 else "simulated failure\n")
        else:
            self._send(404, "not found\n")

    def log_message(self, *args: object) -> None:
        pass


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    print(f"demo-app on :{port} error_rate={SETTINGS.error_rate} latency_ms={SETTINGS.latency_ms}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
