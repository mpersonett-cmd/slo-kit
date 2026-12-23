"""Loads the JSON Schema that defines an SLO spec."""

from __future__ import annotations

import json
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

_FILENAME = "slo.schema.json"


@cache
def load_schema() -> dict[str, Any]:
    """Return the spec schema.

    Installed wheels carry the schema inside the package. In a source checkout or an
    editable install it is read from ``schema/`` at the repository root.
    """
    packaged = resources.files("slo_kit").joinpath(_FILENAME)
    if packaged.is_file():
        return json.loads(packaged.read_text(encoding="utf-8"))
    repo_copy = Path(__file__).resolve().parents[2] / "schema" / _FILENAME
    return json.loads(repo_copy.read_text(encoding="utf-8"))
