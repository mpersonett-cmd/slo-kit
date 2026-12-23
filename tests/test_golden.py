"""Golden-file tests: generated output must match the files in tests/golden/.

After an intended change, regenerate with:  UPDATE_GOLDEN=1 pytest tests/test_golden.py
"""

import os

import pytest

from conftest import EXAMPLE_SPECS, EXAMPLES, FIXTURES, GOLDEN
from slo_kit import generate
from slo_kit.validate import load

UPDATE = os.environ.get("UPDATE_GOLDEN") == "1"


def rendered(paths):
    result = load(paths)
    assert result.errors == []
    return generate.render(result.specs)


GOLDEN_FILES = rendered([FIXTURES / "valid" / "kitchen-sink.yaml"])


@pytest.mark.parametrize("relative", sorted(GOLDEN_FILES))
def test_matches_golden(relative):
    path = GOLDEN / relative
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(GOLDEN_FILES[relative])
    assert path.read_text() == GOLDEN_FILES[relative]


def test_committed_examples_are_up_to_date():
    files = rendered(EXAMPLE_SPECS)
    stale = generate.stale(files, EXAMPLES / "generated")
    assert stale == [], "run: slo-kit generate examples/*.yaml --out examples/generated"


def test_generation_is_deterministic():
    assert rendered(EXAMPLE_SPECS) == rendered(list(reversed(EXAMPLE_SPECS)))
