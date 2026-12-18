"""Caller-supplied initial rotation: request parsing, null wrapper rewrite, conversion."""

import copy

import pytest

from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.layer_rotation import (
    apply_layer_rotations,
    apply_rotations,
    clamp_rotated_layers,
    parse_layer_rotations,
    rotated_bounds,
)

URL = "https://example.invalid/button.png"


def _static(value):
    return {"a": False, "value": value}


def _curve(t, start, end):
    return {"t": list(t), "start": list(start), "end": list(end), "easing": [0.4, 0, 0.6, 1]}


def _image(lid="button", *, url=URL, pos=(100, 200, 3), anchor=(0, 0, 0), parent=None, **props):
    layer = {
        "id": lid, "name": "按钮", "type": "layer", "width": 240, "height": 80,
        "description": {"self": "红色按钮", "composite": "红色按钮，呼吸缩放"},
        "parent": parent, "time_range": [0, 2],
        "asset": {"url": url, "source": "user", "prompt": ""},
        "position": _static(list(pos)), "anchor": _static(list(anchor)),
        "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1),
        "children": [],
    }
    layer.update(props)
    return layer


def _dsl(*layers):
    return {"meta": {"name": "t", "width": 1080, "height": 1080, "duration": 2, "fps": 30, "loop": True},
            "layers": list(layers)}


def _meta(url=URL, bbox=(100, 200, 240, 80), rotation=32.5):
    return LayerSplitResult(url=url, bbox=bbox, extra={"rotation": rotation} if rotation else {})


# --- request field -----------------------------------------------------------

def test_parse_accepts_numbers_vectors_and_nulls_and_pads():
    assert parse_layer_rotations(None, 3) == [0.0, 0.0, 0.0]
    assert parse_layer_rotations([0, 32.5, None], 3) == [0.0, 32.5, 0.0]
    assert parse_layer_rotations([[0, 0, -30]], 2) == [-30.0, 0.0]


@pytest.mark.parametrize("raw, message", [
    ("51", "must be an array"),
    ([1, 2, 3], "more than the 2 of layer_urls"),
    ([[10, 0, 5]], "Z-axis rotation only"),
    ([[0, 0]], "must be a number or"),
    (["abc"], "must be a number or"),
    ([True], "must be a number or"),
])
def test_parse_rejects_bad_values(raw, message):
    with pytest.raises(ValueError, match=message):
        parse_layer_rotations(raw, 2)


def test_rotated_bounds_keeps_centre_and_grows_box():
    box = rotated_bounds([100, 200, 240, 80], 90)
    assert box == [180.0, 120.0, 80.0, 240.0]  # same centre (220, 240), w/h swapped
    assert rotated_bounds([100, 200, 240, 80], 0) == [100.0, 200.0, 240.0, 80.0]


# --- wrapper rewrite ---------------------------------------------------------
#
# Structure after the rewrite (inside-out = order of application):
#   <id>__rot (null): position = model's position + v, anchor = v, rotation = θ fixed
#     └ <id>:         position 0; anchor / scale / rotation / opacity as the model wrote them
# so the model's scale/rotation animations happen in the unit's own axes before the
# tilt, and its position animation moves the tilted result in canvas axes.

def _group(gid="grp", *children, pos=(0, 0, 1), anchor=(0, 0, 0), **props):
    group = {
        "id": gid, "name": "组", "type": "null", "width": 400, "height": 400,
        "description": {"self": "组", "composite": "组"}, "parent": None, "time_range": [0, 2],
        "position": _static(list(pos)), "anchor": _static(list(anchor)), "scale": _static([1, 1, 1]),
        "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": list(children),
    }
    for child in group["children"]:
        child["parent"] = gid
    group.update(props)
    return group


def test_top_level_layer_wrapper_takes_position_and_tilt_only():
    squash = {"a": True, "animation": [_curve([0, 1], [1, 1, 1], [1.1, 0.9, 1]), _curve([1, 2], [1.1, 0.9, 1], [1, 1, 1])]}
    fade = {"a": True, "animation": [_curve([0, 1], [0], [1]), _curve([1, 2], [1], [1])]}
    layer = _image(scale=squash, opacity=fade, anchor=(120, 40, 0), pos=(220, 240, 3))
    dsl = _dsl(layer)
    before = copy.deepcopy(layer)

    report = apply_layer_rotations(dsl, [_meta()])

    assert report == [{"layer_id": "button", "idx": 0, "rotation": 32.5, "parent": None, "wrapped": True,
                       "wrapper_id": "button__rot", "unit_id": "button", "unit_kind": "layer",
                       "content_box": [0, 0, 240, 80], "has_layout": True}]
    wrapper = dsl["layers"][0]
    assert wrapper["type"] == "null" and wrapper["id"] == "button__rot" and wrapper["parent"] is None
    # centre anchor: v = 0, so the wrapper sits exactly where the model put the layer
    assert wrapper["position"] == _static([220, 240, 3]) and wrapper["anchor"] == _static([0, 0, 0])
    assert wrapper["rotation"] == _static([0, 0, 32.5]) and wrapper["scale"] == _static([1, 1, 1])
    assert wrapper["opacity"] == _static(1) and wrapper["time_range"] == [0, 2]
    # the model's squash, fade, anchor and (zero) rotation stay on the image, inside the tilt
    child = wrapper["children"][0]
    assert child is layer and child["parent"] == "button__rot" and child["asset"]["url"] == URL
    assert child["position"] == _static([0, 0, 0])
    for key in ("scale", "opacity", "anchor", "rotation", "time_range", "width", "height"):
        assert child[key] == before[key]
    validate_animation_schema(dsl)


def test_top_left_anchor_pivots_about_the_image_centre():
    dsl = _dsl(_image(pos=(100, 200, 3)))   # anchor [0,0,0], 240x80 -> centre offset v = (120, 40)
    apply_layer_rotations(dsl, [_meta()])
    wrapper = dsl["layers"][0]
    assert wrapper["position"] == _static([220, 240, 3]) and wrapper["anchor"] == _static([120, 40, 0])
    assert wrapper["children"][0]["position"] == _static([0, 0, 0])
    assert wrapper["children"][0]["anchor"] == _static([0, 0, 0])


def test_animated_position_moves_to_wrapper_with_every_keyframe_shifted():
    slide = {"a": True, "animation": [_curve([0, 1], [100, -300, 3], [100, 200, 3]), _curve([1, 2], [100, 200, 3], [100, 200, 3])]}
    dsl = _dsl(_image(position=slide))
    apply_layer_rotations(dsl, [_meta()])
    curves = dsl["layers"][0]["position"]["animation"]
    assert [c["start"][:2] for c in curves] == [[220, -260], [220, 240]]
    assert [c["end"][:2] for c in curves] == [[220, 240], [220, 240]]
    assert curves[0]["start"][2] == 3   # stacking z kept


def test_mixed_group_keeps_wrapper_between_group_and_image():
    group = _group("grp", _image("other", url="https://example.invalid/other.png", pos=(0, 0, 0)),
                   _image(pos=(10, 20, 1)),
                   position={"a": True, "animation": [_curve([0, 2], [0, 0, 1], [0, -20, 1])]})
    dsl = _dsl(group)
    before = copy.deepcopy(group)

    report = apply_layer_rotations(dsl, [_meta(url="https://example.invalid/other.png", rotation=0), _meta()])

    assert [row["unit_kind"] for row in report] == ["layer"]   # 'other' is not rotated: no group unit
    assert dsl["layers"][0] is group
    for key in ("position", "anchor", "scale", "rotation", "opacity", "parent"):
        assert group[key] == before[key]
    assert [c["id"] for c in group["children"]] == ["other", "button__rot"]  # order kept
    wrapper = group["children"][1]
    assert wrapper["parent"] == "grp" and wrapper["position"] == _static([130, 60, 1])
    assert wrapper["children"][0]["id"] == "button" and wrapper["children"][0]["parent"] == "button__rot"
    assert group["children"][0] == before["children"][0]
    validate_animation_schema(dsl)


def test_group_of_same_angle_layers_is_tilted_as_one_unit():
    """The model's squash lives on its own button group: the tilt goes outside it."""
    squash = {"a": True, "animation": [_curve([0, 0.2], [1, 1, 1], [1.08, 0.92, 1]), _curve([0.2, 2], [1.08, 0.92, 1], [1, 1, 1])]}
    # A 300x100 background at (350, 450) with a 200x60 label centred on it; the group's
    # anchor is the background centre (150, 50) and its position that centre on the canvas.
    bg = _image("button_bg", url="https://example.invalid/bg.png", pos=(0, 0, 0), width=300, height=100)
    text = _image("button_text", url="https://example.invalid/text.png", pos=(50, 20, 1), width=200, height=60)
    group = _group("button_group", bg, text, pos=(500, 500, 3), anchor=(150, 50, 0), scale=squash)
    dsl = _dsl(group)
    metas = [LayerSplitResult(url=bg["asset"]["url"], bbox=(350, 450, 300, 100), extra={"rotation": 32.5}),
             LayerSplitResult(url=text["asset"]["url"], bbox=(400, 470, 200, 60), extra={"rotation": 32.5})]

    report = apply_layer_rotations(dsl, metas)

    assert {(r["layer_id"], r["unit_id"], r["unit_kind"], r["wrapper_id"]) for r in report} == {
        ("button_bg", "button_group", "group", "button_group__rot"), ("button_text", "button_group", "group", "button_group__rot")}
    wrapper = dsl["layers"][0]
    assert wrapper["id"] == "button_group__rot" and wrapper["rotation"] == _static([0, 0, 32.5])
    # union box of the two images = [0,0,300,100]; its centre is the group anchor, so v = 0
    assert wrapper["position"] == _static([500, 500, 3]) and wrapper["anchor"] == _static([0, 0, 0])
    assert report[0]["content_box"] == [0, 0, 300, 100]
    assert wrapper["children"] == [group] and group["parent"] == "button_group__rot"
    assert group["position"] == _static([0, 0, 0]) and group["scale"] == squash   # squash stays inside the tilt
    assert group["anchor"] == _static([150, 50, 0])
    # both images untouched: no own rotation, centres coincide with the group centre so no shift
    for child in group["children"]:
        assert child["rotation"] == _static([0, 0, 0]) and "shift" not in [k for r in report for k in r if r["layer_id"] == child["id"]]
    assert bg["position"] == _static([0, 0, 0]) and text["position"] == _static([50, 20, 1])
    validate_animation_schema(dsl)
    assert all(r["reason"] == "already_wrapped" for r in apply_layer_rotations(dsl, metas))


def test_group_unit_pre_rotates_off_centre_leaves_back_into_place():
    icon = _image("icon", url="https://example.invalid/icon.png", pos=(10, 30, 2), width=40, height=40)
    bg = _image("button_bg", url="https://example.invalid/bg.png", pos=(0, 0, 0), width=300, height=100)
    group = _group("button_group", bg, icon, pos=(500, 500, 3), anchor=(150, 50, 0),
                   scale={"a": True, "animation": [_curve([0, 2], [1, 1, 1], [1.1, 0.9, 1])]})
    dsl = _dsl(group)
    metas = [LayerSplitResult(url=bg["asset"]["url"], bbox=(350, 450, 300, 100), extra={"rotation": 32.5}),
             LayerSplitResult(url=icon["asset"]["url"], bbox=(360, 480, 40, 40), extra={"rotation": 32.5})]

    report = {r["layer_id"]: r for r in apply_layer_rotations(dsl, metas)}

    # icon centre (30, 50) is 120 left of the group centre (150, 50): rotate that vector by -θ
    import math
    lx, rad = -120, math.radians(-32.5)
    expected = [lx * math.cos(rad) - lx, lx * math.sin(rad)]   # about (18.79, 64.48)
    assert report["icon"]["shift"] == pytest.approx(expected, abs=1e-3)
    assert "shift" not in report["button_bg"]
    assert icon["position"]["value"][:2] == pytest.approx([10 + expected[0], 30 + expected[1]], abs=1e-3)
    # after the wrapper tilts the group by +θ about its centre the icon centre is back at (30, 50)
    cx, cy = icon["position"]["value"][0] + 20 - 150, icon["position"]["value"][1] + 20 - 50
    fwd = math.radians(32.5)
    assert (cx * math.cos(fwd) - cy * math.sin(fwd), cx * math.sin(fwd) + cy * math.cos(fwd)) == pytest.approx((-120, 0), abs=1e-3)


def test_unit_stops_below_a_transformed_intermediate_null():
    inner = _group("inner", _image(pos=(10, 20, 0)), pos=(50, 50, 0),
                   scale={"a": True, "animation": [_curve([0, 2], [1, 1, 1], [1.2, 1.2, 1])]})
    outer = _group("outer", inner, pos=(100, 100, 1), scale={"a": True, "animation": [_curve([0, 2], [1, 1, 1], [0.8, 0.8, 1])]})
    dsl = _dsl(outer)
    [row] = apply_layer_rotations(dsl, [_meta()])
    assert row["unit_id"] == "inner" and row["unit_kind"] == "group"   # inner animates: it is the unit; outer is above a non-plain node
    assert outer["children"][0]["id"] == "inner__rot" and outer["children"][0]["children"][0] is inner


def test_duplicate_url_slots_pair_by_start_bbox():
    a = _image("a", pos=(100, 200, 1))
    b = _image("b", pos=(700, 200, 2))
    dsl = _dsl(b, a)  # document order differs from slot order
    metas = [_meta(bbox=(100, 200, 240, 80), rotation=15), _meta(bbox=(700, 200, 240, 80), rotation=-15)]

    report = {row["layer_id"]: row for row in apply_layer_rotations(dsl, metas)}

    assert report["a"]["idx"] == 0 and report["a"]["rotation"] == 15
    assert report["b"]["idx"] == 1 and report["b"]["rotation"] == -15
    assert dsl["layers"][0]["rotation"] == _static([0, 0, -15]) and dsl["layers"][0]["children"][0]["id"] == "b"
    assert dsl["layers"][1]["rotation"] == _static([0, 0, 15]) and dsl["layers"][1]["children"][0]["id"] == "a"


def test_zero_rotation_is_a_noop_and_rewrite_is_idempotent():
    dsl = _dsl(_image())
    before = copy.deepcopy(dsl)
    assert apply_layer_rotations(dsl, [_meta(rotation=0)]) == []
    assert dsl == before

    apply_layer_rotations(dsl, [_meta()])
    after_first = copy.deepcopy(dsl)
    report = apply_layer_rotations(dsl, [_meta()])
    assert dsl == after_first
    assert report[0]["wrapped"] is False and report[0]["reason"] == "already_wrapped"


def test_layer_without_size_is_reported_not_rewritten():
    layer = _image()
    del layer["width"]
    dsl = _dsl(layer)
    report = apply_layer_rotations(dsl, [_meta()])
    assert report[0]["wrapped"] is False and report[0]["reason"] == "missing_size"
    assert dsl["layers"][0] is layer


def _labelled_button(nested=False):
    from kiwibeat.core.validators.text_blocks import normalize_text_blocks
    from kiwibeat.core.validators.text_layers import parse_text_layers
    [spec] = parse_text_layers([{"id": "label", "content": "示例按钮", "bbox": [60, 20, 120, 40],
                                 "font_family": "F", "font_size": 32, "color": "#FFFFFF", "rotation": 32.5}])
    px, py = spec["position"]
    text = {"id": "label", "name": "label", "type": "text", "width": 120, "height": 40,
            "description": {"self": "x", "composite": "x"}, "parent": None, "time_range": [0, 2],
            "content": "示例按钮", "font": "F", "size": 32, "color": "#FFFFFF", "align": "left", "letter_spacing": 0,
            "position": _static([px, py, 1]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
            "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": []}
    group = _group("btn", _image(pos=(0, 0, 0)), text, pos=(300, 300, 2),
                   scale={"a": True, "animation": [_curve([0, 2], [1, 1, 1], [1.05, 1.05, 1])]})
    dsl = _dsl(group)
    if nested:   # the shape pipelines validate and rotate: style inside the text block
        normalize_text_blocks(dsl)
    return dsl, spec, text


@pytest.mark.parametrize("nested", [False, True])
def test_image_and_text_with_one_angle_share_a_group_unit(nested):
    dsl, spec, text = _labelled_button(nested)

    report = apply_rotations(dsl, [_meta()], [spec])

    assert {r["layer_id"] for r in report} == {"button", "label"} and {r["unit_id"] for r in report} == {"btn"}
    assert dsl["layers"][0]["id"] == "btn__rot" and dsl["layers"][0]["rotation"] == _static([0, 0, 32.5])
    assert text["rotation"] == _static([0, 0, 0])   # the text keeps its own fields; the tilt is on the wrapper


def test_nested_text_block_rotates_exactly_like_the_flat_shape():
    from kiwibeat.core.validators.text_blocks import normalize_text_blocks
    flat, spec, _ = _labelled_button()
    nested, _, _ = _labelled_button(nested=True)
    assert apply_rotations(nested, [_meta()], [spec]) == apply_rotations(flat, [_meta()], [spec])
    normalize_text_blocks(flat)
    assert nested == flat


# --- downstream --------------------------------------------------------------


def test_prompt_mentions_rotation_and_footprint_but_keeps_start_bbox():
    meta = _meta()
    meta.extra["rotated_bbox"] = rotated_bounds(meta.bbox, 32.5)
    text = PromptRegistry._build_user_with_layers("按钮呼吸", [URL], [meta], False, (1080, 1080))
    assert "start_bbox=[100, 200, 240, 80]" in text
    assert "rotation=32.5" in text and "rotated_footprint=" in text
    assert "不要把这个初始角度写进 DSL" in text


# --- no start_bbox: keep the rotated footprint inside the canvas ----------------

def _no_bbox_meta(rotation=90.0):
    return LayerSplitResult(url=URL, bbox=None, extra={"rotation": rotation, "image_width": 240, "image_height": 80})


def test_clamp_moves_model_placed_rotated_layer_inside_canvas():
    # 240x80 image at the bottom-left corner; rotated 90° it becomes 80x240 and pokes 80px below the canvas.
    dsl = _dsl(_image(pos=(0, 1000, 3)))
    metas = [_no_bbox_meta(90.0)]
    report = apply_layer_rotations(dsl, metas)
    assert report[0]["has_layout"] is False

    clamp = clamp_rotated_layers(dsl, metas, report)

    assert clamp == [{"layer_id": "button", "unit_id": "button", "wrapper_id": "button__rot", "shifted": True,
                      "shift": [0.0, -80.0], "footprint": [80.0, 920.0, 80.0, 240.0]}]
    wrapper = dsl["layers"][0]
    assert wrapper["position"] == _static([120.0, 960.0, 3]) and wrapper["anchor"] == _static([120, 40, 0])
    validate_animation_schema(dsl)
    assert clamp_rotated_layers(dsl, metas, report) == []   # already inside: nothing to do


def test_clamp_shifts_every_keyframe_of_an_animated_position():
    # Slides in from above, then holds at the bottom edge for most of the clip.
    dsl = _dsl(_image(position={"a": True, "animation": [
        _curve((0, 0.4), (500, -300, 3), (500, 1040, 3)), _curve((0.4, 2), (500, 1040, 3), (500, 1040, 3))]}))
    metas = [_no_bbox_meta(90.0)]
    report = apply_layer_rotations(dsl, metas)

    [row] = clamp_rotated_layers(dsl, metas, report)

    assert row["shifted"] and row["shift"] == [0.0, -120.0]   # hold footprint bottom = 1040+80+80 = 1200
    curves = dsl["layers"][0]["position"]["animation"]
    assert [c["start"][1] for c in curves] == [-380.0, 960.0] and [c["end"][1] for c in curves] == [960.0, 960.0]


def test_clamp_respects_caller_layout_and_groups():
    # With start_bbox the layer is left alone even though it overflows.
    dsl = _dsl(_image(pos=(0, 1000, 3)))
    metas = [_meta(bbox=(0, 1000, 240, 80), rotation=90.0)]
    report = apply_layer_rotations(dsl, metas)
    assert clamp_rotated_layers(dsl, metas, report) == []
    assert dsl["layers"][0]["position"] == _static([120, 1040, 3])

    # A plain group holding only this layer becomes the unit; the wrapper outside it is what moves.
    group = _group("g", _image(pos=(200, 200, 0)), pos=(800, 800, 1))
    dsl = _dsl(group)
    metas = [_no_bbox_meta(90.0)]
    report = apply_layer_rotations(dsl, metas)
    assert report[0]["unit_id"] == "g"
    [row] = clamp_rotated_layers(dsl, metas, report)
    # canvas box = (1000, 1000, 240, 80) -> rotated 90° = (1080, 920, 80, 240): 80px right, 80px below
    assert row["shift"] == [-80.0, -80.0]
    wrapper = dsl["layers"][0]
    assert wrapper["position"] == _static([1040.0, 960.0, 1]) and group["position"] == _static([0, 0, 0])
    assert group["children"][0]["position"] == _static([200, 200, 0])

    # A unit that is scaled at rest cannot be assessed: reported, not moved.
    group["scale"] = _static([1.5, 1.5, 1])
    [row] = clamp_rotated_layers(dsl, metas, report)
    assert row["shifted"] is False and row["reason"] == "unit_transformed_at_rest"


def test_clamp_leaves_footprints_larger_than_the_canvas():
    dsl = {"meta": {"name": "t", "width": 200, "height": 200, "duration": 2, "fps": 30, "loop": True},
           "layers": [_image(pos=(0, 0, 3))]}
    metas = [_no_bbox_meta(45.0)]
    report = apply_layer_rotations(dsl, metas)
    [row] = clamp_rotated_layers(dsl, metas, report)
    assert row["reason"] == "larger_than_canvas" and row["footprint"][2] > 200


def test_prompt_lists_rotated_size_without_start_bbox():
    meta = _no_bbox_meta(32.5)
    meta.extra["rotated_size"] = rotated_bounds([0, 0, 240, 80], 32.5)[2:]
    text = PromptRegistry._build_user_with_layers("按钮抖动", [URL], [meta], False, (1080, 1080))
    # 240 cos 32.5 + 80 sin 32.5 = 245.40, 240 sin 32.5 + 80 cos 32.5 = 196.42
    assert ", rotation=32.5 (顺时针度数，服务端后处理施加，不要写进 DSL), rotated_size=[245.4, 196.42] (斜放后的占位宽高), image_size=240x80" in text
    assert "按这个占位宽高安排静止位置" in text
