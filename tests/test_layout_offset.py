"""Requested-layout offset repair (kiwibeat/core/validators/layout_offset.py).

Inline cases T1-T11 cover the observe-only report; the rule and guard tests
cover the repair (keyframe witnesses). Fixtures under
tests/fixtures/layout_offset/ are hand-built synthetic DSLs, one mechanism
each (its ``note`` says which and why). The 16 that carry ``expected`` hold
the decisions derived by hand from their geometry (edits, declines, and which
bound layers never come within 20 px of their box before and after the
repair). The five that also carry ``request.image_sizes`` and
``expected.size_edits`` exercise the natural-size stage: the fit, then the
offset rules on the fitted DSL, and the rest error of the fitted layer before
and after.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.types import AgentInput, LayerSplitResult
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.layout_offset import (
    _Model, _bindings, apply_proposals, apply_proposals_in_place, detect_layout_offsets, log_fields,
)


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "layout_offset"
W, H, D = 1000, 1000, 4.0


def st(v):
    return {"a": False, "value": list(v)}


def an(*segs):
    return {"a": True, "animation": [{"t": [a, b], "start": list(s), "end": list(e), "easing": [0, 0, 1, 1]}
                                     for a, b, s, e in segs]}


def img(i, url, w, h, pos, anchor, **kw):
    n = {"id": i, "type": "layer", "width": w, "height": h, "time_range": [0, D],
         "asset": {"url": url, "source": "user", "width": w, "height": h},
         "position": pos if isinstance(pos, dict) else st(pos), "anchor": st(anchor),
         "scale": st([1, 1, 1]), "rotation": st([0, 0, 0]), "opacity": {"a": False, "value": 1}}
    n.update(kw)
    return n


def grp(i, w, h, pos, anchor, children, **kw):
    n = {"id": i, "type": "null", "width": w, "height": h, "time_range": [0, D],
         "position": pos if isinstance(pos, dict) else st(pos), "anchor": st(anchor),
         "scale": st([1, 1, 1]), "rotation": st([0, 0, 0]), "opacity": {"a": False, "value": 1}, "children": children}
    for c in children:
        c["parent"] = i
    n.update(kw)
    return n


def txt(i, pos):
    return {"id": i, "type": "text", "width": 100, "height": 30, "time_range": [0, D], "position": st(pos),
            "anchor": st([0, 0, 0]), "scale": st([1, 1, 1]), "rotation": st([0, 0, 0]), "opacity": {"a": False, "value": 1},
            "text": {"content": i}}


def dsl(*layers):
    return {"meta": {"duration": D, "fps": 30, "width": W, "height": H}, "layers": list(layers)}


def detect(d, urls, boxes, **kw):
    snapshot = json.dumps(d, sort_keys=True)
    report = detect_layout_offsets(d, layer_urls=urls, layer_positions=boxes, canvas_size=[W, H], **kw)
    assert json.dumps(d, sort_keys=True) == snapshot  # observe-only: input never changed
    return report


def fired(report):
    return [(p["layer"], p["rule"]) for p in report["proposals"]]


B = [400, 400, 200, 100]
B2, B3 = [300, 300, 200, 100], [300, 450, 200, 100]


# --- intentional motion is left alone -------------------------------------------

def test_t1_static_offset_root_layer_is_reported_but_not_repaired():
    r = detect(dsl(img("a", "u1", 200, 100, [550, 450, 0], [100, 50, 0])), ["u1"], [B])
    assert [o["id"] for o in r["offset"]] == ["a"] and r["offset"][0]["rest_px"] == 50.0
    assert fired(r) == [] and r["unresolved"] == ["a"]


@pytest.mark.parametrize("first", [0.3, 0.033])
def test_t2_slide_in_and_stay_off_box_passes_through_and_is_not_repaired(first):
    pos = an((0, first, [-200, 450, 0], [550, 450, 0]), (first, 4, [550, 450, 0], [550, 450, 0]))
    r = detect(dsl(img("a", "u1", 200, 100, pos, [100, 50, 0])), ["u1"], [B])
    assert fired(r) == []


def test_t3_static_group_shift_against_the_contract_is_repaired():
    # Caller positions are the contract: a whole group shifted off its boxes is a model error.
    g = grp("g", 0, 0, [60, 0, 0], [0, 0, 0],
            [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0]), img("b", "u2", 200, 100, [400, 500, 0], [100, 50, 0])])
    r = detect(dsl(g), ["u1", "u2"], [B2, B3])
    assert fired(r) == [("a", "child_canvas"), ("b", "child_canvas")] and r["would_fix"] == ["a", "b"]


def test_t3b_group_that_starts_on_box_and_moves_away_is_not_repaired():
    g = grp("g", 0, 0, an((0, 0.5, [0, 0, 0], [60, 0, 0]), (0.5, 4, [60, 0, 0], [60, 0, 0])), [0, 0, 0],
            [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0]), img("b", "u2", 200, 100, [400, 500, 0], [100, 50, 0])])
    assert fired(detect(dsl(g), ["u1", "u2"], [B2, B3])) == []


# --- entry animations of the group resolve to the held pose ---------------------

@pytest.mark.parametrize("prop", [
    {"scale": an((0, 0.4, [0, 0, 1], [1, 1, 1]))},       # pop-in
    {"rotation": an((0, 0.4, [0, 0, -30], [0, 0, 0]))},  # spin-in
])
def test_t4_canvas_child_under_pop_or_spin_in_group_is_repaired(prop):
    g = grp("g", 400, 300, [500, 500, 0], [200, 150, 0], [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0])], **prop)
    r = detect(dsl(g), ["u1"], [B2])
    assert fired(r) == [("a", "child_canvas")] and r["would_fix"] == ["a"]


@pytest.mark.parametrize("prop", [
    {"rotation": an((0, 0.4, [0, 0, 0], [0, 0, 90]), (0.4, 4, [0, 0, 90], [0, 0, 90]))},  # holds 90 degrees
    {"scale": an((0, 0.4, [1, 1, 1], [2, 2, 1]), (0.4, 4, [2, 2, 1], [2, 2, 1]))},         # holds 2x
])
def test_t4c_group_holding_a_real_turn_or_zoom_is_not_repaired(prop):
    g = grp("g", 400, 300, [500, 500, 0], [200, 150, 0], [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0])], **prop)
    assert fired(detect(dsl(g), ["u1"], [B2])) == []


def test_t5_looping_group_without_rest_does_not_crash():
    g = grp("g", 0, 0, an((0, 2, [100, 0, 0], [300, 0, 0]), (2, 4, [300, 0, 0], [100, 0, 0])), [0, 0, 0],
            [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0])])
    r = detect(dsl(g), ["u1"], [B2])
    assert [o["id"] for o in r["offset"]] == ["a"]


def test_t6_box_partly_off_canvas_is_not_repaired():
    g = grp("g", 0, 0, [60, 0, 0], [0, 0, 0], [img("a", "u1", 200, 100, [1000, 350, 0], [100, 50, 0])])
    assert fired(detect(dsl(g), ["u1"], [[900, 300, 200, 100]])) == []


# --- duplicate URLs ------------------------------------------------------------

def test_t7_duplicate_url_layer_resting_on_one_box_is_not_moved_to_the_other():
    A, Bb = [100, 100, 80, 80], [140, 140, 80, 80]
    one = dsl(img("a", "u1", 80, 80, [140, 140, 0], [40, 40, 0]))
    assert fired(detect(one, ["u1", "u1"], [A, Bb])) == []
    both = dsl(img("a", "u1", 80, 80, [140, 140, 0], [40, 40, 0]), img("b", "u1", 80, 80, [180, 180, 0], [40, 40, 0]))
    assert fired(detect(both, ["u1", "u1"], [A, Bb])) == []


def test_t7c_duplicate_url_in_translated_group_is_not_moved_off_its_box():
    A, Bb = [300, 300, 80, 80], [200, 300, 80, 80]
    g = grp("g", 0, 0, [100, 0, 0], [0, 0, 0], [img("a", "u1", 80, 80, [240, 340, 0], [40, 40, 0])])
    assert fired(detect(dsl(g), ["u1", "u1"], [A, Bb])) == []


# --- co-moving layers without a requested position ---------------------------------

BTN = [300, 700, 300, 100]


def test_t8_child_edit_refused_when_an_unbound_sibling_would_stay_behind():
    g = grp("g", 300, 100, [450, 750, 0], [150, 50, 0],
            [img("bg", "u1", 300, 100, [450, 750, 0], [150, 50, 0]), txt("label", [380, 760, 0])])
    r = detect(dsl(g), ["u1"], [BTN])
    assert fired(r) == []
    assert [(d["layer"], d["reason"]) for d in r["declined"]] == [("bg", "unbound_siblings")]


def test_t8b_nothing_moves_when_a_specified_text_sibling_stays_off():
    # Was test_t8b_group_rolled_back_when_a_specified_text_stays_off. Earlier,
    # bg's child_canvas edit was made and then rolled back with its
    # top-level group (rolled_back == ["g"]). The per-group rollback is gone:
    # the specified text is a bound sibling that never reaches its position,
    # so the child_canvas edit is declined up front (sibling_unexplained).
    # Same outcome: nothing moves.
    g = grp("g", 300, 100, [450, 750, 0], [150, 50, 0],
            [img("bg", "u1", 300, 100, [450, 750, 0], [150, 50, 0]), txt("label", [380, 760, 0])])
    spec = {"id": "label", "content": "label", "position": [380, 760]}  # canvas coordinates, group adds (300, 700)
    r = detect(dsl(g), ["u1"], [BTN], text_specs=[spec])
    assert fired(r) == [] and r["rolled_back"] == []
    assert [(d["layer"], d["rule"], d["reason"], d["layers"]) for d in r["declined"]] == [
        ("bg", "child_canvas", "sibling_unexplained", ["label"])]
    assert set(r["unresolved"]) == {"bg", "label"}


def test_t9_particle_emitter_is_reported_not_moved():
    particle = {"id": "p", "type": "particle", "width": W, "height": H, "position": st([350, 250, 0]), "particle": {}}
    r = detect(dsl(img("coin", "u1", 100, 100, [400, 300, 0], [50, 50, 0]), particle), ["u1"], [[400, 300, 100, 100]])
    assert fired(r) == [("coin", "anchor_pair_tl")] and r["particle_layers_not_moved"] == 1


def test_t10_nothing_drags_or_leaves_behind_an_unbound_label():
    # Was test_t10_group_edit_refused_when_it_would_drag_an_unbound_child.
    # The group rule now needs two or more bound children (with one
    # child sharing the group's anchor, "group written by its top-left" and
    # "child written by its top-left" are the same point), so the single
    # child's own anchor_pair_tl edit is what is considered, and the unbound
    # label next to it refuses that one (unbound_siblings) instead of the group
    # edit (unbound_children). Same outcome: nothing moves.
    g = grp("g", 300, 100, [300, 700, 0], [150, 50, 0],
            [img("bg", "u1", 300, 100, [150, 50, 0], [150, 50, 0]), txt("label", [230, 110, 0])])
    r = detect(dsl(g), ["u1"], [BTN])
    assert fired(r) == []
    assert [(d["layer"], d["rule"], d["reason"]) for d in r["declined"]] == [("bg", "anchor_pair_tl", "unbound_siblings")]


def test_t11_one_element_rotation_does_not_crash():
    rot = {"a": True, "animation": [{"t": [0, 4], "start": [0], "end": [5], "easing": [0, 0, 1, 1]}]}
    g = grp("g", 0, 0, [60, 0, 0], [0, 0, 0], [img("a", "u1", 200, 100, [400, 350, 0], [100, 50, 0])], rotation=rot)
    detect(dsl(g), ["u1"], [B2])


def test_rotated_layer_urls_are_skipped():
    r = detect(dsl(img("a", "u1", 200, 100, [550, 450, 0], [100, 50, 0])), ["u1"], [B], layer_rotations=[12])
    assert r["checked_images"] == 0 and r["skipped_rotated_urls"] == 1 and r["offset"] == []


def test_no_positions_is_skipped():
    r = detect_layout_offsets(dsl(), layer_urls=["u1"], layer_positions=[None])
    assert r["skipped"] == "no_layer_positions_or_duration"


# --- the rules (repair from keyframe witnesses) -------------------------------------

def edits(report):
    return [(p["layer"], p["rule"], p["delta"]) for p in report["proposals"]]


def declines(report):
    return [(d["layer"], d["reason"]) for d in report["declined"]]


def settled(d, urls, boxes, report, **kw):
    """Apply the proposals: the result validates and a second pass proposes nothing."""
    fixed = apply_proposals(d, report)
    validate_animation_schema(copy.deepcopy(fixed))
    again = detect(fixed, urls, boxes, **kw)
    assert again["proposals"] == [] and again["declined"] == []
    return fixed, again


def position_of(d, layer_id):
    def find(layers):
        for n in layers:
            if n["id"] == layer_id:
                return n["position"]
            hit = find(n.get("children") or [])
            if hit is not None:
                return hit
        return None
    return find(d["layers"])


def test_rule_anchor_pair_tl():
    # Position written as the box top-left while the anchor is the image centre.
    d = dsl(img("a", "u1", 200, 100, [400, 400, 3], [100, 50, 0]))
    r = detect(d, ["u1"], [B])
    assert edits(r) == [("a", "anchor_pair_tl", [100.0, 50.0])] and r["proposals"][0]["idx"] == 0
    assert r["would_fix"] == ["a"] and r["unresolved"] == []
    fixed, _ = settled(d, ["u1"], [B], r)
    assert position_of(fixed, "a")["value"] == [500, 450, 3]  # z untouched


def test_rule_anchor_pair_centre():
    # Position written as the box centre while the anchor is the top-centre.
    d = dsl(img("a", "u1", 200, 100, [500, 450, 0], [100, 0, 0]))
    r = detect(d, ["u1"], [B])
    assert edits(r) == [("a", "anchor_pair_centre", [0.0, -50.0])]
    fixed, _ = settled(d, ["u1"], [B], r)
    assert position_of(fixed, "a")["value"][:2] == [500, 400]


def test_rule_child_canvas_shifts_the_whole_track():
    # Canvas coordinates (box top-left + anchor) inside a group translated by (60, 20).
    pos = an((0, 1, [500, 650, 0], [500, 450, 0]), (1, 4, [500, 450, 0], [520, 450, 0]))
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, pos, [100, 50, 0])])
    d = dsl(g)
    r = detect(d, ["u1"], [B])
    assert edits(r) == [("a", "child_canvas", [-60.0, -20.0])]
    fixed, _ = settled(d, ["u1"], [B], r)
    curves = position_of(fixed, "a")["animation"]
    assert [(c["start"], c["end"]) for c in curves] == [([440, 630, 0], [440, 430, 0]), ([440, 430, 0], [460, 430, 0])]


def test_rule_child_canvas_tl():
    # Box top-left in canvas coordinates, inside a translated group, under a centre anchor.
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])])
    d = dsl(g)
    r = detect(d, ["u1"], [B])
    assert edits(r) == [("a", "child_canvas_tl", [40.0, 30.0])]
    settled(d, ["u1"], [B], r)


def test_rule_child_canvas_centre():
    # Box centre in canvas coordinates, inside a translated group, under a top-centre anchor.
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, [500, 450, 0], [100, 0, 0])])
    d = dsl(g)
    r = detect(d, ["u1"], [B])
    assert edits(r) == [("a", "child_canvas_centre", [-60.0, -70.0])]
    settled(d, ["u1"], [B], r)


def _framed_pair(group_pos, group_anchor, *extra):
    """A 400x300 group whose children are placed correctly in its frame; the
    frame's top-left must be (300, 300) for both children to sit on B2 / B3."""
    kids = [img("a", "u1", 200, 100, [100, 50, 0], [100, 50, 0]),
            img("b", "u2", 200, 100, [100, 200, 0], [100, 50, 0]), *extra]
    return dsl(grp("g", 400, 300, group_pos, group_anchor, kids))


def test_rule_group_anchor_pair_tl():
    d = _framed_pair([300, 300, 0], [200, 150, 0])  # frame top-left written under a centre anchor
    r = detect(d, ["u1", "u2"], [B2, B3])
    assert edits(r) == [("g", "group_anchor_pair_tl", [200.0, 150.0])]
    assert r["proposals"][0]["fixes"] == ["a", "b"] and "idx" not in r["proposals"][0]
    assert r["would_fix"] == ["a", "b"] and r["unresolved"] == []
    settled(d, ["u1", "u2"], [B2, B3], r)


def test_rule_group_anchor_pair_centre():
    d = _framed_pair([500, 450, 0], [200, 300, 0])  # frame centre written under a bottom-centre anchor
    r = detect(d, ["u1", "u2"], [B2, B3])
    assert edits(r) == [("g", "group_anchor_pair_centre", [0.0, 150.0])]
    assert r["proposals"][0]["fixes"] == ["a", "b"]
    settled(d, ["u1", "u2"], [B2, B3], r)


@pytest.mark.parametrize("axis", ["x", "y"])
def test_rule_one_axis(axis):
    # Falling leaf: one axis is the box edge under a centre anchor, the other one moves.
    box = [300, 200, 100, 100]
    if axis == "x":
        pos = an((0, 4, [300, -100, 0], [300, 1100, 0]))
    else:
        pos = an((0, 4, [-100, 200, 0], [1100, 200, 0]))
    d = dsl(img("leaf", "u1", 100, 100, pos, [50, 50, 0]))
    r = detect(d, ["u1"], [box])
    assert edits(r) == [("leaf", f"axis_{axis}_tl", [50.0, 0.0] if axis == "x" else [0.0, 50.0])]
    settled(d, ["u1"], [box], r)


def test_rule_one_axis_centre():
    box = [300, 200, 100, 100]
    d = dsl(img("leaf", "u1", 100, 100, an((0, 4, [350, -100, 0], [350, 1100, 0])), [0, 0, 0]))
    r = detect(d, ["u1"], [box])
    assert edits(r) == [("leaf", "axis_x_centre", [-50.0, 0.0])]
    settled(d, ["u1"], [box], r)


def test_one_axis_refused_when_the_other_constant_axis_is_unexplained():
    # x is the box edge under a centre anchor, y is constant but explained by nothing.
    d = dsl(img("leaf", "u1", 100, 100, an((0, 4, [300, 777, 0], [300, 777, 0])), [50, 50, 0]))
    r = detect(d, ["u1"], [[300, 200, 100, 100]])
    assert r["proposals"] == [] and r["declined"] == [] and r["unresolved"] == ["leaf"]


# --- what is left alone ---------------------------------------------------------------

def test_placed_layer_with_large_intentional_motion_is_left_alone():
    # On its box at t=0, then flies 500 px away and rests there; it also passes a
    # coordinate that would read as a top-left mispairing: placed wins.
    pos = an((0, 0.5, [500, 450, 0], [400, 400, 0]), (0.5, 1, [400, 400, 0], [900, 900, 0]))
    r = detect(dsl(img("a", "u1", 200, 100, pos, [100, 50, 0])), ["u1"], [B])
    assert [row["id"] for row in r["offset"]] == ["a"] and r["offset"][0]["rest_px"] > 400
    assert r["proposals"] == [] and r["declined"] == [] and r["unresolved"] == []


def test_two_explanations_are_ambiguous_and_declined():
    # One keyframe reads as the box top-left, another as the box centre: different shifts.
    pos = an((0, 2, [400, 400, 0], [500, 450, 0]))
    r = detect(dsl(img("a", "u1", 200, 100, pos, [100, 0, 0])), ["u1"], [B])
    assert r["proposals"] == []
    assert r["declined"] == [{"layer": "a", "rule": "ambiguous", "reason": "several_explanations",
                              "rules": ["anchor_pair_centre", "anchor_pair_tl"]}]


def test_shift_under_four_px_is_ignored():
    r = detect(dsl(img("a", "u1", 200, 100, [400, 400, 0], [2, 1, 0])), ["u1"], [B])
    assert r["proposals"] == [] and r["declined"] == []
    assert r["skipped_layers"] == [{"layer": "a", "reason": "small_shift", "rule": "anchor_pair_tl", "delta": [2.0, 1.0]}]


def test_box_outside_canvas_is_declined():
    r = detect(dsl(img("a", "u1", 200, 100, [900, 400, 0], [100, 50, 0])), ["u1"], [[900, 400, 200, 100]])
    assert r["proposals"] == [] and declines(r) == [("a", "box_outside_canvas")]


def test_duplicate_url_box_already_taken_is_declined():
    A, Bb = [100, 100, 80, 80], [300, 300, 80, 80]
    a = img("a", "u1", 80, 80, [140, 140, 0], [40, 40, 0])  # rests on A
    b = img("b", "u1", 80, 80, [100, 100, 0], [40, 40, 0])  # A's top-left under a centre anchor
    r = detect(dsl(a, b), ["u1", "u1"], [A, Bb])
    assert r["proposals"] == [] and declines(r) == [("b", "dup_box_taken")]


def test_duplicate_url_free_box_is_repaired():
    A, Bb = [100, 100, 80, 80], [300, 300, 80, 80]
    a = img("a", "u1", 80, 80, [140, 140, 0], [40, 40, 0])  # rests on A
    b = img("b", "u1", 80, 80, [300, 300, 0], [40, 40, 0])  # Bb's top-left under a centre anchor
    r = detect(dsl(a, b), ["u1", "u1"], [A, Bb])
    assert edits(r) == [("b", "anchor_pair_tl", [40.0, 40.0])] and r["proposals"][0]["idx"] == 1


def _particle(i):
    return {"id": i, "type": "particle", "width": 200, "height": 200, "position": st([500, 500, 0]), "particle": {}}


@pytest.mark.parametrize("make", [lambda: txt("label", [10, 10, 0]), lambda: _particle("sparks")])
def test_child_edit_refused_with_an_unbound_sibling(make):
    sibling = make()
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0]), sibling])
    r = detect(dsl(g), ["u1"], [B])
    assert r["proposals"] == []
    assert [(d["layer"], d["reason"], d["layers"]) for d in r["declined"]] == [("a", "unbound_siblings", [sibling["id"]])]


@pytest.mark.parametrize("make", [lambda: txt("label", [10, 10, 0]), lambda: _particle("sparks")])
def test_group_edit_refused_with_an_unbound_child(make):
    child = make()
    d = _framed_pair([300, 300, 0], [200, 150, 0], child)
    r = detect(d, ["u1", "u2"], [B2, B3])
    assert r["proposals"] == []
    assert ("g", "unbound_children") in declines(r)
    assert [x["layers"] for x in r["declined"] if x["layer"] == "g"] == [[child["id"]]]


def test_group_edit_with_a_bound_text_that_lands_on_its_position():
    # The text was written in the same wrong frame: after the shift it rests on its position.
    d = _framed_pair([300, 300, 0], [200, 150, 0], txt("label", [50, 50, 0]))  # world (150, 200) before
    spec = {"id": "label", "content": "label", "position": [350, 350]}
    r = detect(d, ["u1", "u2"], [B2, B3], text_specs=[spec])
    assert edits(r) == [("g", "group_anchor_pair_tl", [200.0, 150.0])] and r["unresolved"] == []


def test_group_edit_refused_when_a_bound_text_would_end_off():
    d = _framed_pair([300, 300, 0], [200, 150, 0], txt("label", [50, 50, 0]))
    spec = {"id": "label", "content": "label", "position": [150, 200]}  # on its position before the shift
    r = detect(d, ["u1", "u2"], [B2, B3], text_specs=[spec])
    assert ("g", "group_anchor_pair_tl", "text_stays_off", ["label"]) in [
        (x["layer"], x["rule"], x["reason"], x.get("layers")) for x in r["declined"]]
    assert all(p["layer"] != "g" for p in r["proposals"])


def test_group_edit_refused_when_a_bound_text_would_get_worse():
    # A small group shift (anchor (8, 6)) keeps the text within 20 px, but 10 px worse.
    kids = [img("a", "u1", 200, 100, [100, 50, 0], [100, 50, 0]),
            img("b", "u2", 200, 100, [100, 200, 0], [100, 50, 0]), txt("label", [50, 50, 0])]
    d = dsl(grp("g", 400, 300, [300, 300, 0], [8, 6, 0], kids))  # origin (292, 294); label at (342, 344)
    spec = {"id": "label", "content": "label", "position": [342, 344]}
    r = detect(d, ["u1", "u2"], [B2, B3], text_specs=[spec])
    assert ("g", "would_worsen") in declines(r)


def test_layer_edit_refused_when_it_would_drag_an_unbound_descendant():
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])
    label = txt("label", [10, 10, 0])
    label["parent"] = "a"
    a["children"] = [label]
    r = detect(dsl(a), ["u1"], [B])
    assert r["proposals"] == [] and [(x["layer"], x["reason"], x["layers"]) for x in r["declined"]] == [
        ("a", "unbound_children", ["label"])]


def test_layer_edit_refused_when_it_would_drag_a_placed_child():
    # a is written by its top-left; its bound child c is placed in a's (current) frame.
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])  # frame origin (300, 350)
    c = img("c", "u2", 50, 50, [50, 70, 0], [0, 0, 0], parent="a")  # on [350, 420, 50, 50]
    a["children"] = [c]
    r = detect(dsl(a), ["u1", "u2"], [B, [350, 420, 50, 50]])
    assert r["proposals"] == []
    assert [(x["layer"], x["rule"], x["reason"], x["layers"]) for x in r["declined"]] == [
        ("a", "anchor_pair_tl", "would_worsen", ["c"])]


def test_layer_edit_refused_when_a_descendant_was_repaired_through_its_group():
    # outer is written by its top-left under a centre anchor (its own witness);
    # inside it, group g is written by its frame top-left under a centre anchor
    # while its two children agree on that frame (group_anchor_pair_tl). Moving
    # outer as well would shift a and b twice.
    kids = [img("a", "u1", 200, 100, [100, 50, 0], [100, 50, 0]),
            img("b", "u2", 200, 100, [100, 200, 0], [100, 50, 0])]
    g = grp("g", 400, 300, [300, 250, 0], [200, 150, 0], kids)  # outer's frame origin is (0, 50)
    outer = img("outer", "u0", 200, 100, [100, 100, 0], [100, 50, 0], children=[g])
    g["parent"] = "outer"
    r = detect(dsl(outer), ["u0", "u1", "u2"], [[100, 100, 200, 100], B2, B3])
    assert edits(r) == [("g", "group_anchor_pair_tl", [200.0, 150.0])]
    assert [(x["layer"], x["rule"], x["reason"], sorted(x["layers"])) for x in r["declined"]] == [
        ("outer", "anchor_pair_tl", "would_worsen", ["a", "b"])]


def test_child_placed_in_the_intended_frame_rides_along_onto_its_box():
    # c is written relative to a's correct frame (origin = a's box top-left).
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])
    c = img("c", "u2", 50, 50, [75, 45, 0], [25, 25, 0], parent="a")
    a["children"] = [c]
    urls, boxes = ["u1", "u2"], [B, [450, 420, 50, 50]]
    r = detect(dsl(a), urls, boxes)
    assert edits(r) == [("a", "anchor_pair_tl", [100.0, 50.0])] and r["unresolved"] == []
    settled(dsl(a), urls, boxes, r)


def test_witnessed_descendant_of_an_edited_layer_is_not_edited_in_the_same_pass():
    # c has a witness of its own, read in a's current frame; once a moves, that
    # reading no longer holds, so c only rides along (reported, not edited).
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])
    c = img("c", "u2", 50, 50, [450, 470, 0], [25, 25, 0], parent="a")
    a["children"] = [c]
    r = detect(dsl(a), ["u1", "u2"], [B, [750, 820, 50, 50]])
    assert edits(r) == [("a", "anchor_pair_tl", [100.0, 50.0])]
    assert {"layer": "c", "reason": "rides_with_parent"} in r["skipped_layers"]


def test_rigid_pair_with_a_single_witness_is_declined():
    # Two root layers off their boxes by the same vector; only a happens to
    # read as a top-left mispairing (b has a zero anchor): they moved together.
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])
    b = img("b", "u2", 200, 100, [300, 550, 0], [0, 0, 0])
    r = detect(dsl(a, b), ["u1", "u2"], [B, [400, 600, 200, 100]])
    assert r["proposals"] == []
    assert [(x["layer"], x["reason"], x["layers"]) for x in r["declined"]] == [("a", "moved_with_sibling", ["b"])]


def test_animated_anchor_is_skipped():
    a = img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])
    a["anchor"] = an((0, 4, [100, 50, 0], [100, 60, 0]))
    r = detect(dsl(a), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "anchor_not_static"}]


@pytest.mark.parametrize("prop", [{"scale": st([1.5, 1.5, 1])}, {"rotation": st([0, 0, 30])},
                                  {"rotation": st([0, 180, 0])},  # X/Y rotation: not a 2D translation
                                  {"anchor": an((0, 4, [0, 0, 0], [10, 0, 0]))}])
def test_ancestor_frame_that_is_never_a_translation_is_skipped(prop):
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])])
    g.update(prop)
    r = detect(dsl(g), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "parent_frame"}]


def test_more_than_64_ancestor_origins_is_skipped_not_truncated():
    xs = [10 * i for i in range(9)]
    outer_pos = an(*[(i * 0.4, (i + 1) * 0.4, [xs[i], 0, 0], [xs[i + 1], 0, 0]) for i in range(8)])
    inner_pos = an(*[(i * 0.4, (i + 1) * 0.4, [0, xs[i], 0], [0, xs[i + 1], 0]) for i in range(8)])
    inner = grp("inner", 0, 0, inner_pos, [0, 0, 0], [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])])
    outer = grp("outer", 0, 0, outer_pos, [0, 0, 0], [inner])  # 9 x 9 = 81 origin combinations
    r = detect(dsl(outer), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "parent_frame"}]


def test_rotation_wrapper_ancestor_is_skipped():
    g = grp("a__rot", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])])
    r = detect(dsl(g), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "parent_frame"}]


def test_rotated_url_with_a_witness_is_not_judged():
    r = detect(dsl(img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])), ["u1"], [B], layer_rotations=[12])
    assert r["checked_images"] == 0 and r["proposals"] == [] and r["skipped_rotated_urls"] == 1


def test_timed_out_decides_nothing():
    r = detect(dsl(img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0])), ["u1"], [B], time_budget_seconds=-1)
    assert r["timed_out"] is True and r["proposals"] == []
    assert json.dumps(log_fields(r))


def test_apply_in_place_is_all_or_nothing():
    d = dsl(img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0]), img("b", "u2", 200, 100, [400, 600, 0], [100, 50, 0]))
    r = detect(d, ["u1", "u2"], [B, [400, 600, 200, 100]])
    assert [p["layer"] for p in r["proposals"]] == ["a", "b"]
    before = json.dumps(d, sort_keys=True)
    untouched = d["layers"][0]["anchor"]

    def refuse(_):
        raise ValueError("check failed")
    with pytest.raises(ValueError):
        apply_proposals_in_place(d, r, check=refuse)
    assert json.dumps(d, sort_keys=True) == before
    checked = []
    assert apply_proposals_in_place(d, r, check=checked.append) == r["proposals"] and len(checked) == 1
    assert d["layers"][0]["position"]["value"] == [500, 450, 0] and d["layers"][1]["position"]["value"] == [500, 650, 0]
    assert d["layers"][0]["anchor"] is untouched  # only the edited position tracks are replaced
    assert apply_proposals_in_place(d, {"proposals": []}) == []


# --- reviewer counter-examples (must not be edited) and fixed holes (addendum) --------

def test_bobbing_full_canvas_group_does_not_push_its_children():
    # A canvas-sized group bobbing +-8 px around its base, keyframes only at the
    # extremes: its correct children are "not placed" at either extreme, and
    # child_canvas needs a parent translated by more than 20 px.
    bob = an((0, 2, [375, 659, 0], [375, 675, 0]), (2, 4, [375, 675, 0], [375, 659, 0]))
    kids = [img("a", "u1", 200, 100, [500, 450, 0], [100, 50, 0]),
            img("b", "u2", 200, 100, [400, 650, 0], [100, 50, 0])]
    g = grp("stage", 750, 1334, bob, [375, 667, 0], kids)
    r = detect(dsl(g), ["u1", "u2"], [B, [300, 600, 200, 100]])
    assert r["proposals"] == [] and r["declined"] == []


def test_natural_size_image_fitted_by_scale_is_not_judged():
    # A 400x200 image shown at 0.5 under a bottom-right anchor covers its box
    # exactly, yet position == box.xy + size/2 reads like a centre mispairing.
    a = img("a", "u1", 400, 200, [600, 500, 0], [400, 200, 0], scale=st([0.5, 0.5, 1]))
    r = detect(dsl(a), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch"}]


def test_natural_size_image_walking_under_a_bottom_centre_anchor_is_not_judged():
    # Same fit under a bottom-centre anchor, walking right: one-axis centre must not fire on y.
    a = img("a", "u1", 400, 200, an((0, 4, [500, 500, 0], [700, 500, 0])), [200, 200, 0], scale=st([0.5, 0.5, 1]))
    r = detect(dsl(a), ["u1"], [B])
    assert r["proposals"] == [] and r["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch"}]


def test_single_child_wrapper_group_repairs_the_child_not_the_group():
    # The wrapper is correct (frame top-left (400, 400)); its child is written by its top-left.
    a = img("a", "u1", 200, 100, [0, 0, 0], [100, 50, 0])
    r = detect(dsl(grp("wrap", 200, 100, [500, 450, 0], [100, 50, 0], [a])), ["u1"], [B])
    assert edits(r) == [("a", "anchor_pair_tl", [100.0, 50.0])]


@pytest.mark.parametrize("order", ["ab", "ba"])
def test_group_rule_does_not_depend_on_child_order(order):
    # Child a wiggles by 1 px between two keyframes: two implied frame points 1 px apart.
    a = img("a", "u1", 200, 100, an((0, 4, [100, 50, 0], [101, 50, 0])), [100, 50, 0])
    b = img("b", "u2", 200, 100, [100, 200, 0], [100, 50, 0])
    kids = [a, b] if order == "ab" else [b, a]
    r = detect(dsl(grp("g", 400, 300, [300, 300, 0], [200, 150, 0], kids)), ["u1", "u2"], [B2, B3])
    assert edits(r) == [("g", "group_anchor_pair_tl", [200.0, 150.0])]


def test_group_rule_needs_children_the_size_of_their_boxes():
    d = _framed_pair([300, 300, 0], [200, 150, 0])
    a = d["layers"][0]["children"][0]
    a.update(width=400, height=200, scale=st([0.5, 0.5, 1]))  # natural size, fitted by scale
    r = detect(d, ["u1", "u2"], [B2, B3])
    assert r["proposals"] == [] and {"layer": "a", "reason": "size_mismatch"} in r["skipped_layers"]


def test_parent_entry_keyframe_is_no_evidence():
    # The parent slides in from x-150 and rests at 0; the child sits on purpose
    # 50 px right of its box and falls. 250 - 150 == box.x read through the
    # entry keyframe would look like a top-left slip on x.
    leaf = img("leaf", "u1", 200, 100, an((0, 4, [250, 350, 0], [250, 750, 0])), [100, 50, 0])
    g = grp("g", 0, 0, an((0, 0.3, [-150, 0, 0], [0, 0, 0]), (0.3, 4, [0, 0, 0], [0, 0, 0])), [0, 0, 0], [leaf])
    r = detect(dsl(g), ["u1"], [[100, 300, 200, 100]])
    assert r["proposals"] == [] and r["declined"] == []


def test_child_canvas_needs_a_layer_that_never_reaches_its_box():
    # Canvas coordinates at the first keyframe, but the layer then comes within 14 px of its box.
    pos = an((0, 2, [500, 450, 0], [450, 440, 0]))
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 200, 100, pos, [100, 50, 0])])
    r = detect(dsl(g), ["u1"], [B])
    assert r["proposals"] == [] and r["declined"] == []


def test_rotated_url_sibling_does_not_block_a_layer_edit():
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0],
            [img("a", "u1", 200, 100, [400, 400, 0], [100, 50, 0]), img("r", "u2", 100, 100, [10, 10, 0], [50, 50, 0])])
    r = detect(dsl(g), ["u1", "u2"], [B, [10, 10, 100, 100]], layer_rotations=[0, 15])
    assert edits(r) == [("a", "child_canvas_tl", [40.0, 30.0])]


def test_rotated_url_child_blocks_a_group_edit():
    d = _framed_pair([300, 300, 0], [200, 150, 0], img("r", "u3", 100, 100, [10, 10, 0], [50, 50, 0]))
    r = detect(d, ["u1", "u2", "u3"], [B2, B3, [10, 10, 100, 100]], layer_rotations=[0, 0, 15])
    assert r["proposals"] == []
    assert [(x["layer"], x["reason"], x["layers"]) for x in r["declined"]] == [("g", "unbound_children", ["r"])]


def test_small_icon_without_an_offset_row_is_still_repaired():
    # A 20x20 icon written by its top-left under a centre anchor rests 14 px off: no offset row.
    r = detect(dsl(img("icon", "u1", 20, 20, [100, 100, 0], [10, 10, 0])), ["u1"], [[100, 100, 20, 20]])
    assert r["offset"] == [] and edits(r) == [("icon", "anchor_pair_tl", [10.0, 10.0])]


# --- synthetic fixture cases (tests/fixtures/layout_offset/) -------------------------

def _fixture(name):
    fx = json.loads((FIXTURES / f"{name}.json").read_text())
    rq = fx["request"]
    kw = dict(layer_urls=rq["layer_urls"], layer_positions=rq["layer_positions"], canvas_size=rq["canvas_size"])
    return fx["dsl"], kw


def _ordinary(d):
    """Particle Layers keep their own schema (the particle pipeline validates this view)."""
    return {"meta": d["meta"], "layers": [n for n in d["layers"] if n.get("type") != "particle"]}


@pytest.mark.parametrize("name, expected, declined, skipped", [
    # Three children of a group translated by (100, 200), written in canvas coordinates.
    ("group_children_in_canvas_coordinates",
     [("card", "child_canvas"), ("badge", "child_canvas"), ("title", "child_canvas")], [], []),
    # A root layer positioned by its box centre under a low anchor, 80 px off.
    ("centre_position_under_low_anchor_tilting", [("figure", "anchor_pair_centre")], [], []),
    # No per-group rollback (rolled_back stays empty): the child_canvas edit is
    # declined up front because its bound sibling (diver) is explained by
    # nothing and never reaches its box.
    ("child_canvas_declined_for_unexplained_sibling", [], [("swimmer", "sibling_unexplained")], []),
    # Under a group never authored at rotation 0: skipped before any rule
    # (not declined for its box running off the canvas).
    ("rocking_group_never_at_rest_child_skipped", [], [], [("toy", "parent_frame")]),
    # Passes within a few px of its box, no mispairing witness.
    ("near_miss_without_witness_untouched", [], [], []),
])
def test_fixture_cases(name, expected, declined, skipped):
    d, kw = _fixture(name)
    snapshot = json.dumps(d, sort_keys=True)
    r = detect_layout_offsets(d, **kw)
    assert json.dumps(d, sort_keys=True) == snapshot
    assert [(p["layer"], p["rule"]) for p in r["proposals"]] == expected
    assert declines(r) == declined and r["rolled_back"] == []
    assert [(s["layer"], s["reason"]) for s in r.get("skipped_layers", [])] == skipped
    if expected:
        fixed = apply_proposals(d, r)
        validate_animation_schema(copy.deepcopy(fixed))
        again = detect_layout_offsets(fixed, **kw)
        assert again["proposals"] == [] and set(r["would_fix"]).isdisjoint(again["unresolved"])
    fields = log_fields(r)
    json.dumps(fields)  # loggable


_EXPECTED = {p.stem: json.loads(p.read_text()).get("expected") for p in FIXTURES.glob("*.json")}
# The natural_size_* fixtures (expected.size_edits, request.image_sizes) have their own test below.
NEW_FIXTURES = sorted(n for n, e in _EXPECTED.items() if e is not None and "size_edits" not in e)
SIZE_FIXTURES = sorted(n for n, e in _EXPECTED.items() if e is not None and "size_edits" in e)


def test_all_new_fixtures_are_collected():
    assert len(NEW_FIXTURES) == 16 and len(SIZE_FIXTURES) == 5


@pytest.mark.parametrize("name", NEW_FIXTURES)
def test_reference_fixture_matches_its_expected(name):
    fx = json.loads((FIXTURES / f"{name}.json").read_text())
    d, kw = _fixture(name)
    expected = fx["expected"]
    snapshot = json.dumps(d, sort_keys=True)
    r = detect_layout_offsets(d, **kw)
    assert json.dumps(d, sort_keys=True) == snapshot, "input mutated"
    assert [(p["layer"], p["rule"]) for p in r["proposals"]] == [(e["layer"], e["rule"]) for e in expected["edits"]]
    for got, want in zip(r["proposals"], expected["edits"]):
        assert abs(got["delta"][0] - want["delta"][0]) <= 0.01 and abs(got["delta"][1] - want["delta"][1]) <= 0.01
        if "fixes" in want:
            assert got["fixes"] == want["fixes"]
    assert [{"layer": x["layer"], "reason": x["reason"]} for x in r["declined"]] == expected["declined"]
    assert sorted(row["id"] for row in r["offset"] if row["kind"] == "image" and row["min_px"] > 20) == \
        expected["never_reaching_before"]
    assert sorted(r["unresolved"]) == expected["never_reaching_after"]
    if r["proposals"]:
        fixed = apply_proposals(d, r)
        validate_animation_schema(_ordinary(copy.deepcopy(fixed)))
        again = detect_layout_offsets(fixed, **kw)
        assert again["proposals"] == []
        assert sorted(again["unresolved"]) == expected["never_reaching_after"]
    json.dumps(log_fields(r))


# --- natural size (layer written at its image's pixel size) ---------------------------

def _rest_errors(d, kw):
    """Rest error of each bound image against its box (what the fixtures' rest_error_* hold)."""
    binds, _ = _bindings(kw["layer_urls"], kw["layer_positions"], kw.get("layer_rotations") or [],
                         tuple(kw["canvas_size"]))
    model = _Model(d, binds, [], float(d["meta"]["duration"]))
    return {nid: model.best_error(nid)[0] for nid in model.binds}


def _close(got, want, tol=0.01):
    return len(got) == len(want) and all(abs(a - b) <= tol for a, b in zip(got, want))


@pytest.mark.parametrize("name", SIZE_FIXTURES)
def test_size_fixture_matches_its_expected(name):
    fx = json.loads((FIXTURES / f"{name}.json").read_text())
    rq, d, expected = fx["request"], fx["dsl"], fx["expected"]
    kw = dict(layer_urls=rq["layer_urls"], layer_positions=rq["layer_positions"], canvas_size=rq["canvas_size"],
              layer_rotations=rq.get("layer_rotations") or [], image_sizes=rq["image_sizes"])
    snapshot = json.dumps(d, sort_keys=True)
    r = detect_layout_offsets(d, **kw)
    assert json.dumps(d, sort_keys=True) == snapshot, "input mutated"
    fits = [p for p in r["proposals"] if p["rule"] == "natural_size"]
    rest = [p for p in r["proposals"] if p["rule"] != "natural_size"]
    assert r["proposals"] == fits + rest  # size proposals come first
    assert [p["layer"] for p in fits] == [e["layer"] for e in expected["size_edits"]]
    for got, want in zip(fits, expected["size_edits"]):
        assert got["size_from"] == want["size_from"] and got["size"] == want["size_to"]
        assert _close(got["anchor"], want["anchor_to"]) and _close(got["delta"], want["delta"])
        assert got["fixes"] == [got["layer"]]
        assert kw["layer_urls"][got["idx"]] == node_of(d, got["layer"])["asset"]["url"]
    assert [(p["layer"], p["rule"]) for p in rest] == [(e["layer"], e["rule"]) for e in expected["edits"]]
    for got, want in zip(rest, expected["edits"]):
        assert _close(got["delta"], want["delta"])
    assert [{"layer": x["layer"], "reason": x["reason"]} for x in r["declined"]] == expected["declined"]
    assert r["would_fix"] == list(dict.fromkeys(n for p in r["proposals"] for n in p["fixes"]))
    before = _rest_errors(d, kw)
    for layer, err in expected["rest_error_before"].items():
        assert abs(before[layer] - err) <= 0.1
    fixed = apply_proposals(d, r)
    validate_animation_schema(_ordinary(copy.deepcopy(fixed)))
    after = _rest_errors(fixed, kw)
    for layer, err in expected["rest_error_after"].items():
        assert abs(after[layer] - err) <= 0.1, (layer, after[layer], err)
    again = detect_layout_offsets(fixed, **kw)
    assert again["proposals"] == [] and again["declined"] == []
    json.dumps(log_fields(r))


NAT = [400, 200]  # pixel size of u1 in the synthetic cases: twice the size of B


def fits_of(report):
    return [(p["layer"], p["size_from"], p["size"], p["anchor"], p["delta"])
            for p in report["proposals"] if p["rule"] == "natural_size"]


def node_of(d, layer_id):
    def find(layers):
        for n in layers:
            if n["id"] == layer_id:
                return n
            hit = find(n.get("children") or [])
            if hit is not None:
                return hit
        return None
    return find(d["layers"])


def test_natural_size_tl_tl_with_a_centre_anchor():
    # 400x200 at the box top-left under its centre anchor; the box is 200x100.
    d = dsl(img("a", "u1", 400, 200, [600, 500, 3], [200, 100, 0]))
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [100, 50], [-100.0, -50.0])]
    assert r["proposals"][0]["idx"] == 0 and r["would_fix"] == ["a"] and r["unresolved"] == []
    fixed, _ = settled(d, ["u1"], [B], r, image_sizes=[NAT])
    n = node_of(fixed, "a")
    assert (n["width"], n["height"]) == (200, 100) and isinstance(n["width"], int)
    assert n["anchor"]["value"] == [100, 50, 0]  # anchor scaled with the size, z untouched
    assert n["position"]["value"] == [500, 450, 3]
    assert n["asset"]["width"] == 200 and n["asset"]["height"] == 100  # the asset size the model wrote follows


def test_natural_size_centre_x_tl_y():
    # Top-left anchor: x puts the layer's middle on the box's middle, y is the box top edge.
    d = dsl(img("a", "u1", 400, 200, [300, 400, 0], [0, 0, 0]))
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [0, 0], [100.0, 0.0])]
    fixed, _ = settled(d, ["u1"], [B], r, image_sizes=[NAT])
    assert position_of(fixed, "a")["value"] == [400, 400, 0]


def test_natural_size_free_x_centre_y_shifts_the_moving_track():
    # y is the box middle (constant), x slides across: the shift keeps the centre path.
    pos = an((0, 2, [100, 350, 0], [900, 350, 0]), (2, 4, [900, 350, 0], [500, 350, 0]))
    d = dsl(img("a", "u1", 400, 200, pos, [0, 0, 0]))
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [0, 0], [100.0, 50.0])]
    fixed, _ = settled(d, ["u1"], [B], r, image_sizes=[NAT])
    curves = position_of(fixed, "a")["animation"]
    assert [(c["start"], c["end"]) for c in curves] == [([200, 400, 0], [1000, 400, 0]), ([1000, 400, 0], [600, 400, 0])]
    assert [c["t"] for c in curves] == [[0, 2], [2, 4]]


def test_natural_size_inside_a_translated_group():
    g = grp("g", 0, 0, [60, 20, 0], [0, 0, 0], [img("a", "u1", 400, 200, [540, 480, 0], [200, 100, 0])])
    d = dsl(g)
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [100, 50], [-100.0, -50.0])]
    fixed, _ = settled(d, ["u1"], [B], r, image_sizes=[NAT])
    assert position_of(fixed, "a")["value"] == [440, 430, 0] and position_of(fixed, "g")["value"] == [60, 20, 0]


def test_natural_size_is_idempotent_and_needs_image_sizes():
    # The layer's middle on the box's middle under a top-left anchor.
    d = dsl(img("a", "u1", 400, 200, [300, 350, 0], [0, 0, 0]))
    without = detect(d, ["u1"], [B])  # exactly as before the size stage
    assert without["proposals"] == [] and without["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch"}]
    assert detect(d, ["u1"], [B], image_sizes=[]) == without
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert [p["rule"] for p in r["proposals"]] == ["natural_size"]
    fixed = apply_proposals(d, r)
    again = detect(fixed, ["u1"], [B], image_sizes=[NAT])
    assert again["proposals"] == [] and again["declined"] == [] and "skipped_layers" not in again
    assert apply_proposals(fixed, again) == fixed


# Base of the guard cases: a 400x200 image under a top-left anchor, its middle on
# the middle of B (fitted as centre/centre when nothing else is wrong).
def _middle(**kw):
    n = img("a", "u1", 400, 200, [300, 350, 0], [0, 0, 0])
    n.update(kw)
    return n


def test_natural_size_base_of_the_guard_cases_is_fitted():
    r = detect(dsl(_middle()), ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [0, 0], [100.0, 50.0])]


def _with_child():
    a = _middle()
    label = txt("label", [10, 10, 0])
    label["parent"] = "a"
    a["children"] = [label]
    return a


def _scaled_group():
    return grp("g", 0, 0, [0, 0, 0], [0, 0, 0], [_middle()], scale=st([1.5, 1.5, 1]))


@pytest.mark.parametrize("layer, box, sizes, skipped", [
    # not the image's pixel size
    (_middle, B, [[420, 210]], {"layer": "a", "reason": "size_mismatch", "detail": "not_natural_size"}),
    # box aspect 200x120 against 400x200
    (_middle, [400, 400, 200, 120], [NAT], {"layer": "a", "reason": "size_mismatch", "detail": "aspect_differs"}),
    (_with_child, B, [NAT], {"layer": "a", "reason": "size_mismatch", "detail": "has_children"}),
    # box partly off canvas
    (lambda: img("a", "u1", 400, 200, [800, 350, 0], [0, 0, 0]), [900, 400, 200, 100], [NAT],
     {"layer": "a", "reason": "size_mismatch", "detail": "box_outside_canvas"}),
    # x is the box middle, y is constant and explained by nothing
    (lambda: img("a", "u1", 400, 200, [300, 777, 0], [0, 0, 0]), B, [NAT],
     {"layer": "a", "reason": "size_mismatch", "detail": "placement_unexplained"}),
    # both axes move, neither is aligned with the box
    (lambda: img("a", "u1", 400, 200, an((0, 4, [100, 100, 0], [900, 900, 0])), [0, 0, 0]), B, [NAT],
     {"layer": "a", "reason": "size_mismatch", "detail": "placement_unexplained"}),
    (lambda: _middle(anchor=an((0, 4, [0, 0, 0], [10, 0, 0]))), B, [NAT],
     {"layer": "a", "reason": "anchor_not_static"}),
    (_scaled_group, B, [NAT], {"layer": "a", "reason": "parent_frame"}),
    (_middle, B, [None], {"layer": "a", "reason": "size_mismatch", "detail": "no_image_size"}),
], ids=["not_natural_size", "aspect_differs", "has_children", "box_outside_canvas", "constant_axis_unexplained",
        "both_axes_free", "animated_anchor", "ancestor_not_identity", "image_size_unknown"])
def test_natural_size_guards(layer, box, sizes, skipped):
    d = dsl(layer())
    r = detect(d, ["u1"], [box], image_sizes=sizes)
    assert r["proposals"] == [] and r["declined"] == [] and r["would_fix"] == []
    assert skipped in r["skipped_layers"]


def test_natural_size_already_fitted_by_scale_is_left_alone():
    # 200x100 image shown at 0.5 from its top-left covers its 100x50 box exactly.
    a = img("a", "u1", 200, 100, [400, 400, 0], [0, 0, 0], scale=st([0.5, 0.5, 1]))
    r = detect(dsl(a), ["u1"], [[400, 400, 100, 50]], image_sizes=[[200, 100]])
    assert r["proposals"] == [] and r["declined"] == [] and "skipped_layers" not in r  # placed


def test_natural_size_already_fitted_by_scale_under_a_centre_anchor_is_left_alone():
    # Same fit about the centre: unexplained by the offset rules, fitted_by_scale for the size stage.
    a = img("a", "u1", 400, 200, [500, 450, 0], [200, 100, 0], scale=st([0.5, 0.5, 1]))
    r = detect(dsl(a), ["u1"], [B], image_sizes=[NAT])
    assert r["proposals"] == []
    assert r["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch", "detail": "fitted_by_scale"}]


# --- addendum (review counter-examples) ----------------------------------------------

def test_natural_size_scale_fitting_one_axis_only_is_left_alone():
    # 200x200 image, 150x143 box, uniform 0.75: the width is fitted through the scale.
    a = img("a", "u1", 200, 200, [475, 471.5, 0], [100, 100, 0], scale=st([0.75, 0.75, 1]))
    r = detect(dsl(a), ["u1"], [[400, 400, 150, 143]], image_sizes=[[200, 200]])
    assert r["proposals"] == [] and r["declined"] == []
    assert r["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch", "detail": "fitted_by_scale"}]


def test_natural_size_scale_never_at_one_is_left_alone():
    # 300x150 image, 198x99 box (ratio 0.66), the scale pulses 0.62 <-> 0.70 and never sits at 1.
    pulse = an((0, 1, [0.62, 0.62, 1], [0.70, 0.70, 1]), (1, 2, [0.70, 0.70, 1], [0.62, 0.62, 1]))
    a = img("a", "u1", 300, 150, [499, 449.5, 0], [150, 75, 0], scale=pulse)
    r = detect(dsl(a), ["u1"], [[400, 400, 198, 99]], image_sizes=[[300, 150]])
    assert r["proposals"] == [] and r["declined"] == []
    assert r["skipped_layers"] == [{"layer": "a", "reason": "size_mismatch", "detail": "fitted_by_scale"}]


def test_natural_size_url_used_by_two_layers_is_left_alone():
    # The main copy sits on its box; a glow copy of the same image stays at full size behind it.
    main = img("a", "u1", 200, 100, [500, 450, 1], [100, 50, 0])
    glow = img("glow", "u1", 400, 200, [500, 450, 0], [200, 100, 0])
    r = detect(dsl(glow, main), ["u1"], [B], image_sizes=[NAT])
    assert r["proposals"] == [] and r["declined"] == []
    assert r["skipped_layers"] == [{"layer": "glow", "reason": "size_mismatch", "detail": "url_used_twice"}]


def test_natural_size_background_bleeding_past_the_canvas_is_left_alone():
    # Full-canvas box 750x1334, the 900x1600 image kept at full size so it can pan 55 px.
    canvas = [750, 1334]
    bg = img("bg", "u1", 900, 1600, an((0, 4, [347.5, 667, 0], [402.5, 667, 0])), [450, 800, 0])
    d = {"meta": {"duration": D, "fps": 30, "width": 750, "height": 1334}, "layers": [bg]}
    r = detect_layout_offsets(d, layer_urls=["u1"], layer_positions=[[0, 0, 750, 1334]], canvas_size=canvas,
                              image_sizes=[[900, 1600]])
    assert r["proposals"] == [] and r["declined"] == []
    assert r["skipped_layers"] == [{"layer": "bg", "reason": "size_mismatch", "detail": "covers_canvas"}]


def test_natural_size_figure_standing_on_the_bottom_edge():
    # 200x400 figure under a bottom-centre anchor for a 100x200 box: its feet on the
    # box's bottom edge (y 500), breathing up 8 px once. Read as br: the feet stay.
    breath = an((0, 1.5, [450, 500, 0], [450, 500, 0]), (1.5, 2, [450, 500, 0], [450, 492, 0]),
                (2, 2.5, [450, 492, 0], [450, 500, 0]), (2.5, 4, [450, 500, 0], [450, 500, 0]))
    box = [400, 300, 100, 200]
    d = dsl(img("fig", "u1", 200, 400, breath, [100, 400, 0]))
    r = detect(d, ["u1"], [box], image_sizes=[[200, 400]])
    assert fits_of(r) == [("fig", [200, 400], [100, 200], [50, 200], [0.0, 0.0])]
    fixed, _ = settled(d, ["u1"], [box], r, image_sizes=[[200, 400]])
    n = node_of(fixed, "fig")
    rest_y = n["position"]["animation"][0]["start"][1]
    assert rest_y - n["anchor"]["value"][1] + n["height"] == box[1] + box[3]  # bottom edge on the box's


def test_natural_size_float_peak_does_not_steal_the_alignment():
    # Middle on the box's middle at rest (y 350); a float down to y 400 touches the
    # top-left reading only at its peak. The held position decides: centre.
    float_ = an((0, 1.8, [300, 350, 0], [300, 350, 0]), (1.8, 2, [300, 350, 0], [300, 400, 0]),
                (2, 2.2, [300, 400, 0], [300, 350, 0]), (2.2, 4, [300, 350, 0], [300, 350, 0]))
    d = dsl(img("a", "u1", 400, 200, float_, [0, 0, 0]))
    r = detect(d, ["u1"], [B], image_sizes=[NAT])
    assert fits_of(r) == [("a", [400, 200], [200, 100], [0, 0], [100.0, 50.0])]
    fixed, _ = settled(d, ["u1"], [B], r, image_sizes=[NAT])
    kw = dict(layer_urls=["u1"], layer_positions=[B], canvas_size=[W, H])
    assert _rest_errors(fixed, kw)["a"] < 0.01  # rest pose exactly on the box


def _group_with_a_natural_size_child():
    """Group frame top-left written under a centre anchor; a and b are correct in
    the intended frame, c is its 200x100 image's size for a 100x50 box (top-left
    aligned in the intended frame, so readable only once the group is repaired)."""
    c = img("c", "u3", 200, 100, [350, 70, 0], [100, 50, 0])
    return _framed_pair([300, 300, 0], [200, 150, 0], c)


def test_natural_size_child_of_a_repaired_group_is_fitted_in_the_same_call():
    d = _group_with_a_natural_size_child()
    urls, boxes, sizes = ["u1", "u2", "u3"], [B2, B3, [550, 320, 100, 50]], [[200, 100], [200, 100], [200, 100]]
    r = detect(d, urls, boxes, image_sizes=sizes)
    assert [(p["layer"], p["rule"]) for p in r["proposals"]] == [("g", "group_anchor_pair_tl"), ("c", "natural_size")]
    assert r["proposals"][0]["fixes"] == ["a", "b"] and r["proposals"][0]["delta"] == [200.0, 150.0]
    assert fits_of(r) == [("c", [200, 100], [100, 50], [50, 25], [-50.0, -25.0])]
    assert r["would_fix"] == ["a", "b", "c"] and r["unresolved"] == [] and "skipped_layers" not in r
    fixed, _ = settled(d, urls, boxes, r, image_sizes=sizes)
    assert position_of(fixed, "c")["value"] == [300, 45, 0]
    without = detect(d, urls, boxes)  # without image sizes c blocks the group rule, as before
    assert without["proposals"] == []


def test_group_rule_still_needs_children_the_size_of_their_boxes_with_image_sizes():
    # As test_group_rule_needs_children_the_size_of_their_boxes: a is sized through its scale,
    # so it neither rides along nor lets the group move.
    d = _framed_pair([300, 300, 0], [200, 150, 0])
    a = d["layers"][0]["children"][0]
    a.update(width=400, height=200, scale=st([0.5, 0.5, 1]))
    r = detect(d, ["u1", "u2"], [B2, B3], image_sizes=[[400, 200], [200, 100]])
    assert r["proposals"] == []
    assert {"layer": "a", "reason": "size_mismatch", "detail": "fitted_by_scale"} in r["skipped_layers"]


def test_natural_size_rotated_url_is_not_judged():
    r = detect(dsl(_middle()), ["u1"], [B], image_sizes=[NAT], layer_rotations=[15])
    assert r["proposals"] == [] and r["checked_images"] == 0 and r["skipped_rotated_urls"] == 1


def test_natural_size_then_offset_rules_on_the_fitted_copy():
    # a is fitted; b (box size, written by its top-left under a centre anchor) is shifted.
    a = img("a", "u1", 400, 200, [600, 500, 0], [200, 100, 0])
    b = img("b", "u2", 200, 100, [400, 600, 0], [100, 50, 0])
    urls, boxes, sizes = ["u1", "u2"], [B, [400, 600, 200, 100]], [NAT, [200, 100]]
    d = dsl(a, b)
    r = detect(d, urls, boxes, image_sizes=sizes)
    assert [(p["layer"], p["rule"]) for p in r["proposals"]] == [("a", "natural_size"), ("b", "anchor_pair_tl")]
    assert r["would_fix"] == ["a", "b"] and r["unresolved"] == []
    settled(d, urls, boxes, r, image_sizes=sizes)


def test_apply_in_place_carries_the_size_fit_all_or_nothing():
    d = dsl(img("a", "u1", 400, 200, [600, 500, 0], [200, 100, 0]), img("b", "u2", 200, 100, [400, 600, 0], [100, 50, 0]))
    r = detect(d, ["u1", "u2"], [B, [400, 600, 200, 100]], image_sizes=[NAT, [200, 100]])
    before = json.dumps(d, sort_keys=True)
    asset, scale = d["layers"][0]["asset"], d["layers"][0]["scale"]

    def refuse(_):
        raise ValueError("check failed")
    with pytest.raises(ValueError):
        apply_proposals_in_place(d, r, check=refuse)
    assert json.dumps(d, sort_keys=True) == before
    assert apply_proposals_in_place(d, r) == r["proposals"]
    assert d == apply_proposals(json.loads(before), r)
    a = d["layers"][0]
    assert (a["width"], a["height"], a["anchor"]["value"], a["position"]["value"]) == (200, 100, [100, 50, 0], [500, 450, 0])
    assert a["asset"] is asset and (asset["width"], asset["height"]) == (200, 100)
    assert a["scale"] is scale  # only the fitted fields are replaced


# --- pipeline ---------------------------------------------------------------------


def test_warning_counts_a_fitted_and_shifted_layer_once():
    from kiwibeat.core.response_warnings import layer_positions_corrected_warning
    warning = layer_positions_corrected_warning([
        {"layer": "a", "rule": "natural_size", "idx": 0, "size_from": [400, 200], "size": [200, 100],
         "anchor": [100, 50], "delta": [-100.0, -50.0], "fixes": ["a"]},
        {"layer": "a", "rule": "axis_x_tl", "idx": 0, "delta": [10.0, 0.0], "fixes": ["a"]},
        {"layer": "b", "rule": "anchor_pair_tl", "idx": 1, "delta": [100.0, 50.0], "fixes": ["b"]},
    ], stage="postprocess")
    assert warning["count"] == 2 and [(r["layer_id"], r["rule"]) for r in warning["layers"]] == [
        ("a", "natural_size"), ("a", "axis_x_tl"), ("b", "anchor_pair_tl")]
    assert warning["layers"][0] == {"layer_id": "a", "rule": "natural_size", "size_from": [400, 200],
                                    "size_to": [200, 100], "delta": [-100.0, -50.0]}
    assert warning["message"].startswith("2 layer(s) did not match layer_positions in position or size")


def _meta(url, w=None, h=None):
    return LayerSplitResult(url=url, extra={} if w is None else {"image_width": w, "image_height": h})


def test_image_sizes_follow_the_meta_of_the_same_url():
    from kiwibeat.pipelines.postprocessing import _image_sizes
    inp = AgentInput(text="t", layer_urls=["u1", "u2", "u1"], layer_positions=[B, B, B], canvas_size=(W, H))
    aligned = [_meta("u1", 400, 200), _meta("u2"), _meta("u1", 400, 200)]
    assert _image_sizes(inp, aligned) == [[400.0, 200.0], None, [400.0, 200.0]]
    # Not index-aligned: by URL, only when every meta of that URL reads the same size.
    assert _image_sizes(inp, [_meta("u2", 90, 90), _meta("u1", 400, 200), _meta("u1", 400, 200)]) == [
        [400.0, 200.0], [90.0, 90.0], [400.0, 200.0]]
    assert _image_sizes(inp, [_meta("u2", 90, 90), _meta("u1", 400, 200), _meta("u1", 401, 200)])[0] is None
    assert _image_sizes(inp, [_meta("u2", 90, 90), _meta("u1", 400, 200), _meta("u1")])[0] is None
    assert _image_sizes(inp, [_meta("u1", 0, 200), _meta("u2", 90, -1), _meta("u1", 400, None)]) == [None, None, None]
    assert _image_sizes(inp, ()) == []


def test_default_mode_is_repair():
    assert AgentConfig().layout_offset_mode == "repair"


@pytest.mark.parametrize("raw, mode", [(None, "repair"), ("off", "off"), ("log", "log"), ("repair", "repair"),
                                       (" LOG ", "log"), ("garbage", "repair"), ("", "repair")])
def test_layout_offset_mode_env(monkeypatch, raw, mode):
    if raw is None:
        monkeypatch.delenv("KIWIBEAT_LAYOUT_OFFSET_MODE", raising=False)
    else:
        monkeypatch.setenv("KIWIBEAT_LAYOUT_OFFSET_MODE", raw)
    assert load_config().layout_offset_mode == mode


# --- particle pipeline: ordinary layers repaired, emitters byte-identical --------------


# --- overlap warnings are re-derived from the repaired layout ---------------------------

class _OverlapReport:
    def __init__(self, violations):
        self.violations = violations

    def log_fields(self):
        return {"violation_count": len(self.violations)}


@pytest.mark.parametrize("violations", [[], [{"rule": "image", "coverer_id": "b", "coverer_idx": 1, "covered_id": "a",
                                              "covered_idx": 0, "ratio": 0.8, "label": "b 盖住了a约 80%"}]])
def test_overlap_warning_is_rederived_after_a_repair(monkeypatch, violations):
    from kiwibeat.pipelines import postprocessing
    from kiwibeat.core.response_warnings import layout_overlap_warning
    monkeypatch.setattr(postprocessing, "check_layout_overlap", lambda *a, **k: _OverlapReport(violations))
    stale = layout_overlap_warning(_OverlapReport([{"label": "old"}, {"label": "old2"}]),
                                   stage="validate_dsl", reason="attempts_exhausted")
    other = {"code": "svg_layers_removed"}
    warnings = [other, stale]
    postprocessing.recheck_overlap_warnings(warnings, dsl(), [], [], trace_id="t", pipeline="p")
    if violations:
        assert warnings[0] is other and warnings[1]["violation_count"] == 1
        assert (warnings[1]["stage"], warnings[1]["reason"]) == ("validate_dsl", "attempts_exhausted")
        assert "image [1] b covers about 80% of image [0] a" in warnings[1]["message"]
    else:
        assert warnings == [other]


def test_overlap_recheck_failure_keeps_the_warning(monkeypatch):
    from kiwibeat.pipelines import postprocessing

    def boom(*a, **k):
        raise RuntimeError("bug")
    monkeypatch.setattr(postprocessing, "check_layout_overlap", boom)
    warnings = [{"code": "layout_overlap_unresolved", "stage": "validate_dsl", "reason": "attempts_exhausted"}]
    postprocessing.recheck_overlap_warnings(warnings, dsl(), [], [], trace_id="t", pipeline="p")
    assert warnings == [{"code": "layout_overlap_unresolved", "stage": "validate_dsl", "reason": "attempts_exhausted"}]
