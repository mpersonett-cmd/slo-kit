"""Sends a steady stream of requests to the demo app."""

from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request

TARGET = os.environ.get("TARGET", "http://demo-app:8080/")
RPS = float(os.environ.get("RPS", "20"))
WORKERS = int(os.environ.get("WORKERS", "8"))


def worker(interval: float) -> None:
    while True:
        started = time.monotonic()
        try:
            with urllib.request.urlopen(TARGET, timeout=10) as response:
                response.read()
        except urllib.error.HTTPError:
            pass  # 500s are part of the experiment
        except OSError as exc:
            print(f"loadgen: {exc}")
            time.sleep(1)
        time.sleep(max(0.0, interval - (time.monotonic() - started)))


def main() -> None:
    interval = WORKERS / RPS
    print(f"loadgen: {RPS} req/s to {TARGET} with {WORKERS} workers")
    threads = [
        threading.Thread(target=worker, args=(interval,), daemon=True) for _ in range(WORKERS)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
