"""The source order checked on the DSL itself (``source_layer_order.paint_order``).

Paint order as the renderer stacks a DSL: siblings by initial z, equal z in
array order until ``separate_tied_z`` runs, children painted in front of their
parent (a visible parent too), nested groups flattened in place, and clip
groups dropping what lies outside their time window.
"""

from __future__ import annotations

import copy
import logging

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.source_layer_order import (
    LayerOrderError, bound_source_rows, paint_order, restore_source_group_order, restore_source_layer_order,
    validate_source_layer_order,
)

from . import test_preserve_layer_order as order_case
from .test_preserve_layer_order import _deco, _group, _image, _static


def _src(i, z=None, **extra):
    layer = _image(f"S{i}", f"u{i}", [0, 0, 10, 10], i if z is None else z)
    layer.update(extra)
    return layer


def _nest(parent, *children):
    for child in children:
        child["parent"] = parent["id"]
    parent["children"] = list(children)
    return parent


def _dsl(*layers, duration=2):
    return {"meta": {"duration": duration, "fps": 30, "width": 400, "height": 400}, "layers": list(layers)}


def _rows(n):
    return [{"layer_id": f"S{i}", "expected_z": i} for i in range(n)]


def _order_error(dsl, n, **kwargs):
    with pytest.raises(LayerOrderError) as caught:
        validate_source_layer_order(dsl, _rows(n), source_layout=False, **kwargs)
    return caught.value


# ------------------------------------------------------------------ paint order


def test_siblings_paint_by_z_and_ties_in_array_order():
    dsl = _dsl(_src(0, 3), _src(1, 1), _src(2, 1), _src(3, 0))
    order = paint_order(dsl)
    assert order.front_to_back == ["S0", "S2", "S1", "S3"]      # S2 is the later of the tie
    assert order.ties == [["S1", "S2"]] and order.dropped == []


def test_a_group_flattens_in_place_and_paints_nothing():
    group = _nest(_group("g", 1, []), _src(1, 5), _src(2, 0))
    dsl = _dsl(_src(0, 0), group, _src(3, 2))
    # The group's subtree sits between its siblings, whatever its children's z.
    assert paint_order(dsl).front_to_back == ["S3", "S1", "S2", "S0"]


def test_a_visible_parent_paints_below_its_children():
    card = _nest(_deco("card", 1), _src(0, 0), _src(1, 1))
    dsl = _dsl(card, _src(2, 0))
    assert paint_order(dsl).front_to_back == ["S1", "S0", "card", "S2"]


def test_the_parent_field_does_not_move_the_paint_order():
    # Only the nesting decides; a flat parent reference only moves the transform.
    dsl = _dsl(_group("g", 5, []), _src(0, 0, parent="g"), _src(1, 1))
    assert paint_order(dsl).front_to_back == ["S1", "S0"]


def test_three_d_transforms_do_not_change_the_paint_order():
    tilted = _src(1)
    tilted["rotation"] = _static([0, 60, 0])
    dsl = _dsl(_src(0), tilted, _src(2))
    assert paint_order(dsl).front_to_back == ["S2", "S1", "S0"]
    validate_source_layer_order(dsl, _rows(3), source_layout=False)


# ------------------------------------------------------------------- the check


def test_sources_in_order_pass_and_out_of_order_fail_in_english_with_chinese_feedback():
    validate_source_layer_order(_dsl(_src(0), _src(1), _src(2)), _rows(3), source_layout=False)
    error = _order_error(_dsl(_src(0, 2), _src(1), _src(2, 0)), 3)
    assert str(error).startswith("requested layer order not kept: front to back expected [S2, S1, S0], got [S0, S1, S2]")
    assert error.model_feedback.startswith("传入图层顺序校验失败：source_z 越大越靠前。")
    assert "第1个应为 S2，实际 S0" in error.model_feedback


def test_a_source_parent_above_its_lower_child_is_named():
    # D2: the child (source_z 0) paints in front of its parent (source_z 1).
    error = _order_error(_dsl(_nest(_src(1), _src(0))), 2)
    assert "传入图层 S1(source_z=1) 是 S0(source_z=0) 的上级图层，子层总画在父层前面" in error.model_feedback


def test_a_source_parent_below_its_higher_child_keeps_the_order():
    validate_source_layer_order(_dsl(_nest(_src(0), _src(1)), _src(2)), _rows(3), source_layout=False)


def test_interleaved_groups_keep_the_contiguity_hint():
    dsl = _dsl(_nest(_group("pair", 5, []), _src(0), _src(2)), _src(1))
    error = _order_error(dsl, 3)
    assert "只有 source_z 连续的传入图层才能放进同一编组" in error.model_feedback
    assert "编组 pair 含 S0(source_z=0)、S2(source_z=2)，但 source_z 在它们之间的 S1(source_z=1) 不在该组内" \
        in error.model_feedback


def test_the_ming_path_raises_a_plain_validation_error():
    with pytest.raises(ValidationError) as caught:
        validate_source_layer_order(_dsl(_src(0, 1), _src(1, 0)), _rows(2))
    error = caught.value
    assert type(error) is ValidationError
    assert str(error).startswith("Ming source layer order check failed: front to back expected [S1, S0]")
    assert error.model_feedback.startswith("Ming 源层序校验失败：分组展开顺序冲突或源层被裁剪丢失；"
                                           "期望从前到后 ['img_S1', 'img_S0']，实际 ['img_S0', 'img_S1']。")


def test_unbound_rows_fail():
    # bound_source_rows gives None for a URL no layer carries any more.
    dsl = _dsl(_src(0), _src(1))
    rows = bound_source_rows(dsl, [LayerSplitResult(url="u0"), LayerSplitResult(url="gone")])
    with pytest.raises(LayerOrderError):
        validate_source_layer_order(dsl, rows, source_layout=False)


def test_unknown_tie_mode_is_rejected():
    with pytest.raises(ValueError):
        validate_source_layer_order(_dsl(_src(0)), _rows(1), source_layout=False, ties="id")


# -------------------------------------------------------------- clip windows


def _clip_group(gid, z, time_range, *children):
    group = _nest(_group(gid, z, []), *children)
    group.update(clip=True, time_range=time_range)
    return group


def test_a_source_outside_its_clip_window_is_never_visible():
    late = _src(1, time_range=[1.5, 2])
    dsl = _dsl(_src(0), _clip_group("g", 1, [0, 1], late))
    order = paint_order(dsl)
    assert order.front_to_back == ["S0"]
    assert order.dropped == [{"layer_id": "S1", "time_range": [1.5, 2.0], "window": [0.0, 1.0],
                              "clip_ids": ["g"], "subtree_ids": ["S1"]}]
    error = _order_error(dsl, 2)
    assert "never visible, outside the time window of a clip group: [S1]" in str(error)
    assert ("传入图层 S1(source_z=1) 的 time_range [1.5, 2] 和开启 clip 的上级编组 g 留下的时间窗 [0, 1] 没有交集"
            in error.model_feedback)
    assert "第1个应为" not in error.model_feedback          # the rest keeps its order


def test_nested_clip_windows_intersect_and_a_dropped_group_takes_its_sources():
    inner = _clip_group("inner", 1, [1, 3], _src(1, time_range=[0, 3]))
    dsl = _dsl(_src(0), _clip_group("outer", 1, [0, 1], inner), duration=3)
    order = paint_order(dsl)
    # inner [1, 3] and outer [0, 1] leave nothing: inner goes with its source.
    assert [(row["layer_id"], row["window"], row["clip_ids"]) for row in order.dropped] == \
        [("inner", [0.0, 1.0], ["outer"])]
    error = _order_error(dsl, 2)
    assert "图层 inner 的 time_range [1, 3] 和开启 clip 的上级编组 outer 留下的时间窗 [0, 1] 没有交集，" \
           "它和其中的传入图层 S1(source_z=1) 会被整个裁掉" in error.model_feedback


def test_only_clip_groups_cut_time():
    # A group without clip, and a clip group whose window still overlaps.
    plain = _nest(_group("plain", 1, []), _src(1, time_range=[1.5, 2]))
    plain["time_range"] = [0, 1]
    overlapping = _clip_group("g", 2, [0, 1.6], _src(2, time_range=[1.5, 2]))
    dsl = _dsl(_src(0), plain, overlapping)
    assert paint_order(dsl).dropped == []
    validate_source_layer_order(dsl, _rows(3), source_layout=False)


def test_a_missing_time_range_spans_the_whole_duration():
    child = _src(1)
    del child["time_range"]
    group = _clip_group("g", 1, [0, 1], child)
    validate_source_layer_order(_dsl(_src(0), group, duration=4), _rows(2), source_layout=False)
    late = _clip_group("g", 1, [0, 1], _src(1, time_range=[2, 4]))
    del late["time_range"]
    late["children"][0]["time_range"] = [3, 4]
    # The group's own range defaults to [0, 4] too: nothing is cut.
    validate_source_layer_order(_dsl(_src(0), late, duration=4), _rows(2), source_layout=False)


# ------------------------------------------------------------------------ ties


def test_a_tie_between_source_holders_is_rejected_only_after_tie_separation():
    group = _nest(_deco("card", 0), _src(1, 0))       # a visible parent tied with S0
    dsl = _dsl(_src(0, 0), group)
    validate_source_layer_order(dsl, _rows(2), source_layout=False)          # card is the later sibling
    error = _order_error(dsl, 2, ties="reject")
    assert "share a z, so the renderer orders them by id: [S0, card]" in str(error)
    assert "同级图层 S0、card 都含传入图层，但 position z 相同" in error.model_feedback


def test_a_tie_with_a_layer_that_holds_no_source_is_fine():
    dsl = _dsl(_src(0, 0), _deco("glow", 0), _src(1, 1))
    validate_source_layer_order(dsl, _rows(2), source_layout=False, ties="reject")


# ------------------------------------------------------------ group z repair (D2)


def test_group_repair_reads_children_in_front_of_their_parent():
    # S1 (a visible parent) holds S2: in order already, no edit and no error.
    dsl = _dsl(_src(0, 5), _nest(_src(1, 0), _src(2, 0)))
    reports = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(3)])
    assert restore_source_group_order(dsl, reports) == []
    validate_source_layer_order(dsl, reports, source_layout=False)


# ---------------------------------------------------------------- pipelines


def _parent_answer():
    """L1 holds L0: the child paints in front of its parent, against the order."""
    layers = order_case._model([0, 1, 2])["layers"]
    _nest(layers[1], layers[0])
    return {**order_case._model([]), "layers": [layers[1], layers[2]]}


def _clipped_answer():
    """L2 lies outside the time window of its clip group."""
    layers = order_case._model([0, 1, 2])["layers"]
    layers[2]["time_range"] = [1.5, 2]
    group = _nest(_group("g", 2, []), layers[2])
    group.update(clip=True, time_range=[0, 1])
    return {**order_case._model([]), "layers": [layers[0], layers[1], group]}


@pytest.mark.parametrize("answer, feedback", [
    (_parent_answer, "传入图层 L1(source_z=1) 是 L0(source_z=0) 的上级图层，子层总画在父层前面"),
    (_clipped_answer, "传入图层 L2(source_z=2) 的 time_range [1.5, 2] 和开启 clip 的上级编组 g 留下的时间窗 [0, 1] 没有交集"),
])
def test_without_a_converter_the_order_error_is_retried(tmp_path, monkeypatch, answer, feedback):
    out, llm = order_case._run(tmp_path, monkeypatch, [answer(), order_case._model([0, 1, 2])], retries=1)
    assert len(llm.calls) == 2 and feedback in llm.calls[1][1]
    assert [w for w in out.warnings if w["code"] == "layer_order_unresolved"] == []


def test_a_tie_left_after_the_loop_is_a_postprocess_warning_without_a_converter(tmp_path, monkeypatch, caplog):
    # KIWIBEAT_SEPARATE_TIED_Z=0: the card (a visible parent holding L1) stays tied with L0.
    layers = order_case._model([0, 1, 0])["layers"]
    card = _nest(_deco("card", 0), layers[1])
    answer = {**order_case._model([]), "layers": [layers[0], card, layers[2]]}
    answer["layers"][2]["position"]["value"][2] = 2
    for separate, warned in ((True, []), (False, ["postprocess_conflict"])):
        with caplog.at_level(logging.INFO):
            out, llm = order_case._run(tmp_path / str(separate), monkeypatch, [copy.deepcopy(answer)],
                                       separate_tied_z=separate)
        assert len(llm.calls) == 1
        assert [w["reason"] for w in out.warnings if w["code"] == "layer_order_unresolved"] == warned
