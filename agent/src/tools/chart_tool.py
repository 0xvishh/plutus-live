"""Agent tool that validates a chart spec for the chat renderer.

The renderer reads a ```chart fenced block in the answer, so the spec has to
travel through the model's own text. This tool does not draw anything: it
validates the shape and hands back a canonical single-line spec for the model
to paste. Validation is the point — a series whose length does not match ``x``
is silently mis-plotted by every charting library, so it is rejected here
rather than truncated.
"""

from __future__ import annotations

import json
import math
from typing import Any

from src.agent.tools import BaseTool

_TYPES = ("line", "bar", "area")
_MAX_POINTS = 1000
_MAX_SERIES = 8
_MAX_TITLE = 120
_MAX_NAME = 60

_RENDER_NOTE = (
    "Write the `spec` object verbatim, on one line, inside a ```chart fenced "
    "code block in your answer. Nothing else goes in that block. Do not "
    "describe a chart you did not emit this way."
)


class MakeChartTool(BaseTool):
    """Validate a line/bar/area chart spec for inline rendering in the answer."""

    name = "make_chart"
    description = (
        "Validate a chart spec and return it ready to paste into the answer. "
        "Use for time series, category comparisons, and distributions where a "
        "picture beats a table; skip it for two or three numbers. Supports "
        "line, bar, and area. Every series must have exactly as many data "
        "points as `x`. Returns the spec to emit inside a ```chart fenced "
        "code block; charting only, it does not fetch data or place orders."
    )
    repeatable = True
    is_readonly = True
    parameters = {
        "type": "object",
        "properties": {
            "type": {
                "type": "string",
                "enum": list(_TYPES),
                "description": "Chart form. 'area' is a filled line.",
            },
            "title": {
                "type": "string",
                "description": (
                    "Short caption naming what is plotted, with its as-of "
                    "window, e.g. 'AAPL close, 90d to 2026-08-20'."
                ),
            },
            "x": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_POINTS,
                "items": {"type": ["string", "number"]},
                "description": "Category axis values: dates, labels, or bucket edges.",
            },
            "series": {
                "type": "array",
                "minItems": 1,
                "maxItems": _MAX_SERIES,
                "description": "Named series. Each `data` array must be the same length as `x`.",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "data": {
                            "type": "array",
                            "items": {"type": ["number", "null"]},
                            "description": "Values aligned to `x`. Use null for a gap.",
                        },
                    },
                    "required": ["name", "data"],
                },
            },
            "y_label": {
                "type": "string",
                "description": "Optional unit for the value axis, e.g. 'USD' or '%'.",
            },
        },
        "required": ["type", "title", "x", "series"],
    }

    def execute(self, **kwargs: Any) -> str:
        """Validate the spec.

        Args:
            **kwargs: Inputs described by :attr:`parameters`.

        Returns:
            JSON envelope carrying the canonical ``spec``, or a JSON error
            envelope naming the first problem found.
        """
        try:
            spec = _build_spec(kwargs)
        except (TypeError, ValueError) as exc:
            return json.dumps(
                {"status": "error", "tool": self.name, "error": str(exc)},
                ensure_ascii=False,
            )
        return json.dumps(
            {"status": "ok", "tool": self.name, "spec": spec, "render": _RENDER_NOTE},
            ensure_ascii=False,
            allow_nan=False,
        )


def _build_spec(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Validate raw arguments into a canonical chart spec."""
    chart_type = str(kwargs.get("type") or "").strip().lower()
    if chart_type not in _TYPES:
        raise ValueError(f"type must be one of {', '.join(_TYPES)}")

    title = _text(kwargs.get("title"), "title", _MAX_TITLE)
    x = _axis(kwargs.get("x"))
    series = _series(kwargs.get("series"), len(x))

    spec: dict[str, Any] = {"type": chart_type, "title": title, "x": x, "series": series}
    raw_label = kwargs.get("y_label")
    if raw_label not in (None, ""):
        spec["y_label"] = _text(raw_label, "y_label", _MAX_NAME)
    return spec


def _text(raw: Any, field: str, limit: int) -> str:
    """Read a required non-empty, bounded string."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field} must be a non-empty string")
    value = raw.strip()
    if len(value) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    return value


def _axis(raw: Any) -> list[Any]:
    """Validate the category axis."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("x must be a non-empty array")
    if len(raw) > _MAX_POINTS:
        raise ValueError(f"x may contain at most {_MAX_POINTS} points")
    values: list[Any] = []
    for index, item in enumerate(raw):
        if isinstance(item, bool) or item is None:
            raise ValueError(f"x[{index}] must be a string or number")
        if isinstance(item, (int, float)):
            values.append(_finite(item, f"x[{index}]"))
        elif isinstance(item, str):
            values.append(item)
        else:
            raise ValueError(f"x[{index}] must be a string or number")
    return values


def _series(raw: Any, expected: int) -> list[dict[str, Any]]:
    """Validate every series against the axis length."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("series must be a non-empty array")
    if len(raw) > _MAX_SERIES:
        raise ValueError(f"series may contain at most {_MAX_SERIES} entries")

    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"series[{index}] must be an object")
        name = _text(item.get("name"), f"series[{index}].name", _MAX_NAME)
        data = item.get("data")
        if not isinstance(data, list):
            raise ValueError(f"series[{index}].data must be an array")
        if len(data) != expected:
            raise ValueError(
                f"series[{index}] ('{name}') has {len(data)} points but x has "
                f"{expected}; every series must align with x point-for-point"
            )
        values: list[float | None] = []
        for point, value in enumerate(data):
            if value is None:
                values.append(None)
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"series[{index}].data[{point}] must be a number or null")
            else:
                values.append(_finite(value, f"series[{index}].data[{point}]"))
        out.append({"name": name, "data": values})
    return out


def _finite(value: float, field: str) -> float:
    """Reject NaN/Infinity, which have no JSON form the renderer can read."""
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number")
    return number
