"""Caller-supplied native text layers (``text_layers`` request field).

Input shape: a compact text layer reduced to the fields the DSL ``text``
layer carries::

    {"id": "txt_1", "content": "Sample title", "bbox": [200, 120, 300, 60],
     "font_family": "AlibabaPuHuiTi", "font_size": 40, "color": "#3366CC",
     "letter_spacing": 0, "align": "left", "rotation": 0}

The service guarantees input → output consistency only: every spec becomes
exactly one ``type=text`` layer whose content and style fields are copied
verbatim; the model only decides the animation. The rest position is computed
here (align point + baseline inside the bbox) so the model never has to derive
text geometry. A non-zero ``rotation`` is applied after validation with the same
null-wrapper rewrite as image layers, compensated so the text keeps its bbox
centre. Font availability, OCR confidence and raster fallbacks are the caller's
responsibility.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...prompts.text_layer_text import (
    OCCUPIED_AREA_ITEM,
    OCCUPIED_AREA_RULE,
    OCCUPIED_AREA_SEPARATOR,
    OCCUPIED_AREA_TILTED,
    TEXT_ANCHOR_RULE,
    TEXT_COPY_RULE,
    TEXT_GROUP_RULE,
    TEXT_LAYERS_HEADER,
    TEXT_LAYERS_RULES_HEADER,
    TEXT_OCCUPIED_NOTE,
    TEXT_PIVOT_RULE,
    TEXT_ROTATION_NOTE,
    TEXT_TILTED_OCCUPIED_NOTE,
)
from ..errors import ValidationError
from .layer_rotation import _number, _walk, apply_rotations, rotated_bounds
from .text_blocks import TEXT_BLOCK_KEYS, set_text_field, text_fields

_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
_ALIGNS = ("left", "center", "right")
# Share of the em box above the baseline; places the baseline inside the bbox so
# the glyphs sit vertically centred for CJK and Latin fonts alike.
BASELINE_RATIO = 0.8
_EPS = 1e-6
# The prompt text (TEXT_PIVOT_RULE, imported above for existing callers, and
# the rest of the text-asset block) lives in prompts/text_layer_text.py.


def _angle(value: Any, where: str) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (list, tuple)):
        if len(value) != 3 or not all(_number(v) for v in value):
            raise ValueError(f"{where} rotation must be a number or [0, 0, z]")
        if abs(value[0]) > _EPS or abs(value[1]) > _EPS:
            raise ValueError(f"{where} rotation supports the Z axis only: X/Y must be 0")
        value = value[2]
    if not _number(value):
        raise ValueError(f"{where} rotation must be a number or [0, 0, z]")
    return float(value)


def rest_position(spec: Dict[str, Any]) -> Tuple[float, float]:
    """The DSL ``position`` of the text at rest: align point x, baseline y."""
    x, y, w, h = spec["bbox"]
    size = spec["size"]
    align_x = {"left": 0.0, "center": w / 2.0, "right": w}[spec["align"]]
    baseline = (h - size) / 2.0 + BASELINE_RATIO * size
    return round(x + align_x, 3), round(y + baseline, 3)


def parse_text_layers(raw: Any) -> List[Dict[str, Any]]:
    """Validate the request field and return normalized specs (empty when absent)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("text_layers must be an array")
    specs: List[Dict[str, Any]] = []
    seen: set = set()
    for idx, item in enumerate(raw):
        where = f"text_layers[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{where} must be an object")
        text_id = str(item.get("id") or f"txt_{idx + 1}").strip()
        if not text_id or text_id in seen:
            raise ValueError(f"{where} id is empty or repeated: {text_id!r}")
        seen.add(text_id)
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError(f"{where} content must not be empty")
        bbox = item.get("bbox")
        if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4 and all(_number(v) for v in bbox)
                and bbox[2] > 0 and bbox[3] > 0):
            raise ValueError(f"{where} bbox must be [x, y, w, h] with w and h above 0")
        font = item.get("font_family", item.get("font"))
        if not isinstance(font, str) or not font.strip():
            raise ValueError(f"{where} font_family must not be empty")
        size = item.get("font_size", item.get("size"))
        if not _number(size) or size <= 0:
            raise ValueError(f"{where} font_size must be a number above 0")
        color = item.get("color")
        if not isinstance(color, str) or not _COLOR.match(color):
            raise ValueError(f"{where} color must be #RRGGBB")
        spacing = item.get("letter_spacing", 0)
        spacing = 0 if spacing is None else spacing
        if not _number(spacing):
            raise ValueError(f"{where} letter_spacing must be a number")
        align = str(item.get("align") or "left").lower()
        if align not in _ALIGNS:
            raise ValueError(f"{where} align must be left / center / right")
        spec = {
            "id": text_id,
            "content": content,
            "bbox": [float(v) for v in bbox],
            "font": font.strip(),
            "size": float(size),
            "color": color.upper(),
            "letter_spacing": float(spacing),
            "align": align,
            "rotation": _angle(item.get("rotation"), where),
        }
        spec["position"] = list(rest_position(spec))
        specs.append(spec)
    return specs


def _box_text(box: Sequence[float]) -> str:
    return "[" + ", ".join(f"{round(float(v), 1):g}" for v in box) + "]"


def occupied_box(spec: Dict[str, Any]) -> List[float]:
    """Canvas area the text keeps at rest: its bbox, or the rotated footprint when tilted."""
    if spec.get("rotation"):
        return rotated_bounds(spec["bbox"], spec["rotation"])
    return [float(v) for v in spec["bbox"]]


def occupied_area_rule(specs: Sequence[Dict[str, Any]]) -> str:
    """Layout rule naming every text box as a fixed area model-placed images must avoid."""
    parts = []
    for i, s in enumerate(specs, 1):
        tilted = OCCUPIED_AREA_TILTED if s.get("rotation") else ""
        parts.append(OCCUPIED_AREA_ITEM.format(index=i, content=s["content"], tilted=tilted,
                                               box=_box_text(occupied_box(s))))
    return OCCUPIED_AREA_RULE.format(areas=OCCUPIED_AREA_SEPARATOR.join(parts))


def prompt_lines(specs: Sequence[Dict[str, Any]], *, occupied: bool = False) -> List[str]:
    """The text-asset block of the user prompt (model-facing).

    ``occupied`` (some images have no start_bbox) adds each text's fixed
    occupied area so the model lays the free images around it.
    """
    if not specs:
        return []
    lines = ["", TEXT_LAYERS_HEADER]
    for i, s in enumerate(specs, 1):
        w, h = s["bbox"][2], s["bbox"][3]
        px, py = s["position"]
        extra = TEXT_ROTATION_NOTE.format(rotation=s["rotation"]) if s["rotation"] else ""
        if occupied:
            extra += TEXT_OCCUPIED_NOTE.format(box=_box_text(s["bbox"]))
            if s["rotation"]:
                extra += TEXT_TILTED_OCCUPIED_NOTE.format(box=_box_text(occupied_box(s)))
        lines.append(
            f"  [T{i}] id={s['id']} content={s['content']!r} font={s['font']!r} size={s['size']:g} "
            f"color={s['color']} letter_spacing={s['letter_spacing']:g} align={s['align']} "
            f"width={w:g} height={h:g} position=[{px:g}, {py:g}]{extra}"
        )
    lines.append(TEXT_LAYERS_RULES_HEADER)
    lines.append(TEXT_COPY_RULE)
    lines.append(TEXT_ANCHOR_RULE)
    lines.append(TEXT_PIVOT_RULE)
    lines.append(TEXT_GROUP_RULE)
    return lines


def _text_layers(dsl: Dict[str, Any]):
    entries: list = []
    _walk(dsl.get("layers") or [], None, entries)
    return [(container, index, layer, parent_id) for container, index, layer, parent_id in entries
            if layer.get("type") == "text"]


MAX_LISTED_TEXT_IDS = 5


def missing_text_layer_ids(dsl: Any, specs: Sequence[Dict[str, Any]]) -> List[str]:
    """Ids of the specs no text layer of ``dsl`` answers, bound as in
    ``validate_text_layers`` (by id, else by content among text layers
    without a spec id). Diagnostic only: never raises."""
    if not specs:
        return []
    layers = dsl.get("layers") if isinstance(dsl, dict) else None
    texts = [layer for _, _, layer, _ in _text_layers(dsl)] if isinstance(layers, list) else []
    spec_ids = {spec["id"] for spec in specs}
    text_ids = {str(layer.get("id")) for layer in texts}
    return [spec["id"] for spec in specs
            if spec["id"] not in text_ids
            and not any(text_fields(layer).get("content") == spec["content"]
                        and str(layer.get("id")) not in spec_ids for layer in texts)]


def missing_text_layer_feedback(ids: Sequence[str], total: int) -> str:
    """One retry sentence for dropped caller texts; "" when none (model-facing, Chinese)."""
    if not ids:
        return ""
    shown = "、".join(str(lid) for lid in ids[:MAX_LISTED_TEXT_IDS]) + (" 等" if len(ids) > MAX_LISTED_TEXT_IDS else "")
    return (f"另外漏掉了 {len(ids)} 条文字素材（{shown}）：全部 {total} 条文字素材都必须各自对应一个 type=text 图层，"
            "内容与样式原样保留。")


def validate_text_layers(dsl: Dict[str, Any], specs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each spec must appear exactly once with content/size/color/align intact.

    Font, letter_spacing, width and height are repaired silently (the model
    may omit or round them); so is a size within 0.5 of the spec (the prompt
    prints it with ``:g``, so 18.437219 comes back as 18.4372): the returned
    text carries the spec's exact size. The returned list records those
    repairs. Any other deviation raises ``ValidationError`` (English message,
    the model's diagnostic in ``model_feedback``) so the normal retry runs.

    Style is read and repaired through ``text_fields`` / ``set_text_field``:
    the nested ``text`` block wins over flat fields, as in the converter, so
    what passes here is exactly what the returned DSL renders.
    """
    if not specs:
        return []
    texts = [layer for _, _, layer, _ in _text_layers(dsl)]
    spec_ids = {s["id"] for s in specs}
    by_id: Dict[str, List[Dict[str, Any]]] = {}
    for layer in texts:
        by_id.setdefault(str(layer.get("id")), []).append(layer)
    repairs: List[Dict[str, Any]] = []
    parents = {id(layer): parent_id for _, _, layer, parent_id in _text_layers(dsl)}
    for spec in specs:
        matches = by_id.get(spec["id"]) or [
            layer for layer in texts
            if text_fields(layer).get("content") == spec["content"] and str(layer.get("id")) not in spec_ids
        ]
        label = f"文字素材 {spec['id']}（{spec['content']}）"
        label_en = f"text asset {spec['id']} ({spec['content']})"
        if not matches:
            raise ValidationError(f"{label_en} is missing from the output; every text asset needs a type=text layer",
                                  model_feedback=f"{label} 在输出中缺失，每条文字素材必须生成一个 type=text 图层")
        if len(matches) > 1:
            raise ValidationError(f"{label_en} appears {len(matches)} times in the output; it must appear once",
                                  model_feedback=f"{label} 在输出中出现 {len(matches)} 次，必须恰好一次")
        layer = matches[0]
        fields = text_fields(layer)
        if fields.get("content") != spec["content"]:
            raise ValidationError(f"{label_en} content was rewritten as {fields.get('content')!r}; it must be kept",
                                  model_feedback=f"{label} 内容被改写为 {fields.get('content')!r}，必须原样保留")
        size = fields.get("size")
        if not _number(size) or abs(float(size) - spec["size"]) > 0.5:
            raise ValidationError(f"{label_en} size should be {spec['size']:g}, got {size!r}",
                                  model_feedback=f"{label} size 应为 {spec['size']:g}，实际 {size!r}")
        color = fields.get("color")
        if not isinstance(color, str) or color.upper() != spec["color"]:
            raise ValidationError(f"{label_en} color should be {spec['color']}, got {color!r}",
                                  model_feedback=f"{label} color 应为 {spec['color']}，实际 {color!r}")
        align = str(fields.get("align") or "left").lower()
        if align != spec["align"]:
            if (parents.get(id(layer)) is not None or layer.get("parent")
                    or not _rests_at(layer, spec["position"])):
                raise ValidationError(f"{label_en} align should be {spec['align']}, got {align}",
                                      model_feedback=f"{label} align 应为 {spec['align']}，实际 {align}")
            # The model kept the position computed for the requested align and
            # only lost the align field (a retry would repeat the same answer):
            # the requested align is the one that renders at that position.
            repairs.append({"layer_id": layer.get("id"), "field": "align",
                            "from": fields.get("align"), "to": spec["align"]})
            set_text_field(layer, "align", spec["align"])
        for key, want in (("id", spec["id"]), ("font", spec["font"]), ("size", spec["size"]),
                          ("letter_spacing", spec["letter_spacing"]),
                          ("width", spec["bbox"][2]), ("height", spec["bbox"][3])):
            have = fields.get(key) if key in TEXT_BLOCK_KEYS else layer.get(key)
            same = (have == want) if key in ("id", "font") else (_number(have) and abs(float(have) - want) < 1e-6)
            if not same:
                repairs.append({"layer_id": layer.get("id"), "field": key, "from": have, "to": want})
                if key == "id":
                    for child in layer.get("children") or []:
                        if isinstance(child, dict):
                            child["parent"] = want
                set_text_field(layer, key, want)
    return repairs


def _rests_at(layer: Dict[str, Any], position: Sequence[float], tol: float = 1.0) -> bool:
    """True when a root text layer with a zero x/y anchor shows at ``position``.

    Static: its value. Animated: the end of its last position curve or of
    any curve (entry/exit motion around the rest position).
    """
    anchor = layer.get("anchor")
    if isinstance(anchor, dict):
        if anchor.get("a") is not False:
            return False
        value = anchor.get("value")
        if not (isinstance(value, list) and len(value) >= 2 and all(_number(v) for v in value[:2])
                and abs(value[0]) <= 1e-6 and abs(value[1]) <= 1e-6):
            return False
    elif anchor is not None:
        return False
    prop = layer.get("position")
    if not isinstance(prop, dict):
        return False
    if prop.get("a") is False:
        points = [prop.get("value")]
    else:
        curves = prop.get("animation") if isinstance(prop.get("animation"), list) else []
        points = [c.get(k) for c in curves if isinstance(c, dict) for k in ("start", "end")]
    return any(
        isinstance(p, list) and len(p) >= 2 and all(_number(v) for v in p[:2])
        and abs(p[0] - position[0]) <= tol and abs(p[1] - position[1]) <= tol
        for p in points
    )


def apply_text_rotations(dsl: Dict[str, Any], specs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Wrap rotated text layers so they tilt about their bbox centre.

    Shares ``apply_rotations`` with image layers: the wrapper carries the
    fixed angle about the bbox centre and the model's position animation, the
    text layer keeps its own scale / opacity animation underneath.
    """
    return apply_rotations(dsl, (), specs)
