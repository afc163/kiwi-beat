"""Conservative position recovery never guesses identity, z, or coordinates."""

import copy

import pytest

from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.position_recovery import restore_empty_positions


def _dsl():
    return {
        "meta": {"width": 800, "height": 600, "duration": 2},
        "layers": [{
            "id": "subject", "type": "layer", "width": 100, "height": 50,
            "time_range": [0, 2],
            "position": {"a": False, "value": [350, 225, 4]},
            "anchor": {"a": False, "value": [50, 25, 0]},
            "scale": {"a": False, "value": [1, 1, 1]},
            "rotation": {"a": False, "value": [0, 0, 0]},
            "opacity": {"a": False, "value": 1},
            "asset": {"source": "user", "url": "https://example.invalid/subject.png"},
        }],
    }


@pytest.mark.parametrize("change", [
    "id", "duplicate_id", "parent", "canvas", "anchor", "scale", "rotation",
    "width", "type", "time_range", "invalid_original", "invalid_curve", "static_missing_value",
])
def test_base_recovery_skips_ambiguous_or_changed_geometry(change):
    base = _dsl()
    edited = copy.deepcopy(base)
    layer = edited["layers"][0]
    layer["position"] = {"a": True, "animation": []}
    if change == "id":
        layer["id"] = "new"
    elif change == "duplicate_id":
        edited["layers"].append(copy.deepcopy(layer))
    elif change == "parent":
        layer["parent"] = "new_parent"
    elif change == "canvas":
        edited["meta"]["width"] = 400
    elif change in ("anchor", "scale", "rotation"):
        layer[change]["value"][0] += 1
    elif change == "width":
        layer["width"] = 200
    elif change == "type":
        layer["type"] = "text"
    elif change == "time_range":
        layer["time_range"] = [1, 2]
    elif change == "invalid_original":
        base["layers"][0]["position"] = {"a": True, "animation": []}
    elif change == "invalid_curve":
        layer["position"] = {"a": True, "animation": [{"t": [0, 1]}]}
    else:
        layer["position"] = {"a": False}
    before = copy.deepcopy(edited)
    assert restore_empty_positions(edited, base_dsl=base) == []
    assert edited == before


def test_changed_ancestor_blocks_base_recovery():
    base = _dsl()
    child = copy.deepcopy(base["layers"][0])
    child["id"] = "child"
    base["layers"][0]["children"] = [child]
    edited = copy.deepcopy(base)
    edited["layers"][0]["position"]["value"][0] += 50
    edited["layers"][0]["children"][0]["position"] = {"a": True, "animation": []}
    assert restore_empty_positions(edited, base_dsl=base) == []


def test_original_animation_cannot_be_restored_beyond_new_duration():
    base = _dsl()
    base["layers"][0]["position"] = {"a": True, "animation": [{
        "t": [0, 2], "start": [350, 225, 4], "end": [350, 250, 4], "easing": [0, 0, 1, 1],
    }]}
    edited = copy.deepcopy(base)
    edited["meta"]["duration"] = 1
    edited["layers"][0]["position"] = {"a": True, "animation": []}
    assert restore_empty_positions(edited, base_dsl=base) == []


@pytest.mark.parametrize("change", [
    "missing_z", "nonfinite_z", "different_url", "duplicate_url", "duplicate_input",
    "width", "scale", "rotation", "parent", "nested", "canvas", "empty_bbox",
])
def test_bbox_recovery_skips_unsafe_cases(change):
    edited = _dsl()
    layer = edited["layers"][0]
    layer["position"] = {"a": True, "value": [999, 999, 4], "animation": []}
    meta = LayerSplitResult(url=layer["asset"]["url"], bbox=(300, 200, 100, 50),
                            extra={"canvas_size": [800, 600]})
    metas = [meta]
    if change == "missing_z":
        layer["position"].pop("value")
    elif change == "nonfinite_z":
        layer["position"]["value"][2] = float("inf")
    elif change == "different_url":
        layer["asset"]["url"] += "?new"
    elif change == "duplicate_url":
        other = copy.deepcopy(layer)
        other["id"] = "other"
        edited["layers"].append(other)
    elif change == "duplicate_input":
        metas.append(copy.deepcopy(meta))
    elif change == "width":
        layer["width"] = 200
    elif change in ("scale", "rotation"):
        layer[change]["value"][0] += 1
    elif change == "parent":
        layer["parent"] = "group"
    elif change == "nested":
        edited["layers"] = [{"id": "group", "children": [layer]}]
    elif change == "canvas":
        meta.extra["canvas_size"] = [400, 300]
    else:
        meta.bbox = (300, 200, 0, 50)
    before = copy.deepcopy(edited)
    assert restore_empty_positions(edited, layer_metas=metas) == []
    assert edited == before


def test_valid_bbox_position_is_never_overwritten():
    dsl = _dsl()
    layer = dsl["layers"][0]
    meta = LayerSplitResult(url=layer["asset"]["url"], bbox=(0, 0, 100, 50))
    original = copy.deepcopy(dsl)
    assert restore_empty_positions(dsl, layer_metas=[meta]) == []
    assert dsl == original
