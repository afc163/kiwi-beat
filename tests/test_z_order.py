"""Tied sibling z separation and the layer order observation log."""

from __future__ import annotations

import copy
import json
import logging
import random

import pytest

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.types import AgentInput
from kiwibeat.core.validators.z_order import initial_z, layer_order_report, separate_tied_z, tied_layer_count


def _layer(lid, z, **extra):
    return {"id": lid, "type": "layer", "position": {"a": False, "value": [10, 20, z]}, **extra}


def _group(lid, z, children):
    return {"id": lid, "type": "null", "position": {"a": False, "value": [0, 0, z]}, "children": children}


def _order(siblings, key):
    """Sibling ids bottom to top: by (z, array index), or by (z, id) as a player that breaks z ties by id does."""
    items = list(enumerate(siblings))
    if key == "index":
        items.sort(key=lambda item: (initial_z(item[1]), item[0]))
    else:
        items.sort(key=lambda item: (initial_z(item[1]), item[1]["id"]))
    return [layer["id"] for _, layer in items]


def _sibling_lists(layers):
    yield layers
    for layer in layers:
        yield from _sibling_lists(layer.get("children") or [])


def _ties(dsl):
    return [[initial_z(layer) for layer in siblings] for siblings in _sibling_lists(dsl["layers"])
            if len({initial_z(layer) for layer in siblings}) != len(siblings)]


def _events(caplog, name):
    out = []
    for record in caplog.records:
        try:
            payload = json.loads(record.getMessage())
        except (TypeError, ValueError):
            continue
        if payload.get("event") == name:
            out.append(payload)
    return out


# ------------------------------------------------------------------ unit


def test_root_and_children_ties_keep_the_converter_order():
    dsl = {"layers": [
        _layer("a", 0), _layer("b", 0), _layer("solo", 5),
        _group("g", 0, [_layer("c1", 2), _layer("c2", 1), _layer("c3", 2), _layer("c4", 3)]),
        _layer("d", 0),
    ]}
    before = copy.deepcopy(dsl)
    expected = [_order(siblings, "index") for siblings in _sibling_lists(before["layers"])]

    audit = separate_tied_z(dsl)

    assert [_order(siblings, "index") for siblings in _sibling_lists(dsl["layers"])] == expected
    assert _ties(dsl) == []
    # First of each tie keeps its z; unique z values are untouched.
    assert [initial_z(layer) for layer in dsl["layers"]] == [0, 0.001, 5, 0.002, 0.003]
    assert [initial_z(child) for child in dsl["layers"][3]["children"]] == [2, 1, 2.001, 3]
    assert dsl["layers"][2] == before["layers"][2]
    assert dsl["layers"][3]["children"][1] == before["layers"][3]["children"][1]
    assert dsl["layers"][3]["children"][3] == before["layers"][3]["children"][3]
    assert [(row["layer_id"], row["from_z"], row["to_z"]) for row in audit] == [
        ("b", 0, 0.001), ("g", 0, 0.002), ("d", 0, 0.003), ("c3", 2, 2.001)]


def test_45_tied_layers_between_one_and_two_stay_distinct_after_rounding():
    dsl = {"layers": [_layer(f"x{i:02d}", 1) for i in range(45)] + [_layer("top", 2), _layer("bottom", 0)]}
    separate_tied_z(dsl)
    zs = [initial_z(layer) for layer in dsl["layers"][:45]]
    assert zs[0] == 1 and all(1 <= z < 2 for z in zs)
    assert zs == sorted(zs) and len(set(zs)) == 45
    assert all(round(z, 6) == z for z in zs)
    assert [initial_z(layer) for layer in dsl["layers"][45:]] == [2, 0]


def test_narrow_gap_uses_more_decimals_but_never_reties():
    dsl = {"layers": [_layer(f"x{i:02d}", 1) for i in range(45)] + [_layer("top", 1.00001)]}
    separate_tied_z(dsl)
    zs = [initial_z(layer) for layer in dsl["layers"]]
    assert zs[0] == 1 and zs[-1] == 1.00001
    assert all(a < b for a, b in zip(zs, zs[1:])) and len(set(zs)) == 46


@pytest.mark.parametrize("seed", range(8))
def test_id_tiebreak_order_matches_the_converter_order_after_separation(seed):
    rng = random.Random(seed)
    ids = [f"{rng.choice('abcdefgh')}{n}" for n in range(12)]
    rng.shuffle(ids)
    children = [_layer(f"child_{lid}", rng.choice([0, 1])) for lid in ids[:5]]
    dsl = {"layers": [_layer(lid, rng.choice([0, 0, 1, 2.5])) for lid in ids]
           + [_group("group", rng.choice([0, 1]), children)]}
    expected = [_order(siblings, "index") for siblings in _sibling_lists(dsl["layers"])]
    separate_tied_z(dsl)
    for siblings, order in zip(_sibling_lists(dsl["layers"]), expected):
        assert _order(siblings, "index") == order
        assert _order(siblings, "id") == order


def test_animated_position_moves_every_keyframe_and_keeps_tangents():
    animated = {"id": "b", "type": "layer", "position": {"a": True, "animation": [
        {"t": [0, 1], "start": [0, 0, 3], "end": [5, 5, 3], "easing": [0, 0, 1, 1],
         "in": [1, 2, 0.5], "out": [3, 4, 0.25]},
        {"t": [1, 2], "start": [5, 5, 3], "end": [0, 0, 4], "easing": [0, 0, 1, 1]},
    ]}}
    dsl = {"layers": [_layer("a", 3), animated, _layer("c", 9)]}
    separate_tied_z(dsl)
    curves = animated["position"]["animation"]
    assert [(c["start"], c["end"]) for c in curves] == [
        ([0, 0, 3.001], [5, 5, 3.001]), ([5, 5, 3.001], [0, 0, 4.001])]
    assert curves[0]["in"] == [1, 2, 0.5] and curves[0]["out"] == [3, 4, 0.25]


def test_shared_vectors_are_not_changed_through_another_layer():
    shared = [10, 20, 0]
    dsl = {"layers": [_layer("a", 0), _layer("b", 0)]}
    dsl["layers"][0]["position"]["value"] = shared
    dsl["layers"][1]["position"]["value"] = shared
    separate_tied_z(dsl)
    assert shared == [10, 20, 0]
    assert [initial_z(layer) for layer in dsl["layers"]] == [0, 0.001]


def test_locked_layers_stay_byte_identical_and_neighbours_move_around_them():
    dsl = {"layers": [_layer("a", 0), _layer("b", 0), _layer("lock", 0), _layer("c", 0), _layer("low", -1)]}
    locked_before = json.dumps(dsl["layers"][2], sort_keys=True)
    expected = _order(dsl["layers"], "index")
    audit = separate_tied_z(dsl, locked_ids={"lock"})
    assert json.dumps(dsl["layers"][2], sort_keys=True) == locked_before
    assert [initial_z(layer) for layer in dsl["layers"]] == [-0.002, -0.001, 0, 0.001, -1]
    assert _order(dsl["layers"], "index") == expected and _ties(dsl) == []
    assert "lock" not in [row["layer_id"] for row in audit]


def test_two_tied_locked_layers_are_left_alone():
    dsl = {"layers": [_layer("a", 0), _layer("lock1", 0), _layer("mid", 0), _layer("lock2", 0), _layer("e", 0)]}
    before = copy.deepcopy(dsl)
    separate_tied_z(dsl, locked_ids={"lock1", "lock2"})
    assert [initial_z(layer) for layer in dsl["layers"]] == [-0.001, 0, 0, 0, 0.001]
    # "mid" sits between the two locked layers: moving it would reorder.
    assert dsl["layers"][1:4] == before["layers"][1:4]


def test_particle_group_keeps_one_shared_z_and_moves_as_a_unit():
    dsl = {"layers": [_layer("img", 1), _layer("p1", 1), _layer("p2", 1), _layer("top", 1)]}
    audit = separate_tied_z(dsl, particle_groups=[["p1", "p2"]])
    assert [initial_z(layer) for layer in dsl["layers"]] == [1, 1.001, 1.001, 1.002]
    assert [row["layer_id"] for row in audit] == ["p1", "p2", "top"]
    assert tied_layer_count(dsl, particle_groups=[["p1", "p2"]]) == 0
    assert tied_layer_count(dsl) == 2


def test_particle_group_split_by_another_tied_layer_moves_at_its_first_slot():
    dsl = {"layers": [_layer("p1", 1), _layer("img", 1), _layer("p2", 1), _layer("other", 0)]}
    separate_tied_z(dsl, particle_groups=[["p1", "p2"]])
    # The effect takes p1's slot: both systems below "img".
    assert [initial_z(layer) for layer in dsl["layers"]] == [1, 1.001, 1, 0]


def test_second_call_changes_nothing():
    dsl = {"layers": [_layer("a", 0), _layer("lock1", 0), _layer("mid", 0), _layer("lock2", 0),
                      _layer("p1", 3), _layer("p2", 3), _group("g", 3, [_layer("c1", 0), _layer("c2", 0)])]}
    separate_tied_z(dsl, locked_ids={"lock1", "lock2"}, particle_groups=[["p1", "p2"]])
    after = copy.deepcopy(dsl)
    assert separate_tied_z(dsl, locked_ids={"lock1", "lock2"}, particle_groups=[["p1", "p2"]]) == []
    assert dsl == after


def test_no_ties_returns_empty_audit_and_leaves_the_dsl_unchanged():
    dsl = {"layers": [_layer("a", 0), _layer("b", 1), _group("g", 2, [_layer("c", 0), _layer("d", -1)])]}
    before = copy.deepcopy(dsl)
    assert separate_tied_z(dsl) == []
    assert dsl == before and tied_layer_count(dsl) == 0


@pytest.mark.parametrize("position", [
    {"a": False, "value": [1, 2]},
    {"a": False, "value": [1, 2, float("nan")]},
    {"a": True, "animation": [{"t": [0, 1], "start": [0, 0, 0], "end": [0, 0]}]},
    None,
])
def test_unwritable_positions_never_move(position):
    odd = {"id": "odd", "type": "layer", "position": position}
    dsl = {"layers": [odd, _layer("b", 0)]}
    before = copy.deepcopy(odd)
    separate_tied_z(dsl)
    assert odd == before  # (the NaN is the same object, so equal)
    # Compared as z 0, it stays first; the writable one moves above it.
    assert initial_z(dsl["layers"][1]) == 0.001


def test_layer_order_report_counts_overlaps_and_inversions():
    urls = [f"https://x.test/{i}.png" for i in range(4)]
    dsl = {"layers": [
        {**_layer("u0", 2), "asset": {"source": "user", "url": urls[0]}},
        _group("g", 1, [{**_layer("u1", 0), "asset": {"source": "user", "url": urls[1]}}]),
        {**_layer("u2", 3), "asset": {"source": "user", "url": urls[2]}},
        {**_layer("u3", 0), "asset": {"source": "user", "url": urls[3]}},
    ]}
    boxes = [[0, 0, 100, 100], [96, 0, 100, 100], [50, 50, 100, 100], [0, 0, 100, 90]]
    report = layer_order_report(dsl, urls, boxes)
    # Overlaps > 4 px in both axes: (0,2), (0,3), (1,2), (2,3); (0,1) and (1,3) only share 4 px.
    assert report["overlap_pairs"] == 4
    # Front to back: u2 (z 3), u0 (z 2), g > u1 (z 1), u3 (z 0). u0 and u2 render
    # above u3 against the input order; u1 below u2 and u0 below u2 are in order.
    assert report["inverted"] == [[0, 3], [2, 3]] and report["inverted_pairs"] == 2
    assert report["unbound_count"] == 0 and report["positioned_count"] == 4


# --------------------------------------------------------------- pipelines

_URLS = [f"https://cdn.example.test/layer{i}.png" for i in range(3)]
_BOXES = [[0, 0, 100, 100], [50, 50, 100, 100], [300, 300, 50, 50]]


def test_switch_reads_the_environment(monkeypatch):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    monkeypatch.delenv("KIWIBEAT_SEPARATE_TIED_Z", raising=False)
    assert load_config().separate_tied_z and AgentConfig().separate_tied_z
    monkeypatch.setenv("KIWIBEAT_SEPARATE_TIED_Z", "0")
    assert not load_config().separate_tied_z


def test_duplicate_urls_skip_the_layer_order_check(tmp_path, monkeypatch, caplog):
    from kiwibeat.pipelines.postprocessing import observe_layer_order

    inp = AgentInput(text="t", layer_urls=[_URLS[0], _URLS[0]], layer_positions=[_BOXES[0], _BOXES[1]])
    with caplog.at_level(logging.INFO):
        observe_layer_order({"layers": []}, inp, trace_id="t", pipeline="p", tied_before=0)
    [checked] = _events(caplog, "layer_order_checked")
    assert checked["skipped"] == "duplicate_urls" and "overlap_pairs" not in checked


