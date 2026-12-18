"""Rotating / scaling about the text centre: an anchor the model wrote from the text box's top-left
corner is converted to the align point × baseline origin (validators.text_pivot).

Synthetic case (fixtures/text_pivot/centre_anchor_written_from_box_top_left.json): 480×270 canvas,
two texts (title left-aligned, tag centred) move, rotate and scale about their own centres at the
same time, keyframes at 0, 2 and 4 s. The model writes them like images: anchor = [w/2, h/2] and the
same vector added to position, so the layout at 0 s is right but the pivot lies h/2 + 0.3·size below
the bbox centre. The conversion:
    delta = [a·w, h/2 + 0.3·size], anchor −= delta, position −= delta at every keyframe (z unchanged)
After the conversion the centre anchor = [(0.5 − a)·w, −0.3·size] and position(t=0) = the bbox centre.
"""

import copy
import json
import math
from pathlib import Path

import pytest

from kiwibeat.core.types import PipelineName
from kiwibeat.core.validators.layer_rotation import apply_rotations
from kiwibeat.core.validators.text_layers import TEXT_PIVOT_RULE, parse_text_layers, rest_position
from kiwibeat.core.validators.text_pivot import convert_text_anchors

from . import test_particle_generation as particle_case
from .test_text_origin_contract import CANVAS_ORIGIN, REST, WRAPPER
from .test_text_origin_contract import RAW as CONTRACT_RAW

FIXTURE = Path(__file__).parent / "fixtures" / "text_pivot" / "centre_anchor_written_from_box_top_left.json"
ALIGN = {"left": 0.0, "center": 0.5, "right": 1.0}
# Displacement from the rest position at 0 s, by keyframe time (seconds)
OFFSETS = {
    "title": {0: (0, 0), 2: (30, -10), 4: (0, 0)},
    "tag": {0: (0, 0), 2: (-20, 10), 4: (0, 0)},
}
SYSTEM_RULE = "需要绕文字中心旋转 / 缩放时，anchor 一律按「文字框左上角为原点」填写"


def _static(value):
    return {"a": False, "value": value}


def _load():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return fixture, fixture["dsl"], parse_text_layers(fixture["text_layers"])


def _by_id(dsl):
    found = {}

    def walk(layers):
        for layer in layers:
            found[layer["id"]] = layer
            walk(layer.get("children") or [])

    walk(dsl["layers"])
    return found


def _points(prop):
    """Every position point: the static value, or each segment's start and end."""
    if not prop["a"]:
        return [prop["value"]]
    return [point for curve in prop["animation"] for point in (curve["start"], curve["end"])]


def _delta(spec):
    x, y, w, h = spec["bbox"]
    return [ALIGN[spec["align"]] * w, h / 2 + 0.3 * spec["size"]]


def _centre_local(spec):
    """The bbox centre in the frame of the text origin (align point × baseline)."""
    return [(0.5 - ALIGN[spec["align"]]) * spec["bbox"][2], -0.3 * spec["size"]]


def _centre(spec):
    x, y, w, h = spec["bbox"]
    return [x + w / 2, y + h / 2]


def _at(prop, t):
    """Property value at a keyframe time (segment boundary) or the static value."""
    if not prop["a"]:
        return prop["value"]
    curves = prop["animation"]
    for curve in curves:
        if abs(curve["t"][0] - t) < 1e-9:
            return curve["start"]
    assert abs(curves[-1]["t"][1] - t) < 1e-9
    return curves[-1]["end"]


def _affine(layer, t=0.0):
    """T(position) · Rz(rotation.z) · S(scale) · T(−anchor) as (a, b, c, d, e, f)."""
    px, py = _at(layer["position"], t)[:2]
    ax, ay = _at(layer["anchor"], t)[:2]
    sx, sy = _at(layer["scale"], t)[:2]
    rad = math.radians(_at(layer["rotation"], t)[2])
    cos_t, sin_t = math.cos(rad), math.sin(rad)
    a, b, c, d = cos_t * sx, sin_t * sx, -sin_t * sy, cos_t * sy
    return a, b, c, d, px - (a * ax + c * ay), py - (b * ax + d * ay)


def _apply(m, point):
    a, b, c, d, e, f = m
    return a * point[0] + c * point[1] + e, b * point[0] + d * point[1] + f


def _canvas(dsl, layer_id, point, t=0.0):
    """Canvas position of ``point`` (in the layer's own frame) through the parent chain."""
    layers = _by_id(dsl)
    layer = layers[layer_id]
    while layer is not None:
        point = _apply(_affine(layer, t), point)
        layer = layers.get(layer.get("parent"))
    return point


def _text_layer(spec, *, anchor=(0, 0), z=4, **props):
    """A text layer as the model writes it: anchor from the box top-left, position = given + anchor."""
    px, py = spec["position"]
    layer = {
        "id": spec["id"], "name": spec["content"], "type": "text", "width": spec["bbox"][2],
        "height": spec["bbox"][3], "description": {"self": spec["content"], "composite": spec["content"]},
        "parent": None, "time_range": [0, 4],
        "text": {"content": spec["content"], "font": spec["font"], "size": spec["size"], "color": spec["color"],
                 "align": spec["align"], "letter_spacing": spec["letter_spacing"]},
        "position": _static([px + anchor[0], py + anchor[1], z]), "anchor": _static([anchor[0], anchor[1], 0]),
        "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": [],
    }
    layer.update(props)
    return layer


def _centre_pivot(spec, **props):
    return _text_layer(spec, anchor=(spec["bbox"][2] / 2, spec["bbox"][3] / 2), **props)


def _dsl(*layers, width=960, height=540):
    return {"meta": {"name": "t", "width": width, "height": height, "duration": 4, "fps": 30, "loop": True},
            "layers": list(layers)}


# --- (a) the fixture case ------------------------------------------------------------

def test_fixture_case_moves_each_pivot_to_its_bbox_centre():
    _, dsl, specs = _load()
    before = copy.deepcopy(dsl)
    rows = convert_text_anchors(dsl, specs)

    assert [row["layer_id"] for row in rows] == [spec["id"] for spec in specs]
    assert all(row["converted"] and row["source"] == "spec" for row in rows)
    assert [row["align"] for row in rows] == [spec["align"] for spec in specs] == ["left", "center"]
    layers, old = _by_id(dsl), _by_id(before)
    # Worked by hand (see the fixture note). title: left, bbox [40, 30, 200, 50], size 30:
    # delta = [0, 25 + 9], anchor [100, 25] -> [100, -9], position(0) [140, 89] -> [140, 55] (bbox centre).
    assert layers["title"]["anchor"]["value"] == pytest.approx([100, -9, 0], abs=1e-9)
    assert _points(layers["title"]["position"])[0][:2] == pytest.approx([140, 55], abs=1e-9)
    # tag: center, bbox [300, 180, 120, 40], size 20: delta = [60, 20 + 6],
    # anchor [60, 20] -> [0, -6], position(0) [420, 226] -> [360, 200].
    assert layers["tag"]["anchor"]["value"] == pytest.approx([0, -6, 0], abs=1e-9)
    assert _points(layers["tag"]["position"])[0][:2] == pytest.approx([360, 200], abs=1e-9)

    for spec, row in zip(specs, rows):
        layer, was = layers[spec["id"]], old[spec["id"]]
        dx, dy = _delta(spec)
        assert row["delta"] == pytest.approx([dx, dy], abs=1e-3)
        assert row["anchor_from"] == was["anchor"]["value"][:2]
        ax, ay, az = was["anchor"]["value"]
        assert layer["anchor"]["value"] == pytest.approx([ax - dx, ay - dy, az], abs=1e-3)
        assert row["anchor_to"] == layer["anchor"]["value"][:2]
        # The model wrote [w/2, h/2]: the pivot is now the bbox centre.
        assert layer["anchor"]["value"][:2] == pytest.approx(_centre_local(spec), abs=0.01)
        # Every keyframe moves by the same delta, z untouched.
        new_points, old_points = _points(layer["position"]), _points(was["position"])
        assert len(new_points) == len(old_points) == 2 * (len(OFFSETS[spec["id"]]) - 1)
        for new, prev in zip(new_points, old_points):
            assert new[:2] == pytest.approx([prev[0] - dx, prev[1] - dy], abs=1e-3) and new[2] == prev[2]
        assert new_points[0][:2] == pytest.approx(_centre(spec), abs=0.01)
        # position − anchor (the origin) is unchanged: the layout at t=0 does not move.
        origin = [new_points[0][i] - layer["anchor"]["value"][i] for i in (0, 1)]
        assert origin == pytest.approx([old_points[0][i] - was["anchor"]["value"][i] for i in (0, 1)], abs=2e-3)
        assert origin == pytest.approx(rest_position(spec), abs=0.01)
        # Nothing else on the text changes (rotation, scale, opacity, text block ...).
        assert {k: v for k, v in layer.items() if k not in ("anchor", "position")} == \
               {k: v for k, v in was.items() if k not in ("anchor", "position")}

    # Background and the rotated image wrapper are untouched.
    assert [layer for layer in dsl["layers"] if layer["type"] != "text"] == \
           [layer for layer in before["layers"] if layer["type"] != "text"]
    assert layers["badge__rot"] == old["badge__rot"]


def test_fixture_case_rotates_and_scales_about_the_bbox_centre():
    """At every keyframe the bbox centre on the canvas = input centre + displacement; before the
    conversion it is more than 1 px off at 2 s (largest rotation and scale)."""
    _, dsl, specs = _load()
    before = copy.deepcopy(dsl)
    convert_text_anchors(dsl, specs)
    for spec in specs:
        cx, cy = _centre(spec)
        local = _centre_local(spec)
        for second, (ox, oy) in OFFSETS[spec["id"]].items():
            assert _canvas(dsl, spec["id"], local, float(second)) == pytest.approx((cx + ox, cy + oy), abs=0.01)
        # Origin at t=0 (rotation 0, scale 1) = rest_position.
        assert _canvas(dsl, spec["id"], (0, 0)) == pytest.approx(rest_position(spec), abs=0.01)
        ox, oy = OFFSETS[spec["id"]][2]
        assert math.dist(_canvas(before, spec["id"], local, 2.0), (cx + ox, cy + oy)) > 1.0


# --- (b) zero anchor, (c) align variants, free text -------------------------------

def test_zero_anchor_text_is_untouched():
    specs = parse_text_layers(CONTRACT_RAW)
    dsl = _dsl(*(_text_layer(spec, z=z) for z, spec in enumerate(specs, start=3)))
    before = copy.deepcopy(dsl)
    assert convert_text_anchors(dsl, specs) == []
    assert convert_text_anchors(dsl) == []
    assert dsl == before


@pytest.mark.parametrize("align", ["left", "center", "right"])
@pytest.mark.parametrize("point", ["centre", "bottom_left"])
def test_top_left_anchor_lands_on_the_box_point_the_model_named(align, point):
    [spec] = parse_text_layers([{**CONTRACT_RAW[1], "align": align, "rotation": 0}])
    x, y, w, h = spec["bbox"]
    named = (w / 2, h / 2) if point == "centre" else (0.0, h)
    layer = _text_layer(spec, anchor=named)
    dsl = _dsl(layer)

    [row] = convert_text_anchors(dsl, [spec])

    assert row["converted"] and row["align"] == align
    assert row["delta"] == pytest.approx(_delta(spec), abs=1e-3)
    # The pivot sits on the same box point, on the canvas and in the origin's frame.
    assert layer["position"]["value"][:2] == pytest.approx([x + named[0], y + named[1]], abs=1e-3)
    a = ALIGN[align]
    assert layer["anchor"]["value"][:2] == pytest.approx([named[0] - a * w, named[1] - h / 2 - 0.3 * spec["size"]],
                                                         abs=1e-3)
    if point == "centre":
        assert layer["anchor"]["value"][:2] == pytest.approx(_centre_local(spec), abs=1e-3)
    assert _canvas(dsl, spec["id"], (0, 0)) == pytest.approx(rest_position(spec), abs=2e-3)
    assert layer["position"]["value"][2] == 4 and layer["anchor"]["value"][2] == 0


def test_free_text_uses_its_own_fields_and_reports_what_it_cannot_convert():
    free = {"id": "deco", "content": "GO", "size": 40.0, "font": "F", "color": "#FFFFFF", "align": "center",
            "letter_spacing": 0.0, "bbox": [100, 100, 200, 60], "position": [200.0, 142.0]}
    centred = _centre_pivot(free)                                      # width 200, height 60
    no_height = _centre_pivot({**free, "id": "deco_h"})
    del no_height["height"]                                            # height -> 1.2 x 40 = 48
    left_no_width = _text_layer({**free, "id": "deco_w", "align": "left"}, anchor=(0, 30))
    del left_no_width["width"]                                         # left: the width is not needed
    centre_no_width = _centre_pivot({**free, "id": "deco_cw"})
    del centre_no_width["width"]
    animated = _centre_pivot({**free, "id": "deco_a"})
    animated["anchor"] = {"a": True, "animation": [
        {"t": [0, 4], "start": [100, 30, 0], "end": [0, 0, 0], "easing": [0.42, 0, 0.58, 1]}]}
    group = {"id": "group", "name": "编组", "type": "null", "width": 300, "height": 100,
             "description": {"self": "编组", "composite": "编组"}, "parent": None, "time_range": [0, 4],
             "position": _static([50, 50, 2]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
             "rotation": _static([0, 0, 0]), "opacity": _static(1),
             "children": [_centre_pivot({**free, "id": "deco_child"}, parent="group")]}
    dsl = _dsl(centred, no_height, left_no_width, centre_no_width, animated, group)
    before = copy.deepcopy(dsl)

    rows = {row["layer_id"]: row for row in convert_text_anchors(dsl)}

    layers = _by_id(dsl)
    assert rows["deco"]["source"] == "layer" and rows["deco"]["delta"] == [100.0, 42.0]
    assert layers["deco"]["anchor"]["value"] == [0.0, -12.0, 0]       # align point, 0.3 x 40 above the baseline
    assert layers["deco"]["position"]["value"] == [200.0, 130.0, 4]   # the box centre
    assert rows["deco_h"]["height_defaulted"] and rows["deco_h"]["delta"] == [100.0, 36.0]
    assert rows["deco_w"]["converted"] and layers["deco_w"]["anchor"]["value"] == [0.0, -12.0, 0]
    assert rows["deco_child"]["converted"] and layers["deco_child"]["position"]["value"] == [200.0, 130.0, 4]
    assert layers["group"]["position"] == before["layers"][5]["position"]
    for layer_id, reason in (("deco_cw", "missing_width"), ("deco_a", "animated_anchor")):
        assert rows[layer_id] == {**rows[layer_id], "converted": False, "reason": reason}
        assert layers[layer_id] == _by_id(before)[layer_id]


# message: center, w 300, f 30. Its converted centre pivot (0, -0.3f), the box left edge at the same
# height (-w/2, -0.3f), and a point just above the baseline.
@pytest.mark.parametrize("anchor", [(0.0, -9.0), (-150.0, -9.0), (25.0, -0.01)])
def test_anchor_above_the_box_top_is_already_in_the_origin_frame(anchor):
    """y < 0 can only be the origin frame (above the baseline): not converted again."""
    [spec] = parse_text_layers([CONTRACT_RAW[1]])         # message: center, h 50, f 30
    layer = _text_layer(spec, anchor=anchor)
    dsl = _dsl(layer)
    before = copy.deepcopy(dsl)

    [row] = convert_text_anchors(dsl, [spec])

    assert row == {"layer_id": "message", "converted": False, "anchor_from": list(anchor),
                   "reason": "already_baseline"}
    assert dsl == before


def test_second_pass_leaves_converted_centre_pivots_alone():
    """A converted centre anchor has y = −0.3·size < 0: a second pass by mistake moves nothing
    (the conversion still runs once per output, as agreed)."""
    _, dsl, specs = _load()
    convert_text_anchors(dsl, specs)
    once = copy.deepcopy(dsl)
    rows = convert_text_anchors(dsl, specs)
    assert [row["reason"] for row in rows] == ["already_baseline"] * len(specs) == ["already_baseline"] * 2
    assert dsl == once


# --- (d) caller rotation + model centre pivot ----------------------------------------

def test_caller_rotation_with_model_centre_pivot_keeps_the_origin_contract():
    """The three texts of test_text_origin_contract (left / centre / right aligned, the last two with
    a caller rotation), the model writing centre anchors by the new rule.

    The wrapper position is the same as with a zero anchor (bbox centre C); with a zero anchor the
    wrapper anchor = C − O, here the text itself carries C − O and the wrapper anchor becomes 0, the
    sum unchanged; the origin on the canvas matches the zero-anchor contract values.
    """
    specs = parse_text_layers(CONTRACT_RAW)
    dsl = _dsl(*(_centre_pivot(spec, z=z) for z, spec in enumerate(specs, start=3)))

    rows = convert_text_anchors(dsl, specs)
    report = apply_rotations(dsl, (), specs)

    assert [row["layer_id"] for row in rows if row["converted"]] == ["title", "message", "action"]
    assert sorted(row["layer_id"] for row in report if row.get("wrapped")) == ["action", "message"]
    layers = _by_id(dsl)
    title = layers["title"]                     # 0°: no wrapper, the pivot is the bbox centre
    assert title["parent"] is None and title["position"]["value"][:2] == pytest.approx(_centre(specs[0]), abs=1e-3)
    for text_id, (position, anchor) in WRAPPER.items():
        wrapper, child = layers[f"{text_id}__rot"], layers[text_id]
        tilt = float(next(item["rotation"] for item in CONTRACT_RAW if item["id"] == text_id))
        assert wrapper["rotation"] == _static([0, 0, tilt]) and wrapper["parent"] is None
        assert wrapper["position"]["value"][:2] == pytest.approx(position, abs=1e-3)
        assert wrapper["anchor"]["value"][:2] == pytest.approx([0, 0], abs=1e-3)
        assert [wrapper["anchor"]["value"][i] + child["anchor"]["value"][i] for i in (0, 1)] == \
               pytest.approx(anchor, abs=1e-3)
        assert child["parent"] == f"{text_id}__rot" and child["position"] == _static([0, 0, 0])
    for text_id in ("title", "message", "action"):
        assert _canvas(dsl, text_id, (0, 0)) == pytest.approx(CANVAS_ORIGIN[text_id], abs=2e-3)
    assert _canvas(dsl, "title", (0, 0)) == pytest.approx(REST["title"], abs=2e-3)
    assert _canvas(dsl, "title", (0, 0)) == pytest.approx(rest_position(specs[0]), abs=2e-3)

    # The model's own rotate / scale on the text now pivots on the bbox centre, tilt included.
    for spec in specs:
        layers[spec["id"]]["rotation"] = _static([0, 0, 20])
        layers[spec["id"]]["scale"] = _static([1.3, 1.3, 1])
        assert _canvas(dsl, spec["id"], _centre_local(spec)) == pytest.approx(_centre(spec), abs=2e-3)


def test_zero_anchor_rotated_text_wrapper_is_unchanged():
    """A zero-anchor text wrapper is as before the change (the numbers of test_text_origin_contract)."""
    specs = parse_text_layers(CONTRACT_RAW)
    dsl = _dsl(*(_text_layer(spec, z=z) for z, spec in enumerate(specs, start=3)))
    assert convert_text_anchors(dsl, specs) == []
    apply_rotations(dsl, (), specs)
    for text_id, (position, anchor) in WRAPPER.items():
        wrapper = _by_id(dsl)[f"{text_id}__rot"]
        assert tuple(wrapper["position"]["value"][:2]) == position and tuple(wrapper["anchor"]["value"][:2]) == anchor


# --- (e) prompts -------------------------------------------------------------------

def test_pivot_rule_is_in_every_generation_prompt(tmp_path):
    registry = particle_case._deps(tmp_path, particle_case._StubLLM([])).prompts
    specs = parse_text_layers([CONTRACT_RAW[0]])
    shared = dict(layer_urls=["https://x.invalid/bg.png"], canvas_size=(960, 540))

    system, user = registry.build(PipelineName.WITH_LAYER_URLS, "标题绕中心旋转", **shared, text_layers=specs)
    assert SYSTEM_RULE in system and TEXT_PIVOT_RULE in user
    assert "anchor 默认 [0,0,0]，表示对齐点×基线原点" in user
    assert "原位展示时 = 给出的 position + anchor" in user and "工程会自动换算到基线原点，不要自己换算" in user
    system, user = registry.build(PipelineName.WITH_PARTICLE_EFFECTS, "标题绕中心旋转", **shared, text_layers=specs,
                                  particle_effects=particle_case._particle_effects())
    assert SYSTEM_RULE in system and TEXT_PIVOT_RULE in user
    system, _ = registry.build(PipelineName.TEXT_ONLY, "标题绕中心旋转", canvas_size=(960, 540))
    assert SYSTEM_RULE in system and "工程会自动换算到基线原点，不要自己换算" in system
    # Without text_layers the user message has no text asset block.
    assert TEXT_PIVOT_RULE not in registry.build(PipelineName.WITH_LAYER_URLS, "标题绕中心旋转", **shared)[1]


# --- (f) pipelines -----------------------------------------------------------------


