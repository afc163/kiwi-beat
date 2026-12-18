from __future__ import annotations

import copy

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.validators.animation_schema import (
    normalize_animation_schema,
    validate_animation_schema,
)


def _dsl(scale):
    return {
        "meta": {
            "name": "probe", "duration": 2.0, "fps": 30,
            "width": 100, "height": 100, "loop": True,
        },
        "layers": [{
            "id": "L1", "name": "L1", "type": "null",
            "position": {"a": False, "value": [0, 0, 0]},
            "rotation": {"a": False, "value": [0, 0, 0]},
            "scale": scale,
            "anchor": {"a": False, "value": [0, 0, 0]},
            "opacity": {"a": False, "value": 1.0},
            "children": [],
        }],
    }


def test_normalizes_legacy_time_from_to_curve_to_canonical_schema():
    dsl = _dsl({"a": True, "animation": [
        {
            "start": 0, "end": 0.5,
            "from": [1, 1, 1], "to": [1.3, 1.3, 1],
            "easing": [0, 0, 1, 1],
        },
        {
            "start": 0.5, "end": 1,
            "from": [1.3, 1.3, 1], "to": [1, 1, 1],
            "easing": [0, 0, 1, 1],
        },
    ]})

    normalized = normalize_animation_schema(dsl)
    validate_animation_schema(dsl)

    assert len(normalized) == 2
    curves = dsl["layers"][0]["scale"]["animation"]
    assert curves[0] == {
        "t": [0, 0.5],
        "start": [1, 1, 1],
        "end": [1.3, 1.3, 1],
        "easing": [0, 0, 1, 1],
    }
    assert "from" not in curves[1] and "to" not in curves[1]


def test_rejects_ambiguous_curve_instead_of_defaulting_missing_t():
    dsl = _dsl({"a": True, "animation": [{
        "start": [1, 1, 1],
        "end": [1.3, 1.3, 1],
        "easing": [0, 0, 1, 1],
    }]})

    assert normalize_animation_schema(dsl) == []
    with pytest.raises(ValidationError, match="missing required fields.*t") as caught:
        validate_animation_schema(dsl)
    assert "缺少必填字段" in caught.value.model_feedback


def test_rejects_wrong_vector_dimension():
    dsl = _dsl({"a": True, "animation": [{
        "t": [0, 1],
        "start": [1],
        "end": [1.3],
        "easing": [0, 0, 1, 1],
    }]})

    with pytest.raises(ValidationError, match="array of length 3") as caught:
        validate_animation_schema(dsl)
    assert "长度为 3" in caught.value.model_feedback


def test_wraps_canonical_scalar_opacity_endpoints():
    dsl = _dsl({"a": False, "value": [1, 1, 1]})
    dsl["layers"][0]["opacity"] = {"a": True, "animation": [{
        "t": [0, 1], "start": 0.4, "end": 1.0, "easing": [0, 0, 1, 1],
    }]}

    normalize_animation_schema(dsl)
    validate_animation_schema(dsl)

    curve = dsl["layers"][0]["opacity"]["animation"][0]
    assert curve["start"] == [0.4]
    assert curve["end"] == [1.0]


def test_layer_filter_does_not_mutate_non_target_layer():
    bad_scale = {"a": True, "animation": [{
        "start": 0, "end": 1,
        "from": [1, 1, 1], "to": [1.2, 1.2, 1],
        "easing": [0, 0, 1, 1],
    }]}
    dsl = _dsl(copy.deepcopy(bad_scale))
    other = copy.deepcopy(dsl["layers"][0])
    other["id"] = "L2"
    other["scale"] = copy.deepcopy(bad_scale)
    dsl["layers"].append(other)

    normalize_animation_schema(dsl, layer_ids={"L1"})
    validate_animation_schema(dsl, layer_ids={"L1"})

    assert "t" in dsl["layers"][0]["scale"]["animation"][0]
    assert "from" in dsl["layers"][1]["scale"]["animation"][0]


def test_rejects_curve_outside_composition_duration():
    dsl = _dsl({"a": True, "animation": [{
        "t": [0, 2.1],
        "start": [1, 1, 1],
        "end": [1.2, 1.2, 1],
        "easing": [0, 0, 1, 1],
    }]})

    with pytest.raises(ValidationError, match="is outside") as caught:
        validate_animation_schema(dsl)
    assert "超出" in caught.value.model_feedback


def test_rejects_opacity_outside_unit_interval():
    dsl = _dsl({"a": False, "value": [1, 1, 1]})
    dsl["layers"][0]["opacity"] = {"a": True, "animation": [{
        "t": [0, 1], "start": [0.5], "end": [1.2],
        "easing": [0, 0, 1, 1],
    }]}

    with pytest.raises(ValidationError, match=r"end\[0\].*\[0,1\]"):
        validate_animation_schema(dsl)


def test_rejects_easing_x_outside_unit_interval():
    dsl = _dsl({"a": True, "animation": [{
        "t": [0, 1],
        "start": [1, 1, 1],
        "end": [1.2, 1.2, 1],
        "easing": [-0.1, 0, 1, 1],
    }]})

    with pytest.raises(ValidationError, match="x1"):
        validate_animation_schema(dsl)


def test_rejects_path_tangent_on_non_position_property():
    dsl = _dsl({"a": True, "animation": [{
        "t": [0, 1],
        "start": [1, 1, 1],
        "end": [1.2, 1.2, 1],
        "easing": [0, 0, 1, 1],
        "out": [10, 0, 0],
    }]})

    with pytest.raises(ValidationError, match="only allowed on position") as caught:
        validate_animation_schema(dsl)
    assert "仅 position" in caught.value.model_feedback


def test_accepts_path_tangents_on_position_property():
    dsl = _dsl({"a": False, "value": [1, 1, 1]})
    dsl["layers"][0]["position"] = {"a": True, "animation": [{
        "t": [0, 1],
        "start": [0, 0, 0],
        "end": [100, 0, 0],
        "easing": [0, 0, 1, 1],
        "in": [0, 0, 0],
        "out": [10, 0, 0],
    }]}

    validate_animation_schema(dsl)
