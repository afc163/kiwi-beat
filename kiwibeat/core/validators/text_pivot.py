"""Text anchors written from the text box's top-left -> the text's own origin.

A text layer's local origin is the horizontal align point on the first
baseline (the text positioning rule of the DSL definition in the prompts), not the top-left of
its width x height box. When a text has to rotate or scale "around its own
centre", the model writes the anchor the way it does for images, measured from
the top-left of the text box (centre = ``[width/2, height/2, 0]``), and adds
the same vector to ``position`` so the layout at t=0 does not move. The
prompts ask for exactly that; this pass converts the anchor into the origin's
frame, which the converter and downstream read::

    delta     = [a·w, (h − size)/2 + BASELINE_RATIO·size]    a = 0 / 0.5 / 1 (left / center / right)
              = [a·w, h/2 + 0.3·size]                       (same baseline as ``rest_position``)
    anchor'   = anchor − delta                              (z untouched)
    position' = position − delta                            (static value and every keyframe, z untouched)

``position − anchor`` (where the origin sits in the parent) is unchanged, so
the layout at rest never moves; only the pivot moves to the point the model
meant. For the centre that is ``[(0.5 − a)·w, −0.3·size]``, the bbox centre in
the origin's frame, and ``position'`` at rest is the bbox centre on the canvas.

w / h / size come from the caller's ``text_layers`` spec when the layer matches
one by id (``validate_text_layers`` has already repaired width / height to it),
otherwise from the layer itself; a missing height falls back to the converter's
1.2 x size line box, a missing width is only needed for center / right text.

Guard: an anchor with y < 0 is left alone (``reason="already_baseline"``).
In the box-top-left frame that would be a pivot above the text box, which the
model does not write; in the origin's frame every point above the baseline is
negative, so such an anchor is already converted (copied from a returned DSL,
or written straight from the DSL definition) and converting it again would
lift the pivot by another h/2 + 0.3·size.

Not idempotent in general: a converted anchor is still non-zero, and one whose
y stays >= 0 (a pivot below the baseline, e.g. the bottom edge) would be
shifted again by a second pass. Generation pipelines call it exactly once per model response,
right after ``validate_text_layers`` and before ``apply_rotations``; edit
pipelines never call it (their base DSL was converted when it was generated).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from .layer_rotation import _number, _shift_position
from .text_blocks import text_fields
from .text_layers import BASELINE_RATIO

_ALIGN_FACTOR = {"left": 0.0, "center": 0.5, "right": 1.0}
# The converter's default line box when a layer has no height (size x 1.2).
_DEFAULT_LINE_HEIGHT = 1.2
_EPS = 1e-6


def _text_layers(layers: Any):
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        if layer.get("type") == "text":
            yield layer
        yield from _text_layers(layer.get("children"))


def _point(value: Any) -> bool:
    return isinstance(value, list) and len(value) >= 2 and all(_number(v) for v in value[:2])


def _readable_position(prop: Any) -> bool:
    if not isinstance(prop, dict):
        return False
    if not prop.get("a"):
        return _point(prop.get("value"))
    curves = prop.get("animation")
    return (isinstance(curves, list) and bool(curves)
            and all(isinstance(c, dict) and _point(c.get("start")) and _point(c.get("end")) for c in curves))


def _positive(value: Any) -> bool:
    return _number(value) and value > 0


def _convert(layer: Dict[str, Any], spec: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    anchor = layer.get("anchor")
    if not isinstance(anchor, dict):
        return None                                   # no anchor = [0, 0, 0]
    row: Dict[str, Any] = {"layer_id": layer.get("id"), "converted": False}
    if anchor.get("a"):
        return {**row, "reason": "animated_anchor"}
    value = anchor.get("value")
    if not _point(value):
        return {**row, "reason": "unreadable_anchor"}
    if abs(value[0]) <= _EPS and abs(value[1]) <= _EPS:
        return None                                   # already the align point x baseline
    row["anchor_from"] = [value[0], value[1]]
    if value[1] < -_EPS:
        return {**row, "reason": "already_baseline"}  # above the box top: origin frame already
    fields = text_fields(layer)
    align = str(fields.get("align") or "left").lower()
    if align not in _ALIGN_FACTOR:
        return {**row, "reason": f"unknown_align:{align}"}
    factor = _ALIGN_FACTOR[align]
    if spec is not None:
        width, height, size = spec["bbox"][2], spec["bbox"][3], spec["size"]
    else:
        width, height, size = layer.get("width"), layer.get("height"), fields.get("size")
    if not _positive(size):
        return {**row, "reason": "missing_size"}
    if not _positive(height):
        height = _DEFAULT_LINE_HEIGHT * float(size)
        row["height_defaulted"] = True
    if factor and not _positive(width):
        return {**row, "reason": "missing_width"}
    if not _readable_position(layer.get("position")):
        return {**row, "reason": "unreadable_position"}

    dx = factor * float(width) if factor else 0.0
    dy = (float(height) - float(size)) / 2.0 + BASELINE_RATIO * float(size)
    value[0] = round(value[0] - dx, 3)
    value[1] = round(value[1] - dy, 3)
    _shift_position(layer["position"], -dx, -dy)
    return {**row, "converted": True, "align": align, "source": "spec" if spec is not None else "layer",
            "anchor_to": [value[0], value[1]], "delta": [round(dx, 3), round(dy, 3)]}


def convert_text_anchors(
    dsl: Dict[str, Any],
    specs: Sequence[Dict[str, Any]] = (),
) -> List[Dict[str, Any]]:
    """Convert every non-zero static text anchor in place (children included).

    Returns one row per text layer with a non-zero anchor: converted rows carry
    ``anchor_from`` / ``anchor_to`` / ``delta`` (the vector subtracted from the
    anchor and from every position keyframe); rows left untouched carry
    ``converted=False`` and a ``reason`` (``already_baseline`` for y < 0,
    animated anchor, missing width for center / right text, unreadable
    fields). Layers with anchor ``[0, 0, 0]``
    produce no row. Call once per DSL (see the module docstring).
    """
    if not isinstance(dsl, dict):
        return []
    specs_by_id = {str(spec["id"]): spec for spec in specs}
    rows = (_convert(layer, specs_by_id.get(str(layer.get("id"))))
            for layer in list(_text_layers(dsl.get("layers"))))
    return [row for row in rows if row]
