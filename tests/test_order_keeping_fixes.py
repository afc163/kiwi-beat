"""Order keeping fixes: group repair, fallback, feedback, Ming error type."""

from __future__ import annotations

import copy
import random

import pytest

from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.source_layer_order import (
    restore_source_group_order,
    restore_source_layer_order,
)
from kiwibeat.core.validators.z_order import initial_z, keep_free_layer_slots, layer_z_snapshot, separate_tied_z

from .test_preserve_layer_order import _deco, _front_to_back, _group, _image, _particle_run, _static


def _src(i, z=None):
    """A restored-flow source layer S<i> (url u<i>)."""
    layer = _image(f"S{i}", f"u{i}", [0, 0, 10, 10], i if z is None else z)
    return layer


def _converter_order(layers):
    """Front-to-back ids in the paint order (``source_layer_order.paint_order``
    without clipping): (z, index) descending, children in front of their parent."""
    out = []
    for _, layer in sorted(enumerate(layers), key=lambda item: (initial_z(item[1]), item[0]), reverse=True):
        out.extend(_converter_order(layer.get("children") or []))
        out.append(layer["id"])
    return out


def _flow(dsl, n):
    dsl.setdefault("meta", {"duration": 2, "fps": 30, "width": 400, "height": 400})
    metas = [LayerSplitResult(url=f"u{i}") for i in range(n)]
    before = layer_z_snapshot(dsl)
    report = restore_source_layer_order(dsl, metas)
    validate_animation_schema(dsl)
    groups = restore_source_group_order(dsl, report)
    keep_free_layer_slots(dsl, report, before)
    return groups


def _sources(dsl):
    return [lid for lid in _converter_order(dsl["layers"]) if lid.startswith("S")]


def _tree(rng, lo, hi, depth, counter):
    """Siblings holding sources lo..hi-1 (contiguous runs only), groups left at random z."""
    out, i = [], lo
    while i < hi:
        if depth < 2 and hi - i >= 2 and rng.random() < 0.4:
            j = rng.randint(i + 1, min(hi, i + 4))
            counter[0] += 1
            out.append(_group(f"G{counter[0]}", rng.choice([0, 0, 0, 1, 3, 10, 0.5, -1, j - 1, i]),
                              _tree(rng, i, j, depth + 1, counter)))
            i = j
        else:
            out.append(_src(i, rng.choice([i, 0, 0, 2, 5, -1])))
            i += 1
    for _ in range(rng.choice([0, 0, 1, 2])):
        counter[1] += 1
        out.append(_deco(f"T{counter[1]}", rng.choice([0, 0.5, 2, 9, lo + 0.5])))
    order = rng.choice(["bottom_first", "top_first", "shuffled"])
    if order == "top_first":
        out.reverse()
    elif order == "shuffled":
        rng.shuffle(out)
    return out


# ------------------------------------------------------------------- A1


def test_a_group_tied_with_a_later_sibling_is_repaired():
    """On equal z the later sibling is in front (converter, separate_tied_z)."""
    dsl = {"layers": [_group("g", 0, [_src(1)]), _src(0, 0)]}
    assert _converter_order(dsl["layers"]) == ["S0", "S1", "g"]       # wrong before
    changes = _flow(dsl, 2)
    assert [(c["group_id"], c["before_z"], c["after_z"]) for c in changes] == [("g", 0, 1)]
    assert _sources(dsl) == ["S1", "S0"]


def test_every_group_is_placed_not_only_the_mismatched_one():
    """Partial repair left an untouched group on the wrong side of a moved one."""
    dsl = {"layers": [_src(0), _group("g1", 0, [_src(1), _src(2)]), _src(3), _group("g2", 0, [_src(4), _src(5)])]}
    changes = _flow(dsl, 6)
    assert {c["group_id"]: c["after_z"] for c in changes} == {"g1": 2, "g2": 5}
    assert _sources(dsl) == [f"S{i}" for i in reversed(range(6))]


def test_an_animated_group_moves_all_keyframes_z_together():
    group = _group("g", 0, [_src(1), _src(2)])
    group["position"] = {"a": True, "animation": [
        {"t": [0, 1], "start": [0, 0, 0], "end": [5, 5, 1], "easing": [0, 0, 1, 1]},
        {"t": [1, 2], "start": [5, 5, 1], "end": [0, 0, 1], "easing": [0, 0, 1, 1]}]}
    dsl = {"layers": [group, _src(0, 0), _src(3, 0)]}
    _flow(dsl, 4)
    zs = [curve[key][2] for curve in group["position"]["animation"] for key in ("start", "end")]
    assert zs == [2, 3, 3, 3] and _sources(dsl) == ["S3", "S2", "S1", "S0"]


@pytest.mark.parametrize("seed_base", [0, 10_000])
def test_contiguous_groups_are_always_ordered(seed_base):
    """Reviewer rate/fuzz scripts (before: 4-39% / 2-6% rejected): every
    answer whose groups hold contiguous source runs is ordered by z edits,
    in every array order; separate_tied_z keeps the result."""
    rejected = 0
    for seed in range(seed_base, seed_base + 600):
        rng = random.Random(seed)
        n = rng.randint(2, 7)
        dsl = {"layers": _tree(rng, 0, n, 0, [0, 0])}
        _flow(dsl, n)
        expected = [f"S{i}" for i in reversed(range(n))]
        rejected += _sources(dsl) != expected
        separate_tied_z(dsl)
        assert _sources(dsl) == expected or rejected
    assert rejected == 0


def test_only_interleaved_groups_still_fail():
    dsl = {"layers": [_group("pair", 5, [_src(0), _src(2)]), _src(1)]}
    report = _flow(dsl, 3)
    assert report == [{"restored": False, "reason": "group_order_requires_restructuring",
                       "groups": [{"group_id": "pair", "members": ["S0", "S2"], "between": ["S1"]}]}]


def test_a_legacy_repair_that_passed_is_reproduced_exactly():
    """Ming invariance: the pre-branch repair (group set to its max rank even
    when the tie already stacked right) still yields the identical DSL."""
    dsl = {"layers": [_src(0, 0), _group("g", 0, [_src(1)])]}
    report = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(2)], source_layout=True)
    changes = restore_source_group_order(dsl, report)
    assert changes == [{"group_id": "g", "before_z": 0, "after_z": 1, "source_z_range": [1, 1],
                        "restored": True, "reason": "source_subtree_order"}]
    assert dsl["layers"][1]["position"]["value"][2] == 1


# ------------------------------------------------------------------- A2


# ------------------------------------------------------------------- A3


# ------------------------------------------------------------------- A4


# ------------------------------------------------------------------- A5


# ------------------------------------------------------------------- A6


def test_one_effects_systems_stay_together_when_slots_are_kept():
    """review_order/repro_particle.py P2: two systems of one effect around an image."""
    def system(lid):
        return {"id": lid, "type": "particle", "position": _static([200, 200, 1])}

    dsl = {"layers": [_src(0, 5), system("p1"), _src(1, 1), system("p2"), _src(2, 9)]}
    before = layer_z_snapshot(dsl)
    report = restore_source_layer_order(dsl, [LayerSplitResult(url=f"u{i}") for i in range(3)])
    keep_free_layer_slots(dsl, report, before, particle_groups=[["p1", "p2"]])
    zs = {layer["id"]: initial_z(layer) for layer in dsl["layers"]}
    assert zs["p1"] == zs["p2"] < 0                  # together, below all images as in the model
    split = {"layers": copy.deepcopy([_src(0, 5), system("p1"), _src(1, 1), system("p2"), _src(2, 9)])}
    before = layer_z_snapshot(split)
    keep_free_layer_slots(split, restore_source_layer_order(split, [LayerSplitResult(url=f"u{i}") for i in range(3)]),
                          before)
    assert initial_z(split["layers"][1]) != initial_z(split["layers"][3])   # without the groups: split


