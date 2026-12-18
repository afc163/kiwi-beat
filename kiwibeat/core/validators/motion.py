"""Reject a generated DSL in which nothing moves.

A model sometimes answers a long layer request with every layer present but
every transform static, and can do so on every attempt. The layer checks pass
such an answer, so the caller would get a still picture.

A DSL "moves" when at least one layer (children included) has a transform
property with ``a`` true, or contains a particle layer (the emitter moves
even when every image is asked to stay still). Generation pipelines only:
an edit may legitimately ask to remove all motion.
"""

from __future__ import annotations

from typing import Any, Iterator

from ..errors import ValidationError

TRANSFORM_KEYS = ("position", "scale", "rotation", "opacity", "anchor")


class NoMotionError(ValidationError):
    """Every layer of the generated DSL is static."""

    def __init__(self, layer_count: int):
        self.layer_count = layer_count
        super().__init__(
            f"the result has no animation: position/scale/rotation/opacity/anchor are static on all "
            f"{layer_count} layers",
            model_feedback=f"生成结果没有任何动画：{layer_count} 个图层的 position/scale/rotation/opacity/anchor 全部静止",
        )


def _walk(layers: Any) -> Iterator[dict]:
    for layer in layers or []:
        if isinstance(layer, dict):
            yield layer
            yield from _walk(layer.get("children"))


def _moves(layer: dict) -> bool:
    if layer.get("type") == "particle":
        return True
    return any(isinstance(layer.get(key), dict) and layer[key].get("a") for key in TRANSFORM_KEYS)


def animated_layer_count(dsl: Any) -> tuple[int, int]:
    """(moving, total) layers of a DSL, children included."""
    layers = list(_walk(dsl.get("layers") if isinstance(dsl, dict) else None))
    return sum(_moves(layer) for layer in layers), len(layers)


def validate_has_motion(dsl: Any) -> None:
    moving, total = animated_layer_count(dsl)
    if total and not moving:
        raise NoMotionError(total)


def no_motion_feedback(exc: Any) -> str:
    """Retry hint after a static answer ("" for any other error); model-facing (Chinese)."""
    if not isinstance(exc, NoMotionError):
        return ""
    return ("上一次输出的所有图层都是静止的，没有任何动画。请按用户描述为需要运动的图层编写关键帧动画"
            "（入场、强调、循环等），描述中要求保持静止的图层可以不动；图层一个都不能少。")
