"""Defects found in a code review of the layer-order and drawing-cleanup code: each reproduced, then fixed."""

from __future__ import annotations

import copy

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.pipelines.edit_dsl import _reinsert_swapped_base_svgs, _restore_assets_from_base
from kiwibeat.pipelines.edit_layers import _redraws_svg
from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.llm_svg_guard import (
    OversizedTextError, base_svg_assets, canonical_solid_rect, check_text_sizes, clean_model_drawings,
)
from kiwibeat.core.validators.source_layer_order import (
    LayerOrderError, bound_source_rows, dissolve_static_groups, restore_source_layer_order,
    separate_text_ref_ids, validate_source_layer_order,
)

from .test_no_llm_svg import _RECT, _SVG_BLUE, _SVG_URI, _edit_base, _rect_layer, _rows, _svg, _text
from .test_no_llm_svg import _ids as _tree_ids
from .test_order_keeping_fixes import _converter_order, _flow, _sources, _src
from .test_preserve_layer_order import _deco, _group, _image, _static


def _flip(lid="flip", z=9):
    """An unrelated decoration turned over on Y: a 3D layer somewhere in the scene."""
    layer = _deco(lid, z)
    layer["rotation"] = _static([0, 180, 0])
    return layer


# --- source layer order: group z repair and its message


def test_a_3d_layer_elsewhere_does_not_stop_a_group_repair():
    """Before: any 3D layer anywhere stopped every group's z repair."""
    dsl = {"layers": [_group("g", 0, [_src(1), _src(2)]), _src(0, 0), _flip()]}
    changes = _flow(dsl, 3)
    assert [(c["group_id"], c["after_z"]) for c in changes] == [("g", 2)]
    assert _sources(dsl) == ["S2", "S1", "S0"]


def test_a_source_parent_is_named_instead_of_the_contiguity_hint():
    parent = _src(1)
    child = _src(0)
    child["parent"] = "S1"
    parent["children"] = [child]
    dsl = {"meta": {"duration": 2, "fps": 30, "width": 400, "height": 400}, "layers": [parent]}
    reports = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(2)])
    with pytest.raises(LayerOrderError) as caught:     # a child paints in front of its parent
        validate_source_layer_order(dsl, reports, source_layout=False)
    message = caught.value.model_feedback
    assert "只有 source_z 连续" not in message
    assert "传入图层 S1(source_z=1) 是 S0(source_z=0) 的上级图层，子层总画在父层前面" in message


def test_tied_anchors_still_get_the_free_layer_between_them():
    """Before: the group was left tied with S0 (3D scene) and the slot was skipped silently."""
    dsl = {"layers": [_src(0, -1), _deco("T", -0.5), _group("g", 0, [_src(1, 0)]), _flip()]}
    _flow(dsl, 2)
    order = _converter_order(dsl["layers"])
    assert order.index("S1") < order.index("T") < order.index("S0")


def test_recheck_rows_carry_ranks_for_the_message():
    """Before: the post-loop recheck rows had no rank and the message crashed (TypeError)."""
    dsl = {"layers": [_group("pair", 5, [_src(0), _src(2)]), _src(1)]}
    rows = bound_source_rows(dsl, [LayerSplitResult(url=f"u{i}") for i in range(3)])
    with pytest.raises(LayerOrderError) as caught:
        validate_source_layer_order(dsl, rows, source_layout=False)
    assert "编组 pair 含 S0(source_z=0)、S2(source_z=2)" in caught.value.model_feedback


# --- data-URL drawings in an edit base


def _glow_base(**extra):
    base = _edit_base()
    base["layers"][1].update(extra)
    return base


def _uri_layer(lid, uri, z):
    layer = _svg(lid, z)
    layer["asset"] = {"url": uri, "format": "", "prompt": ""}
    return layer


def test_data_url_drawings_are_told_apart():
    uri_a, uri_b = _SVG_URI, _SVG_URI.replace("%3E%3C%2Fsvg", "%20%3E%3C%2Fsvg")
    base = {"meta": {"duration": 2}, "layers": [_uri_layer("glow_a", uri_a, 1), _uri_layer("glow_b", uri_b, 2)]}
    edited = {"meta": {"duration": 2}, "layers": [copy.deepcopy(base["layers"][0])]}
    warnings = [{"code": "svg_layers_removed", "layers": [{"layer_id": "moon", "action": "removed"}]}]
    rows = _reinsert_swapped_base_svgs(edited, base, warnings, {"moon": (None, (50, 50))})
    assert _rows(rows) == [("glow_b", "reinserted")] and _tree_ids(edited["layers"]) == ["glow_a", "glow_b"]


def test_a_renamed_data_url_base_drawing_is_base_content():
    base = {"layers": [_uri_layer("glow", _SVG_URI, 1)]}
    renamed = _uri_layer("glow_2", _SVG_URI, 1)
    dsl = {"layers": [renamed]}
    assert clean_model_drawings(dsl, base_svg_assets=base_svg_assets(base)) == ([], [])
    assert _tree_ids(dsl["layers"]) == ["glow_2"]


# --- solid-rectangle drawings


def test_canonical_rect_is_written_in_the_layer_size():
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100' width='750' height='1334'>"
           "<rect width='100' height='100' fill='#FFFFFF'/></svg>")
    assert canonical_solid_rect(svg, width=750, height=1334) == (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 750 1334' width='750' height='1334'>"
        "<rect width='750' height='1334' fill='#FFFFFF'/></svg>")
    half = "<svg viewBox='0 0 100 100'><rect x='50' width='50' height='100' fill='#000'/></svg>"
    assert "<rect x='200' y='0' width='200' height='300' fill='#000000'/>" in canonical_solid_rect(
        half, width=400, height=300)
    assert "viewBox='0 0 100 100'" in canonical_solid_rect(half)      # no layer size: the parsed box


def test_a_small_solid_rect_is_a_drawing():
    """A quarter of the canvas area at least; a button plate or a confetti square goes."""
    canvas = {"width": 400, "height": 300}                            # quarter: 30000 px²
    plate = _rect_layer("plate", 3)
    plate.update(width=150, height=100)
    full = _rect_layer("flash", 4)
    dsl = {"meta": canvas, "layers": [plate, full]}
    rows, _ = clean_model_drawings(dsl)
    assert _rows(rows) == [("plate", "removed")] and _tree_ids(dsl["layers"]) == ["flash"]
    assert dsl["layers"][0]["asset"]["svg"] == _RECT


# --- drawings referred to only by removed drawings


def test_a_drawing_named_only_by_removed_drawings_goes_too():
    outer = _svg("halo_outer", 1)
    inner = _svg("halo_inner", 2, parent="halo_outer")
    dsl = {"layers": [outer, inner, _text("title")]}
    rows, _ = clean_model_drawings(dsl)
    assert _rows(rows) == [("halo_outer", "removed"), ("halo_inner", "removed")]
    assert _tree_ids(dsl["layers"]) == ["title"]


def test_a_drawing_a_kept_layer_names_stays_a_group():
    frame = _svg("frame", 1)
    inner = _svg("inner", 2, parent="frame")
    caption = _text("caption")
    caption["parent"] = "frame"
    dsl = {"layers": [frame, inner, caption]}
    rows, _ = clean_model_drawings(dsl)
    assert _rows(rows) == [("frame", "grouped"), ("inner", "removed")]
    assert _tree_ids(dsl["layers"]) == ["frame", "caption"] and frame["type"] == "null"


# --- oversized text glyphs


@pytest.mark.parametrize("scale", [
    [10, 10, 1],                                                                     # bare list
    {"a": True, "animation": [{"start": 0, "end": 1, "from": [1, 1, 1], "to": [10, 10, 1]}]},   # legacy alias
    {"animation": [{"t": [0, 1], "start": [1, 1, 1], "end": [10, 10, 1]}]},          # no "a"
])
def test_glyph_size_reads_scale_before_normalisation(scale):
    block = _text("block", content="█", size=30)
    block["scale"] = scale
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [block]}     # limit 75 px; 30 x 10 = 300
    _, rows = clean_model_drawings(dsl)
    assert _rows(rows) == [("block", "removed")]


def test_a_second_copy_of_a_caller_text_is_the_models():
    specs = [{"id": "star", "content": "★"}]
    caller = _text("star", content="★", size=24)
    backdrop = _text("bg_star", content="★", size=3000)
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [caller, copy.deepcopy(backdrop)]}
    with pytest.raises(OversizedTextError, match="bg_star"):
        check_text_sizes(dsl, text_specs=specs)
    _, rows = clean_model_drawings(dsl, text_specs=specs)
    assert _rows(rows) == [("bg_star", "removed")] and _tree_ids(dsl["layers"]) == ["star"]
    by_content = [{"id": "txt_9", "content": "★"}]                       # matched by content: one layer
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [_text("a", content="★", size=3000),
                                                             _text("b", content="★", size=3000)]}
    with pytest.raises(OversizedTextError, match="text layer b ") as caught:
        check_text_sizes(dsl, text_specs=by_content)
    assert "文字图层 b" in caught.value.model_feedback


# --- source order check and text/image ref ids


def test_ming_compares_layer_ids_not_refs():
    # A text t next to an image text_t: ids are compared, so they never mix up.
    dsl = {"layers": [_image("text_t", "u1", [0, 0, 10, 10], 0), _deco("t", 1), _image("bg", "u0", [0, 0, 10, 10], 2)]}
    with pytest.raises(ValidationError) as caught:
        validate_source_layer_order(dsl, [{"layer_id": "bg"}, {"layer_id": "text_t"}])
    assert type(caught.value) is ValidationError and "Ming 源层序校验失败" in caught.value.model_feedback
    dsl["layers"].reverse()      # bottom to top: bg, t, text_t
    dsl["layers"][0]["position"]["value"][2], dsl["layers"][2]["position"]["value"][2] = 0, 2
    validate_source_layer_order(dsl, [{"layer_id": "bg"}, {"layer_id": "text_t"}])


def test_an_image_sharing_a_text_ref_is_renamed():
    image = _image("text_title", "u0", [0, 0, 10, 10], 0)
    title = _deco("title", 3)
    label = _deco("label", 4)
    label["parent"] = "text_title"
    dsl = {"layers": [image, title, label]}
    assert separate_text_ref_ids(dsl) == [{"from": "text_title", "to": "text_title_img"}]
    assert image["id"] == "text_title_img" and label["parent"] == "text_title_img" and title["id"] == "title"


# --- base drawings without an asset source


def test_a_base_drawing_without_a_source_is_read_like_svg_layer_ids():
    """Ban on: restored and reported (before: put back silently). Such a base
    still fails validate_svg_assets later (asset.source must be llm_svg)."""
    base = _edit_base()
    del base["layers"][1]["asset"]["source"]
    edited = copy.deepcopy(base)
    edited["layers"][1]["asset"]["svg"] = _SVG_BLUE
    assert _redraws_svg(copy.deepcopy(base["layers"][1]), copy.deepcopy(edited["layers"][1]))     # edit_layers
    rows = _restore_assets_from_base(edited, base, [], allow_redraw=False)
    assert _rows(rows) == [("glow", "restored")] and edited["layers"][1]["asset"] == base["layers"][1]["asset"]
    rollback = copy.deepcopy(base)
    rollback["layers"][1]["asset"]["svg"] = _SVG_BLUE
    assert _restore_assets_from_base(rollback, base, [], allow_redraw=True) == []      # as before
    assert rollback["layers"][1]["asset"] == base["layers"][1]["asset"]


# --- dissolving pure container groups


@pytest.mark.parametrize("change", ["scale", "rotation", "clip", "time_range", "flat_child", "named_elsewhere"])
def test_only_a_pure_container_is_dissolved(change):
    dsl = {"layers": [_group("pair", 5, [_src(0), _src(2)]), _src(1)]}
    pair = dsl["layers"][0]
    if change == "scale":
        pair["scale"] = _static([1.2, 1.2, 1])
    elif change == "rotation":
        pair["rotation"] = _static([0, 0, 10])
    elif change == "clip":
        pair["clip"] = True
    elif change == "time_range":
        pair["time_range"] = [0, 1]
    elif change == "flat_child":
        pair["children"][0]["parent"] = "S1"
    else:
        dsl["layers"][1]["parent"] = "pair"
    reports = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(3)])
    assert dissolve_static_groups(dsl, reports) == [] and dsl["layers"][0]["id"] == "pair"


def test_a_nested_container_hands_its_children_to_its_parent():
    inner = _group("pair", 0, [_src(0), _src(2)])
    inner["position"] = _static([5, 7, 0])
    outer = _group("outer", 0, [inner, _src(1)])
    dsl = {"layers": [outer]}
    reports = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(3)])
    assert dissolve_static_groups(dsl, reports) == [{"group_id": "pair", "member_count": 2}]
    assert [child["id"] for child in outer["children"]] == ["S0", "S2", "S1"]
    assert {child["parent"] for child in outer["children"]} == {"outer"}
    assert outer["children"][0]["position"]["value"][:2] == [5, 7]
