"""Parsing helpers for user-facing AgentInput values."""

from __future__ import annotations

from typing import Any, Optional


class InputParseError(ValueError):
    pass


def parse_optional_int(value: Any, field: str) -> Optional[int]:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise InputParseError(f"{field} must be an integer") from exc


def parse_optional_float(value: Any, field: str) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise InputParseError(f"{field} must be a number") from exc


def parse_optional_bool(value: Any, field: str, *, default: bool = False) -> bool:
    """A JSON boolean; missing/null is ``default``. Strings and numbers are
    rejected, never coerced ("false" would read as true)."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise InputParseError(f"{field} must be a boolean, true or false")


def parse_canvas_size(raw: str) -> tuple[int, int]:
    normalized = (raw or "").lower().replace("*", "x").replace(",", "x")
    parts = [item.strip() for item in normalized.split("x") if item.strip()]
    if len(parts) != 2:
        raise InputParseError("the canvas size must be WIDTHxHEIGHT, for example 400x400")
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise InputParseError("the canvas width and height must be integers") from exc
    if width <= 0 or height <= 0:
        raise InputParseError("the canvas width and height must be above 0")
    return width, height


def parse_canvas_dimensions(
    width_value: Any,
    height_value: Any,
    *,
    default: tuple[int, int],
) -> tuple[int, int]:
    width = parse_optional_int(width_value, "canvas_width")
    height = parse_optional_int(height_value, "canvas_height")
    if width is None and height is None:
        return default
    if not width or not height:
        raise InputParseError("canvas_width and canvas_height must be given together")
    if width <= 0 or height <= 0:
        raise InputParseError("canvas_width and canvas_height must be above 0")
    return width, height


def parse_layer_position(raw: str) -> tuple[float, float, float, float]:
    parts = [item.strip() for item in (raw or "").split(",")]
    if len(parts) != 4:
        raise InputParseError("a layer position must be x,y,w,h, for example 20,30,160,120")
    try:
        x, y, width, height = (float(item) for item in parts)
    except ValueError as exc:
        raise InputParseError("layer position values must be numbers") from exc
    if width <= 0 or height <= 0:
        raise InputParseError("layer w/h must be above 0")
    return x, y, width, height


def parse_layer_position_values(
    x_value: Any,
    y_value: Any,
    width_value: Any,
    height_value: Any,
) -> Optional[tuple[float, float, float, float]]:
    values = (x_value, y_value, width_value, height_value)
    if all(value in (None, "") for value in values):
        return None
    if any(value in (None, "") for value in values):
        raise InputParseError("layer position x/y/w/h must be given together")
    x = parse_optional_float(x_value, "x")
    y = parse_optional_float(y_value, "y")
    width = parse_optional_float(width_value, "w")
    height = parse_optional_float(height_value, "h")
    assert x is not None and y is not None and width is not None and height is not None
    if width <= 0 or height <= 0:
        raise InputParseError("layer w/h must be above 0")
    return x, y, width, height
