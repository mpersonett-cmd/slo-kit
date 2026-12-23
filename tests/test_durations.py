import pytest

from slo_kit import durations


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("30s", 30), ("5m", 300), ("1h", 3600), ("6h", 21600), ("3d", 259200), ("4w", 2419200)],
)
def test_parse(text, seconds):
    assert durations.parse(text) == seconds


@pytest.mark.parametrize("text", ["", "0m", "5", "1h30m", "5M", "-1h", "1y", "1.5h"])
def test_parse_rejects(text):
    assert not durations.is_valid(text)
    with pytest.raises(ValueError, match="invalid duration"):
        durations.parse(text)


def test_sort_key_orders_by_length():
    assert sorted(["1d", "5m", "6h", "30m"], key=durations.sort_key) == ["5m", "30m", "6h", "1d"]
