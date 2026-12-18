from __future__ import annotations

import copy

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.source_layout import restore_source_anchor_positions


def _fixture():
    layer = {
        "id": "image", "name": "source", "type": "layer", "parent": None, "children": [],
        "width": 160, "height": 80, "time_range": [0, 4],
        "asset": {"source": "user", "url": "https://example.invalid/asset.png"},
        "description": {"self": "source", "composite": "source"},
        "position": {"a": False, "value": [40, 20, 7]},
        "anchor": {"a": False, "value": [80, 40, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "opacity": {"a": False, "value": 1},
    }
    dsl = {"meta": {"width": 800, "height": 600, "duration": 4, "fps": 30}, "layers": [layer]}
    metas = [LayerSplitResult(url=layer["asset"]["url"], bbox=(40, 20, 160, 80),
                              extra={"canvas_size": [800, 600], "layer_id": "source-id"})]
    return dsl, layer, metas


@pytest.mark.parametrize("anchor", [[80, 70, 0], [-20, 30, 0], [0, 40, 0]])
def test_arbitrary_static_pivot_uses_its_real_offset(anchor):
    dsl, layer, metas = _fixture()
    layer["anchor"]["value"] = anchor
    restore_source_anchor_positions(dsl, metas)
    assert layer["position"]["value"] == [40+anchor[0], 20+anchor[1], 7]
    assert layer["anchor"]["value"] == anchor


def test_entire_position_track_translated_without_changing_motion_or_tangents():
    dsl, layer, metas = _fixture()
    layer["position"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [40, 20, 7], "end": [45, 10, 7],
         "easing": [.42, 0, .58, 1], "in": [1, 2, 0], "out": [3, 4, 0]},
        {"t": [2, 4], "start": [45, 10, 7], "end": [40, 20, 7], "easing": [0, 0, 1, 1]},
    ]}
    layer["scale"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [1, 1, 1], "end": [1.1, 1.1, 1], "easing": [0, 0, 1, 1]},
        {"t": [2, 4], "start": [1.1, 1.1, 1], "end": [1, 1, 1], "easing": [0, 0, 1, 1]},
    ]}
    before = copy.deepcopy(layer)
    validate_animation_schema(dsl)
    assert restore_source_anchor_positions(dsl, metas)[0]["restored"]
    for old, new in zip(before["position"]["animation"], layer["position"]["animation"]):
        for key in ("start", "end"):
            old[key][0] += 80
            old[key][1] += 40
        assert old == new
    before["position"] = copy.deepcopy(layer["position"])
    assert before == layer
    validate_animation_schema(dsl)


@pytest.mark.parametrize("condition", [
    "correct_pair", "zero_anchor", "intentional_offset", "initial_rotation", "initial_scale",
    "hidden_entry", "late_entry", "late_position", "animated_anchor", "parent", "children",
    "changed_dimensions", "changed_canvas", "missing_canvas", "missing_bbox", "invalid_bbox",
    "new_asset", "duplicate_source", "duplicate_output", "z_anchor",
])
def test_ambiguous_or_unrelated_geometry_remains_unchanged(condition):
    dsl, layer, metas = _fixture()
    if condition == "correct_pair":
        layer["position"]["value"] = [120, 60, 7]
    elif condition == "zero_anchor":
        layer["anchor"]["value"] = [0, 0, 0]
    elif condition == "intentional_offset":
        layer["position"]["value"] = [200, 300, 7]
    elif condition == "initial_rotation":
        layer["rotation"]["value"] = [0, 0, -2]
    elif condition == "initial_scale":
        layer["scale"]["value"] = [.8, .8, 1]
    elif condition == "hidden_entry":
        layer["opacity"]["value"] = 0
    elif condition == "late_entry":
        layer["time_range"] = [1, 4]
    elif condition == "late_position":
        layer["position"] = {"a": True, "animation": [{"t": [1, 4], "start": [40, 20, 7],
                                                        "end": [40, 25, 7], "easing": [0, 0, 1, 1]}]}
    elif condition == "animated_anchor":
        layer["anchor"] = {"a": True, "animation": [{"t": [0, 4], "start": [80, 40, 0],
                                                      "end": [80, 30, 0], "easing": [0, 0, 1, 1]}]}
    elif condition == "parent":
        layer["parent"] = "group"
    elif condition == "children":
        child = copy.deepcopy(layer)
        child.update(id="child", asset={"source": "user", "url": "other"})
        layer["children"] = [child]
    elif condition == "changed_dimensions":
        layer["width"] = 200
    elif condition == "changed_canvas":
        dsl["meta"]["width"] = 900
    elif condition == "missing_canvas":
        metas[0].extra.clear()
    elif condition == "missing_bbox":
        metas[0].bbox = None
    elif condition == "invalid_bbox":
        metas[0].bbox = (40, 20, float("nan"), 80)
    elif condition == "new_asset":
        layer["asset"]["source"] = "llm_svg"
    elif condition == "duplicate_source":
        metas.append(copy.deepcopy(metas[0]))
    elif condition == "duplicate_output":
        duplicate = copy.deepcopy(layer)
        duplicate["id"] = "duplicate"
        dsl["layers"].append(duplicate)
    elif condition == "z_anchor":
        layer["anchor"]["value"][2] = 2
    before = copy.deepcopy(dsl)
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    assert dsl == before


def test_nested_child_without_explicit_parent_is_not_treated_as_root():
    dsl, layer, metas = _fixture()
    group = copy.deepcopy(layer)
    group.update(id="group", type="null", children=[layer])
    group.pop("asset")
    dsl["layers"] = [group]
    before = copy.deepcopy(dsl)
    assert restore_source_anchor_positions(dsl, metas)[0]["reason"] == "parented_or_grouped_source"
    assert dsl == before


def test_continuity_error_is_not_hidden_by_translating_positions():
    dsl, layer, metas = _fixture()
    layer["position"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [40, 20, 7], "end": [40, 10, 7], "easing": [0, 0, 1, 1]},
        {"t": [2, 4], "start": [40, 20, 7], "end": [40, 10, 7], "easing": [0, 0, 1, 1]},
    ]}
    restore_source_anchor_positions(dsl, metas)
    with pytest.raises(ValidationError, match="does not equal the previous curve's end") as caught:
        validate_animation_schema(dsl)
    assert "不连续" in caught.value.model_feedback


def _group_fixture():
    dsl, layer, metas = _fixture()
    group = copy.deepcopy(layer)
    group.update(id="wrapper", type="null", children=[layer])
    group.pop("asset")
    layer["parent"] = group["id"]
    layer["anchor"]["value"] = [0, 0, 0]
    layer["position"]["value"] = [0, 0, 7]
    dsl["layers"] = [group]
    return dsl, group, layer, metas


def test_root_group_pivot_mismatch_corrected_without_changing_child_or_motion():
    dsl, group, child, metas = _group_fixture()
    before_child = copy.deepcopy(child)
    group["position"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [40, 20, 7], "end": [40, 30, 7], "easing": [0, 0, 1, 1]},
        {"t": [2, 4], "start": [40, 30, 7], "end": [40, 20, 7], "easing": [0, 0, 1, 1]},
    ]}
    rows = restore_source_anchor_positions(dsl, metas)
    assert [r["layer_id"] for r in rows if r["restored"]] == ["wrapper"]
    assert group["position"]["animation"][0]["start"] == [120, 60, 7]
    assert group["position"]["animation"][0]["end"] == [120, 70, 7]
    assert child == before_child
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    validate_animation_schema(dsl)


def test_group_uses_union_of_multiple_verified_sources():
    dsl, group, first, metas = _group_fixture()
    other = copy.deepcopy(first)
    other.update(id="second", width=80, height=80)
    other["asset"]["url"] = "https://example.invalid/second.png"
    other["position"]["value"] = [160, 0, 8]
    group["children"].append(other)
    group["width"] = 240
    metas.append(LayerSplitResult(url=other["asset"]["url"], bbox=(200, 20, 80, 80),
                                 extra={"canvas_size": [800, 600], "layer_id": "other"}))
    rows = restore_source_anchor_positions(dsl, metas)
    fixed = next(r for r in rows if r["restored"])
    assert fixed["source_bbox"] == [40, 20, 240, 80]
    assert group["position"]["value"] == [120, 60, 7]


def test_flat_parent_references_and_child_pivot_use_local_coordinates():
    dsl, group, child, metas = _group_fixture()
    group["children"] = []
    child["anchor"]["value"] = [80, 40, 0]
    child["position"]["value"] = [80, 40, 7]
    dsl["layers"].append(child)
    before_child = copy.deepcopy(child)
    rows = restore_source_anchor_positions(dsl, metas)
    assert [r["layer_id"] for r in rows if r["restored"]] == ["wrapper"]
    assert group["position"]["value"] == [120, 60, 7]
    assert child == before_child


@pytest.mark.parametrize("problem", ["correct", "child_offset", "rotated", "scaled", "hidden",
                                     "unknown_asset", "wrong_union", "clip", "nested_parent", "anchor_z"])
def test_group_anchor_ambiguity_is_not_guessed(problem):
    dsl, group, child, metas = _group_fixture()
    if problem == "correct":
        group["position"]["value"] = [120, 60, 7]
    elif problem == "child_offset":
        child["position"]["value"][0] = 5
    elif problem == "rotated":
        child["rotation"]["value"][2] = 10
    elif problem == "scaled":
        group["scale"]["value"][0] = .8
    elif problem == "hidden":
        child["opacity"]["value"] = 0
    elif problem == "unknown_asset":
        child["asset"]["url"] = "unknown"
    elif problem == "wrong_union":
        group["width"] += 1
    elif problem == "clip":
        group["clip"] = True
    elif problem == "nested_parent":
        group["parent"] = "unverified"
    elif problem == "anchor_z":
        child["anchor"]["value"][2] = 2
    before = copy.deepcopy(dsl)
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    assert dsl == before


def test_nested_source_only_groups_use_each_own_coordinate_origin():
    dsl, group, child, metas = _group_fixture()
    inner = copy.deepcopy(group)
    inner.update(id="inner", parent="wrapper", children=[child])
    inner["anchor"]["value"] = [20, 10, 0]
    inner["position"]["value"] = [0, 0, 7]
    child["parent"] = "inner"
    child["anchor"]["value"] = [13, 7, 0]
    group["children"] = [inner]
    rows = restore_source_anchor_positions(dsl, metas)
    assert group["position"]["value"] == [120, 60, 7]
    assert inner["position"]["value"] == [20, 10, 7]
    assert child["position"]["value"] == [13, 7, 7]
    assert len(next(r for r in rows if r["restored"])["position_corrections"]) == 3
    validate_animation_schema(dsl)


def test_mixed_unknown_child_offset_prevents_partial_subtree_repair():
    dsl, group, child, metas = _group_fixture()
    child["anchor"]["value"] = [13, 7, 0]
    second = copy.deepcopy(child)
    second.update(id="second")
    second["asset"]["url"] = "https://example.invalid/second.png"
    second["position"]["value"] = [3, 2, 8]
    metas.append(LayerSplitResult(url=second["asset"]["url"], bbox=metas[0].bbox,
                                 extra=copy.deepcopy(metas[0].extra)))
    group["children"].append(second)
    before = copy.deepcopy(dsl)
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    assert dsl == before


def test_child_motion_and_tangents_are_translated_not_replaced():
    dsl, group, child, metas = _group_fixture()
    child["anchor"]["value"] = [13, 7, 0]
    child["position"] = {"a": True, "animation": [
        {"t": [0, 2], "start": [0, 0, 7], "end": [8, 5, 7], "easing": [0, 0, 1, 1], "out": [1, 2, 0]},
        {"t": [2, 4], "start": [8, 5, 7], "end": [0, 0, 7], "easing": [0, 0, 1, 1]},
    ]}
    before = copy.deepcopy(child)
    restore_source_anchor_positions(dsl, metas)
    for curve in before["position"]["animation"]:
        for key in ("start", "end"):
            curve[key][0] += 13
            curve[key][1] += 7
    assert child == before
    validate_animation_schema(dsl)


def _animated(*segments):
    return {"a": True, "animation": [
        {"t": [a, b], "start": start, "end": end, "easing": [0, 0, 1, 1]}
        for a, b, start, end in segments
    ]}


def _assert_translation_only(before, after, delta):
    expected = copy.deepcopy(before)
    prop = expected["position"]
    if not prop["a"]:
        old = before["position"]["value"]
        prop["value"] = [old[0] + delta[0], old[1] + delta[1], old[2]]
    else:
        for old, new in zip(before["position"]["animation"], prop["animation"]):
            for key in ("start", "end"):
                new[key] = [old[key][0] + delta[0], old[key][1] + delta[1], old[key][2]]
    assert after == expected


@pytest.mark.parametrize("entry", ["scale_zero", "scale_overshoot", "fade", "rotation", "swing"])
@pytest.mark.parametrize("paired", [False, True])
def test_static_position_uses_later_neutral_pose_without_changing_entry(entry, paired):
    dsl, layer, metas = _fixture()
    if entry == "scale_zero":
        layer["scale"] = _animated((0, .8, [0, 0, 1], [1, 1, 1]))
    elif entry == "scale_overshoot":
        layer["scale"] = _animated((0, .8, [.2, .2, 1], [1.05, 1.05, 1]),
                                   (.8, 1, [1.05, 1.05, 1], [1, 1, 1]))
    elif entry == "fade":
        layer["opacity"] = _animated((0, 1, [0], [1]))
    elif entry == "rotation":
        layer["rotation"] = _animated((0, 1, [0, 0, -15], [0, 0, 0]))
    else:
        layer["rotation"] = _animated((0, 1.5, [0, 0, -5], [0, 0, 5]),
                                      (1.5, 3, [0, 0, 5], [0, 0, -5]),
                                      (3, 4, [0, 0, -5], [0, 0, 0]))
    if paired:
        layer["position"]["value"] = [120, 60, 7]
    before = copy.deepcopy(layer)
    rows = restore_source_anchor_positions(dsl, metas)
    assert rows[0]["restored"] is not paired
    if paired:
        assert layer == before
    else:
        assert rows[0]["evidence"]["support"] == "constant_position_with_neutral_witness"
        assert 0 < rows[0]["evidence"]["reference_time"] < 4
        _assert_translation_only(before, layer, [80, 40])
    snapshot = copy.deepcopy(dsl)
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    assert snapshot == dsl
    validate_animation_schema(dsl)


def test_asymmetric_rotation_crossing_is_checked_at_its_real_eased_time():
    dsl, layer, metas = _fixture()
    layer["rotation"] = _animated((0, 4, [0, 0, -3], [0, 0, 7]))
    layer["rotation"]["animation"][0]["easing"] = [.42, 0, 1, 1]
    row = restore_source_anchor_positions(dsl, metas)[0]
    assert row["restored"]
    assert 0 < row["evidence"]["reference_time"] < 4
    assert row["evidence"]["reference_time"] != 2


@pytest.mark.parametrize("reference", ["return", "hold", "implicit_hold"])
@pytest.mark.parametrize("paired", [False, True])
def test_offscreen_entry_keeps_motion_with_a_supported_source_reference(reference, paired):
    dsl, layer, metas = _fixture()
    points = [[40, 700, 7], [40, 20, 7], [40, 10, 7]]
    if paired:
        points = [[p[0] + 80, p[1] + 40, p[2]] for p in points]
    entry, base, moved = points
    if reference == "return":
        layer["position"] = _animated((0, 1, entry, base), (1, 2.5, base, moved), (2.5, 4, moved, base))
    elif reference == "hold":
        layer["position"] = _animated((0, 1, entry, base), (1, 3, base, base), (3, 4, base, moved))
    else:
        layer["position"] = _animated((0, 1, entry, base))
    layer["position"]["animation"][0].update({"in": [1, 2, 0], "out": [3, 4, 0]})
    layer["opacity"] = _animated((0, .5, [0], [1]))
    before = copy.deepcopy(layer)
    row = restore_source_anchor_positions(dsl, metas)[0]
    assert row["restored"] is not paired
    if paired:
        assert layer == before
    else:
        assert row["evidence"]["support"] in {"repeated_source_reference", "stationary_source_reference"}
        _assert_translation_only(before, layer, [80, 40])
    assert not any(r["restored"] for r in restore_source_anchor_positions(dsl, metas))
    validate_animation_schema(dsl)


@pytest.mark.parametrize("problem", [
    "final_endpoint_only", "shared_endpoint_only", "spatial_loop_is_not_hold", "position_never_at_reference_pose",
    "both_conventions", "hidden_reference_only", "neutral_only_at_end", "three_d_rotation",
    "three_d_scale", "three_d_position", "three_d_tangent", "clip",
])
def test_later_pose_evidence_does_not_enable_ambiguous_repairs(problem):
    dsl, layer, metas = _fixture()
    if problem == "final_endpoint_only":
        layer["position"] = _animated((0, 4, [40, 700, 7], [40, 20, 7]))
    elif problem == "shared_endpoint_only":
        layer["position"] = _animated((0, 1, [40, 700, 7], [40, 20, 7]),
                                      (1, 4, [40, 20, 7], [40, -200, 7]))
    elif problem == "spatial_loop_is_not_hold":
        layer["position"] = _animated((0, 1, [40, 700, 7], [40, 20, 7]),
                                      (1, 4, [40, 20, 7], [40, 20, 7]))
        layer["position"]["animation"][1]["out"] = [80, 40, 0]
    elif problem == "position_never_at_reference_pose":
        layer["scale"] = _animated((0, 1, [.2, .2, 1], [1, 1, 1]))
        layer["position"] = _animated((0, 1, [40, 20, 7], [41, 21, 7]))
    elif problem == "both_conventions":
        layer["position"] = _animated((0, 1, [40, 20, 7], [120, 60, 7]),
                                      (1, 4, [120, 60, 7], [40, 20, 7]))
    elif problem == "hidden_reference_only":
        layer["opacity"] = _animated((0, 1, [0], [0]), (1, 4, [0], [1]))
        layer["position"] = _animated((0, 1, [40, 20, 7], [40, 20, 7]),
                                      (1, 4, [40, 20, 7], [240, 220, 7]))
    elif problem == "neutral_only_at_end":
        layer["scale"] = _animated((0, 4, [.2, .2, 1], [1, 1, 1]))
    elif problem == "three_d_rotation":
        layer["rotation"] = _animated((0, 1, [0, 0, 0], [20, 0, 0]),
                                      (1, 4, [20, 0, 0], [0, 0, 0]))
    elif problem == "three_d_scale":
        layer["scale"] = _animated((0, 1, [1, 1, 1], [1, 1, 2]), (1, 4, [1, 1, 2], [1, 1, 1]))
    elif problem == "three_d_position":
        layer["position"] = _animated((0, 4, [40, 20, 7], [40, 20, 8]))
    elif problem == "three_d_tangent":
        layer["position"] = _animated((0, 4, [40, 20, 7], [40, 20, 7]))
        layer["position"]["animation"][0]["out"] = [0, 0, 1]
    else:
        layer["clip"] = True
    before = copy.deepcopy(dsl)
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))
    assert dsl == before


@pytest.mark.parametrize("structure", ["nested", "flat"])
def test_nested_entries_repair_local_conventions_atomically(structure):
    dsl, group, child, metas = _group_fixture()
    inner = copy.deepcopy(group)
    inner.update(id="inner", parent=group["id"], children=[child])
    inner["position"]["value"] = [0, 0, 7]
    inner["anchor"]["value"] = [20, 10, 0]
    inner["rotation"] = _animated((0, 1, [0, 0, -8], [0, 0, 0]))
    child["parent"] = inner["id"]
    child["anchor"]["value"] = [13, 7, 0]
    child["scale"] = _animated((0, 1, [.2, .2, 1], [1, 1, 1]))
    group["children"] = [inner]
    group["position"] = _animated((0, 1, [40, 700, 7], [40, 20, 7]),
                                  (1, 2, [40, 20, 7], [40, 10, 7]),
                                  (2, 4, [40, 10, 7], [40, 20, 7]))
    group["opacity"] = _animated((0, .5, [0], [1]))
    if structure == "flat":
        group["children"] = []
        inner["children"] = []
        dsl["layers"].extend([inner, child])
    old = [copy.deepcopy(l) for l in (group, inner, child)]
    rows = restore_source_anchor_positions(dsl, metas)
    changed = next(row for row in rows if row["restored"])
    assert [c["layer_id"] for c in changed["position_corrections"]] == ["wrapper", "inner", "image"]
    for before, after, delta in zip(old, (group, inner, child), ([80, 40], [20, 10], [13, 7])):
        before.pop("children")
        actual = {k: v for k, v in after.items() if k != "children"}
        _assert_translation_only(before, actual, delta)
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))
    validate_animation_schema(dsl)


def _spilling_group_fixture():
    dsl, group, child, metas = _group_fixture()
    decoration = copy.deepcopy(child)
    decoration.update(id="decoration", width=20, height=20)
    decoration["asset"]["url"] = "https://example.invalid/decor.png"
    decoration["position"]["value"] = [10, -10, 8]
    decoration["anchor"]["value"] = [10, 10, 0]
    metas.append(LayerSplitResult(url=decoration["asset"]["url"], bbox=(50, 10, 20, 20),
                                 extra={"canvas_size": [800, 600], "layer_id": "decor"}))
    group["children"].append(decoration)
    return dsl, group, child, decoration, metas


def test_group_frame_can_be_proven_by_an_origin_source_with_spilling_decoration():
    dsl, group, child, decoration, metas = _spilling_group_fixture()
    group["position"] = _animated((0, 1, [40, 700, 7], [40, 20, 7]),
                                  (1, 2, [40, 20, 7], [40, 10, 7]),
                                  (2, 4, [40, 10, 7], [40, 20, 7]))
    before_child = copy.deepcopy(child)
    rows = restore_source_anchor_positions(dsl, metas)
    row = next(row for row in rows if row["restored"])
    assert row["source_bbox"] == [40, 20, 160, 80]
    assert [c["layer_id"] for c in row["position_corrections"]] == ["wrapper", "decoration"]
    assert group["position"]["animation"][0]["end"] == [120, 60, 7]
    assert decoration["position"]["value"] == [20, 0, 8]
    assert child == before_child
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))


@pytest.mark.parametrize("problem", ["child_offset", "moving_frame", "different_frame", "unknown_child"])
def test_invalid_group_frame_or_child_cancels_the_whole_transaction(problem):
    dsl, group, child, decoration, metas = _spilling_group_fixture()
    if problem == "child_offset":
        decoration["position"]["value"][0] += 1
    elif problem == "moving_frame":
        child["position"] = _animated((0, 4, [0, 0, 7], [1, 0, 7]))
    elif problem == "different_frame":
        decoration.update(width=160, height=80)
        decoration["position"]["value"] = [0, 0, 8]
        decoration["anchor"]["value"] = [0, 0, 0]
        metas[-1].bbox = (50, 10, 160, 80)
    else:
        decoration["asset"]["url"] = "https://example.invalid/unverified.png"
    before = copy.deepcopy(dsl)
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))
    assert before == dsl


@pytest.mark.parametrize("problem", ["duplicate_id", "cycle", "conflicting_nesting"])
def test_ambiguous_parent_graph_is_reported_without_mutation(problem):
    dsl, group, child, metas = _group_fixture()
    if problem == "duplicate_id":
        child["id"] = group["id"]
    elif problem == "cycle":
        group["parent"] = child["id"]
    else:
        child["parent"] = "elsewhere"
    before = copy.deepcopy(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert rows == [{"layer_id": None, "restored": False, "reason": "ambiguous_layer_hierarchy"}]
    assert before == dsl


@pytest.mark.parametrize("duplicate", [False, True])
def test_missing_or_duplicate_source_is_reported(duplicate):
    dsl, _, metas = _fixture()
    metas = metas + copy.deepcopy(metas) if duplicate else []
    before = copy.deepcopy(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert rows[0]["reason"] == ("duplicate_source_or_output" if duplicate else "missing_source_metadata")
    assert before == dsl


def test_parent_and_child_reference_geometry_must_be_compatible_at_one_time():
    dsl, group, child, metas = _group_fixture()
    group["scale"] = _animated((0, 1, [.5, .5, 1], [1, 1, 1]),
                                (1, 4, [1, 1, 1], [.5, .5, 1]))
    child["scale"] = _animated((0, 2, [2, 2, 1], [1, 1, 1]))
    child["position"] = _animated((0, 1, [80, 40, 7], [0, 0, 7]))
    before = copy.deepcopy(dsl)
    validate_animation_schema(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[-1]["reason"] == "no_common_source_coordinate_frame"
    assert dsl == before


@pytest.mark.parametrize("counter_transform", ["scale", "rotation"])
def test_correct_world_pose_is_not_destroyed_by_independent_local_witnesses(counter_transform):
    dsl, group, child, metas = _group_fixture()
    child["position"] = _animated((0, 1, [80, 40, 7], [0, 0, 7]))
    if counter_transform == "scale":
        group["scale"] = _animated((0, 1, [.5, .5, 1], [1, 1, 1]))
        child["scale"] = _animated((0, 2, [2, 2, 1], [1, 1, 1]))
    else:
        group["rotation"] = _animated((0, 1, [0, 0, -90], [0, 0, 0]))
        child["rotation"] = _animated((0, 2, [0, 0, 90], [0, 0, 0]))
    # At t=0 the child position cancels the parent pivot, and the two
    # transforms cancel. Moving the parent would break an already correct pose.
    before = copy.deepcopy(dsl)
    validate_animation_schema(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[-1]["reason"] == "source_aligned_pose_would_move"
    assert rows[-1]["evidence"]["reference_time"] == 0
    assert dsl == before


def test_reference_after_composition_end_is_not_visible_evidence():
    dsl, layer, metas = _fixture()
    layer["time_range"] = [0, 5]
    layer["scale"] = _animated((0, 4, [.2, .2, 1], [1, 1, 1]))
    before = copy.deepcopy(dsl)
    validate_animation_schema(dsl)
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))
    assert dsl == before


def test_visible_counter_translation_is_not_repaired():
    dsl, group, child, metas = _group_fixture()
    group["position"] = _animated(
        (0, 2, [40, 20, 7], [200, 100, 7]),
        (2, 4, [200, 100, 7], [40, 20, 7]),
    )
    child["position"] = _animated(
        (0, 1, [80, 40, 7], [0, 0, 7]),
        (1, 2, [0, 0, 7], [-80, -40, 7]),
        (2, 3, [-80, -40, 7], [0, 0, 7]),
        (3, 4, [0, 0, 7], [80, 40, 7]),
    )
    child["opacity"] = _animated(
        (0, 1, [0], [1]), (1, 2, [1], [0]),
        (2, 3, [0], [1]), (3, 4, [1], [0]),
    )
    validate_animation_schema(dsl)
    before = copy.deepcopy(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[-1]["reason"] == "source_aligned_pose_would_move"
    assert rows[-1]["evidence"]["reference_time"] == .5
    assert dsl == before


def test_later_group_reference_does_not_guess_spatial_path_world_positions():
    dsl, group, child, metas = _group_fixture()
    group["scale"] = _animated((0, 1, [.2, .2, 1], [1, 1, 1]))
    child["position"] = _animated(
        (0, 1, [0, 0, 7], [8, 5, 7]),
        (1, 2, [8, 5, 7], [0, 0, 7]),
    )
    child["position"]["animation"][0]["out"] = [1, 2, 0]
    validate_animation_schema(dsl)
    before = copy.deepcopy(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[-1]["evidence"]["reason"] == "unsupported_spatial_parent_path"
    assert dsl == before


def test_schema_accepted_null_children_is_treated_as_empty():
    dsl, layer, metas = _fixture()
    layer["children"] = None
    validate_animation_schema(dsl)
    assert restore_source_anchor_positions(dsl, metas)[0]["restored"]
    assert layer["children"] is None
    assert layer["position"]["value"] == [120, 60, 7]


def test_flat_image_parent_is_not_repaired_independently_of_its_children():
    dsl, layer, metas = _fixture()
    child = copy.deepcopy(layer)
    child.update(id="child", parent=layer["id"])
    child["asset"]["url"] = "https://example.invalid/new.png"
    dsl["layers"].append(child)
    before = copy.deepcopy(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[0]["reason"] == "parented_or_grouped_source"
    assert dsl == before


def test_shared_endpoint_objects_receive_exactly_one_translation():
    dsl, layer, metas = _fixture()
    baseline = [40, 20, 7]
    layer["position"] = _animated((0, 1, baseline, baseline), (1, 4, baseline, baseline))
    before = copy.deepcopy(layer)
    restore_source_anchor_positions(dsl, metas)
    assert all(c[k] == [120, 60, 7] for c in layer["position"]["animation"] for k in ("start", "end"))
    _assert_translation_only(before, layer, [80, 40])


@pytest.mark.parametrize("structure", ["nested", "flat"])
def test_delayed_group_and_child_positions_preserve_timing(structure):
    dsl, group, child, metas = _group_fixture()
    group["position"] = _animated((.5, 2, [40, 20, 7], [40, 10, 7]),
                                  (2, 4, [40, 10, 7], [40, 20, 7]))
    child["anchor"]["value"] = [13, 7, 0]
    child["position"] = _animated((1, 2, [0, 0, 7], [5, 0, 7]),
                                  (2, 4, [5, 0, 7], [0, 0, 7]))
    if structure == "flat":
        group["children"] = []
        dsl["layers"].append(child)
    before_group, before_child = copy.deepcopy(group), copy.deepcopy(child)
    validate_animation_schema(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    row = next(row for row in rows if row["restored"])
    assert [c["layer_id"] for c in row["position_corrections"]] == ["wrapper", "image"]
    _assert_translation_only(before_child, child, [13, 7])
    before_group["children"] = copy.deepcopy(group["children"])
    _assert_translation_only(before_group, group, [80, 40])
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))


@pytest.mark.parametrize("property_delay", ["position", "scale", "rotation"])
def test_correct_pre_keyframe_world_pose_vetoes_later_group_repair(property_delay):
    dsl, group, child, metas = _group_fixture()
    child["position"] = _animated((1, 2, [80, 40, 7], [0, 0, 7]))
    if property_delay == "scale":
        group["scale"] = _animated((1, 2, [.5, .5, 1], [1, 1, 1]))
        child["scale"] = _animated((1, 2, [2, 2, 1], [1, 1, 1]))
    elif property_delay == "rotation":
        group["rotation"] = _animated((1, 2, [0, 0, -90], [0, 0, 0]))
        child["rotation"] = _animated((1, 2, [0, 0, 90], [0, 0, 0]))
    before = copy.deepcopy(dsl)
    validate_animation_schema(dsl)
    rows = restore_source_anchor_positions(dsl, metas)
    assert not any(row["restored"] for row in rows)
    assert rows[-1]["reason"] == "source_aligned_pose_would_move"
    assert rows[-1]["evidence"]["reference_time"] == 0
    assert dsl == before


def test_pre_keyframe_values_do_not_authorize_a_single_pass_repair():
    dsl, layer, metas = _fixture()
    layer["position"] = _animated((1, 4, [40, 20, 7], [400, 300, 7]))
    before = copy.deepcopy(dsl)
    assert not any(row["restored"] for row in restore_source_anchor_positions(dsl, metas))
    assert dsl == before
