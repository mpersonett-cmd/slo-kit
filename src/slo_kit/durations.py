"""Prometheus duration strings with a single unit (``5m``, ``6h``, ``30d``)."""

from __future__ import annotations

import re

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_PATTERN = re.compile(r"^([1-9][0-9]*)([smhdw])$")


def parse(value: str) -> int:
    """Return the number of seconds in ``value``.

    >>> parse("6h")
    21600
    """
    match = _PATTERN.match(value)
    if not match:
        raise ValueError(f"invalid duration {value!r}: use a number and one of s, m, h, d, w")
    return int(match.group(1)) * _UNITS[match.group(2)]


def is_valid(value: str) -> bool:
    return bool(_PATTERN.match(value))


def sort_key(value: str) -> int:
    return parse(value)
