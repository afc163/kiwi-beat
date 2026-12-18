"""Deterministic repairs and retry feedback for format failures.

Format errors such as a rotation that is not an object ("must be an object"), an
opacity time gap, a lost text align (tests in test_text_layers.py) or a
trailing comma in the JSON can fail every attempt when the retry repeats the
identical prompt and the model returns the identical answer; these are
repaired deterministically or get specific feedback.
"""
from __future__ import annotations

import copy
import json

import pytest

from kiwibeat.core.errors import LLMSchemaError, ValidationError
from kiwibeat.llm.client import LLMClient
from kiwibeat.llm.parsing import strip_trailing_commas
from kiwibeat.pipelines.with_layer_urls import validation_error_feedback
from kiwibeat.core.validators.animation_schema import (
    bridge_value_jumps,
    normalize_animation_schema,
    validate_animation_schema,
)


def _layer(**props):
    layer = {
        "id": "L0", "type": "layer",
        "position": {"a": False, "value": [100, 100, 0]},
        "anchor": {"a": False, "value": [50, 50, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "opacity": {"a": False, "value": 1},
    }
    layer.update(props)
    return {k: v for k, v in layer.items() if v is not ...}


def _dsl(*layers, fps=30):
    return {"meta": {"duration": 2.0, "fps": fps}, "layers": list(layers)}


def _curve(t, start, end):
    return {"t": list(t), "start": list(start), "end": list(end), "easing": [0, 0, 1, 1]}


# --- rotation / scale / opacity that is not an object -------------------------

@pytest.mark.parametrize("prop, raw, value", [
    ("rotation", ..., [0, 0, 0]),          # missing
    ("rotation", None, [0, 0, 0]),
    ("rotation", 15, [0, 0, 15]),          # bare Z angle
    ("rotation", [0, 0, -8], [0, 0, -8]),  # bare vector
    ("scale", ..., [1, 1, 1]),
    ("scale", [1.2, 1.2, 1], [1.2, 1.2, 1]),
    ("opacity", ..., 1),
    ("opacity", 0.4, 0.4),
])
def test_non_object_identity_property_becomes_static(prop, raw, value):
    dsl = _dsl(_layer(**{prop: raw}))
    changed = normalize_animation_schema(dsl)
    assert dsl["layers"][0][prop] == {"a": False, "value": value}
    assert f"layers[0].{prop}" in changed
    validate_animation_schema(dsl)


@pytest.mark.parametrize("prop, raw", [
    ("position", ...),        # depends on the requested layout: never guessed
    ("anchor", ...),
    ("scale", 1.2),           # factor or percent: ambiguous
    ("opacity", 60),          # out of [0, 1]
    ("rotation", [0, 15]),    # wrong length
    ("rotation", "15deg"),
])
def test_ambiguous_property_is_left_for_the_validator(prop, raw):
    dsl = _dsl(_layer(**{prop: raw}))
    before = copy.deepcopy(dsl)
    normalize_animation_schema(dsl)
    assert dsl == before
    with pytest.raises(ValidationError, match=f"{prop} must be an object") as caught:
        validate_animation_schema(dsl)
    assert f"{prop} 必须是对象" in caught.value.model_feedback


def test_nested_child_and_layer_filter():
    child = _layer(id="C", rotation=...)
    other = _layer(id="O", rotation=...)
    dsl = _dsl(_layer(id="G", type="null", children=[child]), other)
    normalize_animation_schema(dsl, layer_ids={"C"})
    assert child["rotation"] == {"a": False, "value": [0, 0, 0]}
    assert "rotation" not in other  # outside the edited layers: untouched


# --- time gaps between curves ------------------------------------------------

def test_gap_gets_a_hold_curve_and_the_value_jump_is_bridged():
    # skier_jump shape: fade in, (gap), fade out from a different value
    opacity = {"a": True, "animation": [_curve([0, 0.3], [0], [1]), _curve([1.5, 2.0], [0.8], [0])]}
    dsl = _dsl(_layer(opacity=opacity))
    changed = normalize_animation_schema(dsl)
    curves = opacity["animation"]
    assert [c["t"] for c in curves] == [[0, 0.3], [0.3, 1.5], [1.5, 2.0]]
    assert curves[1]["start"] == curves[1]["end"] == [1]
    assert "layers[0].opacity.animation[1].t" in changed
    assert bridge_value_jumps(dsl)  # 1 -> 0.8 at 1.5 s becomes a 1-frame bridge
    validate_animation_schema(dsl)


def test_sub_frame_gap_stretches_the_previous_curve():
    scale = {"a": True, "animation": [_curve([0, 0.5], [1, 1, 1], [1.2, 1.2, 1]),
                                      _curve([0.51, 1.0], [1.2, 1.2, 1], [1, 1, 1])]}
    dsl = _dsl(_layer(scale=scale))
    normalize_animation_schema(dsl)
    assert [c["t"] for c in scale["animation"]] == [[0, 0.51], [0.51, 1.0]]
    validate_animation_schema(dsl)


def test_overlap_is_not_repaired():
    opacity = {"a": True, "animation": [_curve([0, 0.6], [0], [1]), _curve([0.5, 1.0], [1], [0])]}
    dsl = _dsl(_layer(opacity=opacity))
    before = copy.deepcopy(dsl)
    normalize_animation_schema(dsl)
    assert dsl == before
    with pytest.raises(ValidationError, match="does not start where the previous curve ends") as caught:
        validate_animation_schema(dsl)
    assert "与前一段时间不连续" in caught.value.model_feedback


def test_contiguous_curves_are_unchanged():
    opacity = {"a": True, "animation": [_curve([0, 0.5], [0], [1]), _curve([0.5, 1.0], [1], [0])]}
    dsl = _dsl(_layer(opacity=opacity))
    before = copy.deepcopy(dsl)
    assert normalize_animation_schema(dsl) == []
    assert dsl == before


# --- trailing commas in model JSON -------------------------------------------

def test_strip_trailing_commas_keeps_strings():
    text = '{"a": [1, 2,], "b": "x,}", "c": {"d": "\\",]",\n  },\n}'
    fixed = strip_trailing_commas(text)
    assert json.loads(fixed) == {"a": [1, 2], "b": "x,}", "c": {"d": '",]'}}
    assert strip_trailing_commas('{"a": [1, 2]}') == '{"a": [1, 2]}'


def _bare_client():
    client = LLMClient.__new__(LLMClient)
    client.last_call_meta = {}
    return client


def test_model_json_with_trailing_comma_parses_and_is_recorded():
    client = _bare_client()
    raw = '```json\n{"meta": {"duration": 1,}, "layers": [\n  {"id": "a"},\n]}\n```'
    assert client._parse_model_json(raw) == {"meta": {"duration": 1}, "layers": [{"id": "a"}]}
    assert client.last_call_meta["json_repaired"] == "trailing_comma"
    assert client.last_call_meta["parse_ok"] is True


def test_other_json_errors_still_fail():
    client = _bare_client()
    with pytest.raises(LLMSchemaError, match="cannot parse the model response") as caught:
        client._parse_model_json('{"meta": {duration: 1,}}')
    assert caught.value.model_feedback.startswith("无法解析模型响应: ")
    assert "json_repaired" not in client.last_call_meta


# --- retry feedback -------------------------------------------------------------

def test_feedback_text_by_error_kind():
    assert "rotation 必须是对象" in validation_error_feedback(ValidationError("图层 a 的 rotation 必须是对象"))
    unparsable = LLMSchemaError("cannot parse the model response: x", model_feedback="无法解析模型响应: x")
    assert "不是完整合法的 JSON" in validation_error_feedback(unparsable)
    assert "无法解析模型响应: x" in validation_error_feedback(unparsable)
    truncated = LLMSchemaError("model output truncated", model_feedback="模型输出被截断")
    truncated.truncated = True
    assert validation_error_feedback(truncated) == ""
    assert validation_error_feedback(None) == ""
    assert validation_error_feedback(RuntimeError("x")) == ""


