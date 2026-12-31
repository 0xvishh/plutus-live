"""Tests for the Agent-facing make_chart spec validator."""

from __future__ import annotations

import json

import pytest

from src.tools.chart_tool import MakeChartTool


def _ok(**overrides: object) -> dict:
    """Run the tool over a valid two-point spec plus overrides."""
    kwargs: dict[str, object] = {
        "type": "line",
        "title": "AAPL close, 2d to 2026-08-20",
        "x": ["2026-08-19", "2026-08-20"],
        "series": [{"name": "close", "data": [1.5, 2.5]}],
    }
    kwargs.update(overrides)
    return json.loads(MakeChartTool().execute(**kwargs))


def test_valid_spec_round_trips_as_json() -> None:
    """The envelope carries a canonical spec the renderer can parse."""
    payload = _ok(y_label="USD")
    assert payload["status"] == "ok"
    assert payload["spec"] == {
        "type": "line",
        "title": "AAPL close, 2d to 2026-08-20",
        "x": ["2026-08-19", "2026-08-20"],
        "series": [{"name": "close", "data": [1.5, 2.5]}],
        "y_label": "USD",
    }
    # The model pastes this into a ```chart fence, so it must be re-parseable.
    assert json.loads(json.dumps(payload["spec"])) == payload["spec"]
    assert "```chart" in payload["render"]


@pytest.mark.parametrize("chart_type", ["line", "bar", "area"])
def test_supported_types(chart_type: str) -> None:
    """line, bar, and area are the shipped forms."""
    assert _ok(type=chart_type)["status"] == "ok"


def test_length_mismatch_is_an_error_not_a_truncation() -> None:
    """A short series is rejected, naming both lengths — never silently cut."""
    payload = _ok(series=[{"name": "close", "data": [1.0]}])
    assert payload["status"] == "error"
    assert "1 points but x has 2" in payload["error"]


def test_second_series_mismatch_is_caught() -> None:
    """Validation covers every series, not just the first."""
    payload = _ok(
        series=[
            {"name": "close", "data": [1.0, 2.0]},
            {"name": "vwap", "data": [1.0, 2.0, 3.0]},
        ]
    )
    assert payload["status"] == "error"
    assert "'vwap'" in payload["error"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"type": "pie"},
        {"title": "   "},
        {"x": []},
        {"series": []},
        {"series": [{"name": "close"}]},
        {"series": [{"name": "close", "data": ["a", "b"]}]},
        {"series": [{"name": "close", "data": [float("nan"), 1.0]}]},
        {"x": [None, "b"]},
    ],
)
def test_invalid_input_returns_an_error_envelope(overrides: dict) -> None:
    """Bad input never yields a spec — the renderer must not receive junk."""
    payload = _ok(**overrides)
    assert payload["status"] == "error"
    assert payload["error"]
    assert "spec" not in payload


def test_null_gaps_survive() -> None:
    """A null is a legitimate gap, distinct from a missing point."""
    payload = _ok(series=[{"name": "close", "data": [None, 2.5]}])
    assert payload["spec"]["series"][0]["data"] == [None, 2.5]
