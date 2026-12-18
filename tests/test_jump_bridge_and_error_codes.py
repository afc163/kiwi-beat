"""Value-jump bridging, truncation detection and caller-facing error codes."""

import copy

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.error_codes import CODES, describe_failure
from kiwibeat.core.errors import (
    LLMAuthError,
    LLMNetworkError,
    LLMSchemaError,
    RouterError,
    SplitterTimeoutError,
    UserAssetError,
    ValidationError,
)
from kiwibeat.llm.client import LLMClient
from kiwibeat.core.particle_contract import ParticleSourceUnsupportedError
from kiwibeat.core.validators.animation_schema import bridge_value_jumps, validate_animation_schema
from kiwibeat.core.validators.user_assets import validate_user_assets


def _static(value):
    return {"a": False, "value": value}


def _layer(**props):
    layer = {
        "id": "ripple",
        "type": "layer",
        "position": _static([100, 100, 0]),
        "rotation": _static([0, 0, 0]),
        "scale": _static([1, 1, 1]),
        "anchor": _static([0, 0, 0]),
        "opacity": _static(1),
    }
    layer.update(props)
    return layer


def _dsl(*layers, fps=30, duration=3):
    return {"meta": {"duration": duration, "fps": fps}, "layers": list(layers)}


def _curve(t, start, end, easing=(0.4, 0, 0.6, 1)):
    return {"t": list(t), "start": list(start), "end": list(end), "easing": list(easing)}


def test_loop_restart_becomes_one_frame_bridge_and_validates():
    # Real model output shape: ripple grows and restarts at the small size.
    dsl = _dsl(_layer(scale={"a": True, "animation": [
        _curve([0, 1.5], [0.5, 0.5, 1], [1.5, 1.5, 1]),
        _curve([1.5, 3], [0.5, 0.5, 1], [1.5, 1.5, 1]),
    ]}))
    with pytest.raises(ValidationError, match="does not equal the previous curve's end") as info:
        validate_animation_schema(copy.deepcopy(dsl))
    assert "不连续" in info.value.model_feedback

    reports = bridge_value_jumps(dsl)

    validate_animation_schema(dsl)
    curves = dsl["layers"][0]["scale"]["animation"]
    assert [c["t"] for c in curves] == [[0, round(1.5 - 1 / 30, 6)], [round(1.5 - 1 / 30, 6), 1.5], [1.5, 3]]
    assert curves[1]["start"] == [1.5, 1.5, 1] and curves[1]["end"] == [0.5, 0.5, 1]
    assert curves[1]["easing"] == [0, 0, 1, 1]
    assert curves[0]["start"] == [0.5, 0.5, 1] and curves[0]["end"] == [1.5, 1.5, 1]
    assert reports == [{"layer_id": "ripple", "property": "scale", "at": 1.5,
                        "from": [1.5, 1.5, 1], "to": [0.5, 0.5, 1]}]


def test_short_previous_curve_takes_the_frame_from_the_next_curve():
    dsl = _dsl(_layer(opacity={"a": True, "animation": [
        _curve([0, 0.05], [0], [0]),
        _curve([0.05, 1], [1], [0]),
    ]}))
    bridge_value_jumps(dsl)
    validate_animation_schema(dsl)
    curves = dsl["layers"][0]["opacity"]["animation"]
    assert curves[0]["t"] == [0, 0.05]
    assert curves[1]["t"] == [0.05, round(0.05 + 1 / 30, 6)]
    assert curves[2]["t"] == [round(0.05 + 1 / 30, 6), 1]


@pytest.mark.parametrize("animation", [
    # time gap is a different defect and must still be reported
    [_curve([0, 1], [0, 0, 0], [1, 1, 1]), _curve([1.5, 2], [0, 0, 0], [1, 1, 1])],
    # both curves too short to give up a frame
    [_curve([0, 0.05], [0, 0, 0], [1, 1, 1]), _curve([0.05, 0.1], [0, 0, 0], [1, 1, 1])],
])
def test_unbridgeable_curves_are_left_for_validation(animation):
    dsl = _dsl(_layer(rotation={"a": True, "animation": animation}))
    before = copy.deepcopy(dsl)
    assert bridge_value_jumps(dsl) == []
    assert dsl == before
    with pytest.raises(ValidationError):
        validate_animation_schema(dsl)


def test_position_with_path_tangents_is_not_rewritten():
    first = _curve([0, 1], [0, 0, 0], [10, 0, 0])
    first["out"] = [5, 5, 0]
    dsl = _dsl(_layer(position={"a": True, "animation": [first, _curve([1, 2], [0, 0, 0], [10, 0, 0])]}))
    assert bridge_value_jumps(dsl) == []


def test_continuous_curves_and_layer_filter_are_untouched():
    continuous = _layer(id="a", scale={"a": True, "animation": [
        _curve([0, 1], [1, 1, 1], [2, 2, 1]), _curve([1, 2], [2, 2, 1], [1, 1, 1])]})
    jumping = _layer(id="b", scale={"a": True, "animation": [
        _curve([0, 1], [1, 1, 1], [2, 2, 1]), _curve([1, 2], [1, 1, 1], [2, 2, 1])]})
    dsl = _dsl(continuous, jumping)
    before = copy.deepcopy(dsl)
    assert bridge_value_jumps(dsl, layer_ids={"a"}) == []
    assert dsl == before


def test_parse_failure_with_unclosed_json_and_no_stop_is_truncated():
    client = LLMClient(AgentConfig())
    client.last_call_meta = {"finish_reason": None}
    with pytest.raises(LLMSchemaError, match="model output truncated: unclosed JSON") as info:
        client._parse_model_json('{"meta":{"name":"demo"},"layers":[{"id":"L1","asset":{"url":"https://x')
    assert info.value.model_feedback.startswith("模型输出被截断：JSON 未闭合（finish_reason=None，")
    assert info.value.truncated is True
    assert describe_failure(info.value)["error_code"] == "MODEL_OUTPUT_TRUNCATED"


def test_parse_failure_after_normal_stop_is_not_called_truncation():
    client = LLMClient(AgentConfig())
    client.last_call_meta = {"finish_reason": "stop"}
    with pytest.raises(LLMSchemaError) as info:
        client._parse_model_json('{"meta":{"name":"demo"},"layers":[{"id":"L1"}')
    assert not getattr(info.value, "truncated", False)
    assert describe_failure(info.value)["error_code"] == "MODEL_OUTPUT_INVALID"


def test_dropped_layers_report_counts():
    urls = [f"https://example.com/{i}.png" for i in range(4)]
    dsl = {"layers": [{"id": "l0", "type": "layer", "asset": {"source": "user", "url": urls[0]}}]}
    with pytest.raises(UserAssetError) as info:
        validate_user_assets(dsl, expected_urls=urls)
    described = describe_failure(info.value)
    assert described["error_code"] == "MODEL_DROPPED_LAYERS"
    assert described["error_detail"] == {"input_layers": 4, "missing_layers": 3}
    assert "input layers" in described["user_hint"]


def _staged(exc, stage):
    exc.stage = stage
    return exc


def _with_status(exc, status):
    exc.http_status = status   # what every raise site of a 429 sets; the text is never read
    return exc


@pytest.mark.parametrize("exc, code, stage_key", [
    (_with_status(LLMNetworkError("every token of provider test failed; last error: "
                                  "LLMNetworkError('LLM HTTP error: HTTP 429; see llm.http_error for details')"),
                  429),
     "MODEL_RATE_LIMITED", "model_gateway"),
    (LLMNetworkError("LLM server error (5xx): HTTP 502"), "MODEL_GATEWAY_UNAVAILABLE", "model_gateway"),
    (LLMAuthError("LLM authentication failed: HTTP 401"), "MODEL_GATEWAY_AUTH", "model_gateway"),
    (_staged(ValidationError("layer panel scale.animation[1].t does not start where the previous curve ends"), "validate_dsl"),
     "MODEL_RESULT_INVALID", "result_validation"),
    (_staged(ValidationError("particle[x].particle.emission.bursts count must not change"), "validate_particle_dsl"),
     "PARTICLE_CONTRACT_VIOLATION", "result_validation"),
    (SplitterTimeoutError("timeout"), "SPLITTER_TIMEOUT", "splitter"),
    (RouterError("bad"), "INVALID_REQUEST", "request"),
    (ParticleSourceUnsupportedError("startLifetime uses GE value type tag=21 (a curve)"),
     "PARTICLE_SOURCE_UNSUPPORTED", "request"),
    (RuntimeError("boom"), "INTERNAL_ERROR", "internal"),
])
def test_error_codes_are_stable(exc, code, stage_key):
    described = describe_failure(exc)
    assert described["error_code"] == code
    assert described["error_stage"] == stage_key
    assert described["error_stage_name"]
    assert described["user_hint"] == CODES[code][2]
    assert isinstance(described["retryable"], bool)


def test_llm_stage_overrides_default_stage():
    exc = _staged(_with_status(LLMNetworkError("HTTP 429"), 429), "enrich_layers")
    assert describe_failure(exc)["error_stage"] == "layer_understanding"
