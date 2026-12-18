import copy

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.hidden_wait import normalize_hidden_wait_resets


def _sample():
    def segment(t, start, end):
        return dict(t=t, start=start, end=end, easing=[0, 0, 1, 1])
    return {"meta": {"duration": 4, "width": 400, "height": 400, "fps": 30}, "layers": [{
        "id": "unrelated_name", "name": "image", "type": "layer", "parent": None,
        "width": 80, "height": 80, "time_range": [0, 4], "children": [],
        "asset": {"source": "user", "url": "https://example.invalid/a.png"},
        "position": {"a": True, "animation": [segment([0, 2], [0, 0, 1], [0, 0, 1]), segment([2, 4], [100, 200, 1], [100, 100, 1])]},
        "scale": {"a": True, "animation": [segment([0, 2], [2, 2, 1], [2, 2, 1]), segment([2, 4], [.5, .5, 1], [1, 1, 1])]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "anchor": {"a": False, "value": [40, 40, 0]},
        "opacity": {"a": True, "animation": [segment([0, 2], [0], [0]), segment([2, 4], [0], [1])]},
    }]}


@pytest.mark.parametrize("problem", [
    "visible", "almost_hidden", "fades_out", "gap", "opacity_jump", "nan", "z_jump",
    "child", "parent", "nested", "moving_wait", "tangent", "particle", "bad_static", "overlap",
])
def test_rejects_ambiguous_or_invalid_output_atomically(problem):
    dsl = _sample()
    layer = dsl["layers"][0]
    if problem in ("visible", "almost_hidden"):
        layer["opacity"] = {"a": False, "value": 1 if problem == "visible" else .001}
    elif problem == "fades_out":
        layer["opacity"]["animation"][0]["start"] = [1]
    elif problem == "gap":
        layer["position"]["animation"][1]["t"][0] = 2.5
    elif problem == "opacity_jump":
        layer["opacity"]["animation"][1]["start"] = [1]
    elif problem == "nan":
        layer["position"]["animation"][0]["end"][0] = float("nan")
    elif problem == "z_jump":
        layer["position"]["animation"][1]["start"][2] = 2
    elif problem == "child":
        layer["parent"] = "group"
    elif problem == "parent":
        other = copy.deepcopy(layer)
        other.update(id="child", parent=layer["id"])
        dsl["layers"].append(other)
    elif problem == "nested":
        group = copy.deepcopy(layer)
        group.update(id="group", type="null", children=[layer])
        group["position"] = {"a": False, "value": [0, 0, 0]}
        group["scale"] = {"a": False, "value": [1, 1, 1]}
        dsl["layers"] = [group]
    elif problem == "moving_wait":
        layer["position"]["animation"][0]["start"][0] = 1
    elif problem == "tangent":
        layer["position"]["animation"][0]["out"] = [10, 0, 0]
    elif problem == "particle":
        layer["type"] = "particle"
    elif problem == "bad_static":
        layer["anchor"]["value"] = [0, 0]
    elif problem == "overlap":
        layer["position"]["animation"][1]["t"][0] = 1.5
    before = copy.deepcopy(dsl)
    with pytest.raises(ValidationError):
        normalize_hidden_wait_resets(dsl)
    assert dsl == before


def test_already_continuous_is_unchanged():
    dsl = _sample()
    for prop in ("position", "scale"):
        first, second = dsl["layers"][0][prop]["animation"]
        first["start"] = first["end"] = copy.deepcopy(second["start"])
    before = copy.deepcopy(dsl)
    assert normalize_hidden_wait_resets(dsl) == []
    assert dsl == before


def _trailing_wait():
    dsl = _sample()
    layer = dsl["layers"][0]
    for name in ("position", "scale"):
        waiting, visible = layer[name]["animation"]
        visible["t"], waiting["t"] = [0, 2], [2, 4]
        layer[name]["animation"] = [visible, waiting]
    layer["opacity"]["animation"][0].update(start=[1], end=[0])
    layer["opacity"]["animation"][1].update(start=[0], end=[0])
    return dsl


@pytest.mark.parametrize("hidden_segments", [1, 2, 3])
def test_wait_between_visible_segments_bridges_without_modifying_either_side(hidden_segments):
    dsl = _trailing_wait()
    dsl["meta"]["duration"] = 6
    layer = dsl["layers"][0]
    for name in ("position", "scale"):
        visible, wait = layer[name]["animation"]
        waits = []
        for i in range(hidden_segments):
            item = copy.deepcopy(wait)
            item["t"] = [2 + 2*i/hidden_segments, 2 + 2*(i+1)/hidden_segments]
            waits.append(item)
        final = copy.deepcopy(visible)
        final["t"] = [4, 6]
        layer[name]["animation"] = [visible, *waits, final]
    final_opacity = copy.deepcopy(layer["opacity"]["animation"][0])
    final_opacity.update(t=[4, 6], start=[0], end=[1])
    layer["opacity"]["animation"].append(final_opacity)
    before = copy.deepcopy(layer)
    normalize_hidden_wait_resets(dsl)
    validate_animation_schema(dsl)
    for name in ("position", "scale"):
        assert layer[name]["animation"][0] == before[name]["animation"][0]
        assert layer[name]["animation"][-1] == before[name]["animation"][-1]
    assert layer["opacity"] == before["opacity"]
    assert normalize_hidden_wait_resets(dsl) == []


@pytest.mark.parametrize("problem", ["fade_in", "nonzero_opacity", "opacity_jump", "time_gap", "z_jump", "tangent"])
def test_trailing_wait_still_rejects_visible_or_ambiguous_resets(problem):
    dsl = _trailing_wait()
    layer = dsl["layers"][0]
    if problem == "fade_in":
        layer["opacity"]["animation"][1]["end"] = [1]
    elif problem == "nonzero_opacity":
        layer["opacity"]["animation"][0]["end"] = [.001]
        layer["opacity"]["animation"][1].update(start=[.001], end=[.001])
    elif problem == "opacity_jump":
        layer["opacity"]["animation"][1].update(start=[1], end=[0])
    elif problem == "time_gap":
        layer["position"]["animation"][1]["t"][0] = 2.1
    elif problem == "z_jump":
        layer["position"]["animation"][1]["start"][2] = 3
        layer["position"]["animation"][1]["end"][2] = 3
    elif problem == "tangent":
        layer["position"]["animation"][1]["out"] = [1, 0, 0]
    before = copy.deepcopy(dsl)
    with pytest.raises(ValidationError):
        normalize_hidden_wait_resets(dsl)
    assert dsl == before
