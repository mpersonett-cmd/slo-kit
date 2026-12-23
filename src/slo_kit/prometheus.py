"""Minimal Prometheus HTTP API client built on urllib."""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

from . import __version__


class PrometheusError(RuntimeError):
    pass


class PrometheusClient:
    def __init__(
        self, url: str, *, timeout: float = 30.0, headers: Mapping[str, str] | None = None
    ) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.headers = {"User-Agent": f"slo-kit/{__version__}", **(headers or {})}

    def _post(self, path: str, params: Mapping[str, str]) -> Any:
        body = urllib.parse.urlencode(params).encode()
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=body,
            method="POST",
            headers={**self.headers, "Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            # The API returns a JSON error body for bad queries (400/422).
            try:
                payload = json.load(exc)
            except (ValueError, OSError):
                raise PrometheusError(f"{self.url}{path}: HTTP {exc.code} {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise PrometheusError(f"cannot reach {self.url}: {exc.reason}") from exc
        except ValueError as exc:
            raise PrometheusError(f"{self.url}{path}: response is not JSON") from exc
        if payload.get("status") != "success":
            raise PrometheusError(
                f"query failed: {payload.get('errorType', 'error')}: {payload.get('error', '?')}"
            )
        return payload["data"]

    def query(self, expr: str) -> float | None:
        """Evaluate an instant query that should return at most one sample.

        Returns ``None`` when there is no data or the value is NaN (for example no traffic).
        """
        data = self._post("/api/v1/query", {"query": expr})
        result_type, result = data.get("resultType"), data.get("result")
        if result_type == "scalar":
            raw = result[1]
        elif result_type == "vector":
            if not result:
                return None
            if len(result) > 1:
                raise PrometheusError(
                    f"query returned {len(result)} series; SLI queries must aggregate to one "
                    f"series (wrap them in sum(...)): {expr}"
                )
            raw = result[0]["value"][1]
        else:
            raise PrometheusError(f"unexpected result type {result_type!r} for: {expr}")
        value = float(raw)
        return None if math.isnan(value) or math.isinf(value) else value
