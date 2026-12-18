"""Regression pins for the text-layer positioning contract (the DSL's text-layer positioning semantics).

Contract: the local origin of a text layer = horizontal align point × first-line baseline; position
is that point in the parent's coordinates; width/height take no part in positioning. Built from
text_layers:
    position = (x + a·w, y + (h − f)/2 + BASELINE_RATIO·f) = (x + a·w, y + h/2 + 0.3f)
Rotation wrapper: wrapper position = bbox centre C, anchor = C − origin = ((0.5 − a)·w, −0.3f), the
text at [0, 0].

Synthetic case (canvas 800×450): three texts cover left / centre / right alignment, the last two with
a caller rotation (8° and −12°); every expected value below is worked out by hand from the formulas
above. A change to the formula or the constants must change the DSL specification as well and be
announced to downstream consumers, not only here.
"""

import math

import pytest

from kiwibeat.core.validators.layer_rotation import apply_rotations
from kiwibeat.core.validators.text_layers import BASELINE_RATIO, parse_text_layers, rest_position

# Synthetic text_layers (canvas_size = [800, 450])
RAW = [
    {"id": "title", "content": "Sample title", "bbox": [40, 40, 400, 60], "font_family": "AlibabaPuHuiTi",
     "font_size": 40, "color": "#FFFFFF", "letter_spacing": 4, "align": "left", "rotation": 0},
    {"id": "message", "content": "示例文字", "bbox": [100, 160, 300, 50], "font_family": "AlibabaPuHuiTi",
     "font_size": 30, "color": "#FFEEAA", "letter_spacing": 2, "align": "center", "rotation": 8},
    {"id": "action", "content": "示例按钮", "bbox": [120, 260, 200, 40], "font_family": "AlibabaPuHuiTi",
     "font_size": 20, "color": "#AACCFF", "letter_spacing": 6, "align": "right", "rotation": -12},
]

# Origin without rotation (= the text position): (x + a·w, y + h/2 + 0.3f)
#   title (40 + 0, 40 + 30 + 12), message (100 + 150, 160 + 25 + 9), action (120 + 200, 260 + 20 + 6)
REST = {"title": (40.0, 82.0), "message": (250.0, 194.0), "action": (320.0, 286.0)}
# Rotation wrapper: position = bbox centre C, anchor = C − origin
WRAPPER = {"message": ((250.0, 185.0), (0.0, -9.0)), "action": ((220.0, 280.0), (-100.0, -6.0))}
# Origin on the canvas (right-hand side of the downstream acceptance equation M_DSL·(0,0,1)ᵀ)
# = C + R(θ)·((a − 0.5)·w, 0.3f):
#   message C (250, 185) + R(8°)·(0, 9), action C (220, 280) + R(−12°)·(100, 6)
CANVAS_ORIGIN = {"title": (40.0, 82.0), "message": (248.747442, 193.912413), "action": (319.06223, 265.077717)}


def _static(value):
    return {"a": False, "value": value}


def _text_layer(spec, z):
    px, py = spec["position"]
    return {
        "id": spec["id"], "name": spec["content"], "type": "text",
        "width": spec["bbox"][2], "height": spec["bbox"][3],
        "description": {"self": spec["content"], "composite": spec["content"]},
        "parent": None, "time_range": [0, 4],
        "text": {"content": spec["content"], "font": spec["font"], "size": spec["size"], "color": spec["color"],
                 "align": spec["align"], "letter_spacing": spec["letter_spacing"]},
        "position": _static([px, py, z]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
        "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": [],
    }


def _rotated_dsl():
    specs = parse_text_layers(RAW)
    dsl = {"meta": {"name": "sample", "width": 800, "height": 450, "duration": 4, "fps": 30, "loop": False},
           "layers": [_text_layer(s, z) for z, s in enumerate(specs, start=3)]}
    report = apply_rotations(dsl, (), specs)
    return dsl, specs, report


def _local(layer):
    """T(position) · Rz(rotation.z) · S(scale) · T(−anchor) as a 2D affine (a, b, c, d, e, f)."""
    px, py = layer["position"]["value"][:2]
    ax, ay = layer["anchor"]["value"][:2]
    sx, sy = layer["scale"]["value"][:2]
    rad = math.radians(layer["rotation"]["value"][2])
    cos_t, sin_t = math.cos(rad), math.sin(rad)
    a, b, c, d = cos_t * sx, sin_t * sx, -sin_t * sy, cos_t * sy
    return a, b, c, d, px - (a * ax + c * ay), py - (b * ax + d * ay)


def _mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2,
            a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def _world_origin(dsl, text_id):
    """M_DSL · (0, 0, 1)ᵀ: the text's local origin carried to the canvas along the parent chain."""
    chain = []

    def find(layers, path):
        for layer in layers:
            here = path + [layer]
            if layer.get("id") == text_id:
                chain.extend(here)
                return True
            if find(layer.get("children") or [], here):
                return True
        return False

    assert find(dsl["layers"], [])
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    for layer in chain:
        m = _mul(m, _local(layer))
    return m[4], m[5]


def test_baseline_ratio_is_pinned():
    assert BASELINE_RATIO == 0.8


@pytest.mark.parametrize("text_id", ["title", "message", "action"])
def test_rest_position_is_align_point_on_first_baseline(text_id):
    spec = next(s for s in parse_text_layers(RAW) if s["id"] == text_id)
    assert rest_position(spec) == REST[text_id]
    assert tuple(spec["position"]) == REST[text_id]
    # Equivalent form y + h/2 + 0.3f; x at the bbox left / centre / right
    x, y, w, h = spec["bbox"]
    a = {"left": 0.0, "center": 0.5, "right": 1.0}[spec["align"]]
    assert rest_position(spec) == pytest.approx((x + a * w, y + h / 2 + 0.3 * spec["size"]), abs=1e-9)


def test_rest_position_depends_only_on_bbox_size_and_align():
    """width/height enter the formula only through the bbox; font, colour, letter spacing and
    rotation do not move the origin."""
    base = parse_text_layers([RAW[1]])[0]
    other = parse_text_layers([{**RAW[1], "font_family": "Arial", "color": "#000000",
                                "letter_spacing": 40, "rotation": 30}])[0]
    assert rest_position(base) == rest_position(other)


def test_rotation_wrapper_pivots_on_bbox_centre():
    dsl, _, report = _rotated_dsl()
    assert sorted(r["layer_id"] for r in report if r.get("wrapped")) == ["action", "message"]
    by_id = {layer["id"]: layer for layer in dsl["layers"]}

    title = by_id["title"]                       # 0°: no wrapper, stays a root layer as it is
    assert title["type"] == "text" and title["position"]["value"][:2] == list(REST["title"])

    rotation = {item["id"]: item["rotation"] for item in RAW}
    for text_id, (position, anchor) in WRAPPER.items():
        wrapper = by_id[f"{text_id}__rot"]
        assert wrapper["type"] == "null" and wrapper["parent"] is None
        assert wrapper["rotation"] == _static([0, 0, float(rotation[text_id])])
        assert tuple(wrapper["position"]["value"][:2]) == position
        assert tuple(wrapper["anchor"]["value"][:2]) == anchor
        [child] = wrapper["children"]
        assert child["id"] == text_id and child["parent"] == f"{text_id}__rot"
        assert child["position"] == _static([0, 0, 0]) and child["anchor"] == _static([0, 0, 0])
        assert child["rotation"] == _static([0, 0, 0])


@pytest.mark.parametrize("text_id", ["title", "message", "action"])
def test_canvas_origin_matches_closed_form(text_id):
    """Origin on the canvas = C + R(θ)·((a − 0.5)·w, 0.3f): the unrotated align point × baseline
    turned about the bbox centre."""
    dsl, specs, _ = _rotated_dsl()
    spec = next(s for s in specs if s["id"] == text_id)
    got = _world_origin(dsl, text_id)
    assert got == pytest.approx(CANVAS_ORIGIN[text_id], abs=1e-5)

    x, y, w, h = spec["bbox"]
    a = {"left": 0.0, "center": 0.5, "right": 1.0}[spec["align"]]
    rad = math.radians(spec["rotation"])
    dx, dy = (a - 0.5) * w, 0.3 * spec["size"]
    closed = (x + w / 2 + dx * math.cos(rad) - dy * math.sin(rad),
              y + h / 2 + dx * math.sin(rad) + dy * math.cos(rad))
    assert got == pytest.approx(closed, abs=1e-6)
