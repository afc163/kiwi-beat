"""Cubic-bezier easing evaluation for DSL ``easing`` values ``[x1, y1, x2, y2]``."""

from __future__ import annotations

from typing import List, Optional


def interpolate_value(
    v0: float,
    v1: float,
    t: float,
    easing: Optional[List[float]] = None,
) -> float:
    """Interpolate between v0 and v1 at normalized time t with optional bezier easing."""
    if easing is None:
        return v0 + (v1 - v0) * t
    eased_t = _eval_bezier_t(easing, t)
    return v0 + (v1 - v0) * eased_t


def _eval_bezier_t(easing: List[float], t: float, iterations: int = 10) -> float:
    """Evaluate bezier y-value at x=t using Newton's method."""
    if t <= 0.0:
        return 0.0
    if t >= 1.0:
        return 1.0

    x1, y1, x2, y2 = easing

    if abs(x1 - y1) < 1e-6 and abs(x2 - y2) < 1e-6 and abs(x1) < 1e-6 and abs(x2 - 1.0) < 1e-6:
        return t

    u = t
    for _ in range(iterations):
        bx = _bezier_x(x1, x2, u) - t
        dbx = _bezier_dx(x1, x2, u)
        if abs(dbx) < 1e-10:
            break
        u = u - bx / dbx
        u = max(0.0, min(1.0, u))

    return _bezier_y(y1, y2, u)


def _bezier_x(x1: float, x2: float, u: float) -> float:
    c = 3.0 * x1
    b = 3.0 * (x2 - x1) - c
    a = 1.0 - c - b
    return ((a * u + b) * u + c) * u


def _bezier_dx(x1: float, x2: float, u: float) -> float:
    c = 3.0 * x1
    b = 3.0 * (x2 - x1) - c
    a = 1.0 - c - b
    return (3.0 * a * u + 2.0 * b) * u + c


def _bezier_y(y1: float, y2: float, u: float) -> float:
    c = 3.0 * y1
    b = 3.0 * (y2 - y1) - c
    a = 1.0 - c - b
    return ((a * u + b) * u + c) * u
