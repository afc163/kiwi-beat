from __future__ import annotations

import copy
import json
import logging
import math
import random
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import (
    LLMAuthError, LLMNetworkError, LLMSchemaError, LottieConvertError, RouterError, UserAssetError,
    ValidationError,
)
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.core.particle_contract import (
    MAX_BURST_EVENTS,
    MAX_PARTICLE_COUNT,
    CAPACITY_SATURATION,
    MAX_RUNTIME_PARTICLES,
    PARTICLE_SYSTEM_INSTRUCTIONS,
    ParticleSourceUnsupportedError,
    _burst_schedule,
    _fitting_rounds,
    _same_schedule,
    is_clampable_particle_error,
    normalize_particle_effects,
    validate_and_restore_particle_dsl,
)
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.core.response_warnings import particle_audit_warnings
from kiwibeat.router import Router
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat, PipelineName

from .conftest import stub_config


def _validate(model, effects=None):
    return validate_and_restore_particle_dsl(
        model, particle_effects=normalize_particle_effects(effects or _particle_effects()),
        canvas_size=(400, 400),
    )


def _renamed_particle_dsl():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1] = _particle_layer()
    model["layers"][1]["id"] = "coin_particles"
    return model


def _particle_layer() -> dict:
    return {
        "id": "particle_reward__system_01",
        "name": "金币爆发",
        "type": "particle",
        "width": 200,
        "height": 150,
        "description": {
            "self": "金币从局部中心向上爆发",
            "composite": "奖励按钮附近的金币粒子",
        },
        "position": {"a": False, "value": [200, 200, 0.5]},
        "particle": {
            "shape": {"type": 2, "shape": "Cone", "radius": 0.1},
            "options": {"maxCount": 20, "startLifetime": [0, 2]},
            "emission": {
                "rateOverTime": [0, 5],
                "bursts": [{"time": 0, "count": 10, "cycles": 1, "interval": 0}],
            },
        },
    }


def _particle_effects() -> list[dict]:
    return [
        {
            "motion_profile": {
                "behavior_summary": "金币从局部中心向上、向外爆发并渐隐",
                "entry_side": "local_lower_center",
                "motion_direction": "upward_and_outward",
                "motion_scope": "local_upward_burst",
                "emission_pattern": "single_burst",
            },
            "particle_layers": [_particle_layer()],
        }
    ]


def _ordinary_layer(url: str) -> dict:
    return {
        "id": "product",
        "name": "商品",
        "type": "layer",
        "width": 100,
        "height": 100,
        "description": {"self": "商品", "composite": "画面主体"},
        "time_range": [0, 4],
        "position": {"a": False, "value": [200, 200, 1]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "anchor": {"a": False, "value": [50, 50, 0]},
        "opacity": {"a": False, "value": 1},
        "asset": {"source": "user", "url": url, "format": "", "prompt": ""},
        "children": [],
    }


def _model_dsl(url: str) -> dict:
    particle = _particle_layer()
    particle["name"] = "模型试图改名"
    particle["width"] = 300
    particle["height"] = 225  # uniform 1.5x of 200x150
    particle["position"] = {"a": False, "value": [220, 180, 2]}
    particle["particle"]["shape"] = {"type": 99, "shape": "forged"}
    particle["particle"]["options"] = {"maxCount": 40, "startLifetime": [0, 2]}
    particle["particle"]["emission"] = {
        "rateOverTime": [0, 8],
        "bursts": [{"time": 0.2, "count": 20, "cycles": 1, "interval": 0}],
    }
    return {
        "meta": {
            "name": "粒子示例",
            "duration": 4,
            "fps": 30,
            "width": 400,
            "height": 400,
            "loop": False,
            "background_color": None,
        },
        "layers": [_ordinary_layer(url), particle],
    }


class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls.append({"system": system_prompt, "user": user_message, "mode": mode_hint})
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)


def _deps(tmp_path, llm, *, retries=1, **config_overrides):
    cfg = stub_config(
        output_root=tmp_path / "agent_output",
        validation_retries=retries,
        **config_overrides,
    )
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=True)


def test_particle_request_contract_rejects_raw_ge_fields():
    raw = _particle_effects()
    raw[0]["ge_json_url"] = "https://example.com/raw-ge.json"
    with pytest.raises(ValueError, match="unknown"):
        normalize_particle_effects(raw)


def test_particle_request_contract_does_not_accept_effect_id():
    raw = _particle_effects()
    raw[0]["effect_id"] = "legacy-effect-id"
    with pytest.raises(ValueError, match="unknown"):
        normalize_particle_effects(raw)


def test_router_uses_particle_pipeline_and_requires_ir():
    inp = AgentInput(
        text="加金币爆发",
        layer_urls=["https://example.com/product.png"],
        particle_effects=_particle_effects(),
        output_format=OutputFormat.IR,
    )
    assert Router.route(inp) == PipelineName.WITH_PARTICLE_EFFECTS
    inp.output_format = OutputFormat.LOTTIE
    with pytest.raises(RouterError, match="IR/DSL"):
        Router.route(inp)


def test_router_keeps_existing_non_particle_output_route():
    inp = AgentInput(
        text="让商品轻轻浮动",
        layer_urls=["https://example.com/product.png"],
        output_format=OutputFormat.GE,
    )
    assert Router.route(inp) == PipelineName.WITH_LAYER_URLS


def test_trusted_validation_restores_read_only_fields_and_applies_writes():
    effects = normalize_particle_effects(_particle_effects())
    trusted, audit = validate_and_restore_particle_dsl(
        _model_dsl("https://example.com/product.png"),
        particle_effects=effects,
        canvas_size=(400, 400),
    )
    particle = trusted["layers"][1]
    assert particle["name"] == "金币爆发"
    assert particle["particle"]["shape"]["shape"] == "Cone"
    assert particle["width"] == 300
    assert particle["position"]["value"] == [220.0, 180.0, 2.0]
    assert particle["particle"]["emission"]["rateOverTime"] == [0, 8]
    assert particle["particle"]["options"]["maxCount"] == 40
    assert audit["restored_read_only_fields"]


def test_max_count_gets_deterministic_capacity_floor():
    effects = normalize_particle_effects(_particle_effects())
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["options"]["maxCount"] = 10
    trusted, _audit = validate_and_restore_particle_dsl(
        model,
        particle_effects=effects,
        canvas_size=(400, 400),
    )
    # rate(8) * lifetime(2) + one burst(20) = 36 concurrent particles.
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == 36


def test_single_identity_repair_is_audited_without_mutating_inputs():
    model = _renamed_particle_dsl()
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 8]
    effects = _particle_effects()
    before_model, before_effects = copy.deepcopy(model), copy.deepcopy(effects)
    trusted, audit = _validate(model, effects)
    assert trusted["layers"][1]["id"] == _particle_layer()["id"]
    assert trusted["layers"][1]["particle"]["emission"]["rateOverTime"] == [0, 8]
    assert audit["restored_read_only_fields"] == [{
        "layer_id": _particle_layer()["id"], "path": "id", "from": "coin_particles",
        "to": _particle_layer()["id"], "reason": "single_particle_read_only_match",
    }]
    assert model == before_model and effects == before_effects
    _, second_audit = _validate(trusted)
    assert not second_audit["restored_read_only_fields"]


@pytest.mark.parametrize("change", ["name", "description", "extra_time_range", "all"])
def test_identity_repair_tolerates_fields_the_trusted_layer_restores(change):
    """Real Gemini failures renamed the layer AND rewrote name/description or
    added time_range. Those fields are rebuilt from the request downstream, so
    they must not block the single-system identity repair."""
    model = _renamed_particle_dsl()
    layer = model["layers"][1]
    if change in {"name", "all"}:
        layer["name"] = "金币粒子"
    if change in {"description", "all"}:
        layer["description"] = {"self": "改写的描述", "composite": "改写的描述"}
    if change in {"extra_time_range", "all"}:
        layer["time_range"] = [0, 4]
    before = copy.deepcopy(model)
    trusted, audit = _validate(model)
    expected = _particle_layer()
    out = trusted["layers"][1]
    assert out["id"] == expected["id"]
    assert out["name"] == expected["name"] and out["description"] == expected["description"]
    assert "time_range" not in out
    paths = [item["path"] for item in audit["restored_read_only_fields"]]
    assert paths[0] == "id"
    if change in {"name", "all"}:
        assert "name" in paths
    if change in {"description", "all"}:
        assert "description" in paths
    assert model == before


def test_identity_repair_still_requires_protocol_keys_and_type():
    model = _renamed_particle_dsl()
    del model["layers"][1]["description"]
    with pytest.raises(ValidationError, match="set must equal the request exactly") as caught:
        _validate(model)
    assert "集合必须与请求完全一致" in caught.value.model_feedback
    model = _renamed_particle_dsl()
    model["layers"][1]["type"] = "layer"
    with pytest.raises(ValidationError):
        _validate(model)


@pytest.mark.parametrize("change", [
    "shape", "tag", "burst", "collision",
    "old_reference", "new_reference", "nested", "missing", "duplicate", "multiple",
])
def test_identity_repair_rejects_ambiguity_and_structure_changes(change):
    model = _renamed_particle_dsl()
    layer = model["layers"][1]
    effects = _particle_effects()
    if change == "shape":
        layer["particle"]["shape"]["radius"] = 5
    elif change == "tag":
        layer["particle"]["emission"]["rateOverTime"] = [4, [5, 5]]
    elif change == "burst":
        layer["particle"]["emission"]["bursts"] = []
    elif change == "collision":
        model["layers"][0]["id"] = _particle_layer()["id"]
    elif change in {"old_reference", "new_reference"}:
        model["layers"][0]["parent"] = (
            layer["id"] if change == "old_reference" else _particle_layer()["id"]
        )
    elif change == "nested":
        model["layers"][0]["children"] = [model["layers"].pop()]
    elif change == "missing":
        model["layers"].pop()
    elif change == "duplicate":
        model["layers"].append(copy.deepcopy(layer))
    elif change == "multiple":
        extra = _particle_layer()
        extra["id"] = "second_particle"
        effects[0]["particle_layers"].append(extra)
        model["layers"].append(copy.deepcopy(extra))
    before = copy.deepcopy(model)
    with pytest.raises(ValidationError):
        _validate(model, effects)
    assert model == before


def test_identity_repair_cannot_bypass_numeric_validation():
    model = _renamed_particle_dsl()
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 0]
    with pytest.raises(ValidationError, match="allowed=") as caught:
        _validate(model)
    assert "允许范围" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    assert model["layers"][1]["id"] == "coin_particles"


_SPARKLE_IDS = ["5b2e9d07a1c4f836", "e61f0a9c3d72b845", "90c3a7f1e2d65b08"]


def _sparkle_effects() -> list[dict]:
    effects = []
    for index, layer_id in enumerate(_SPARKLE_IDS, start=1):
        layer = _particle_layer()
        layer["id"] = layer_id
        layer["name"] = f"Sparkle0{index}"
        effects.append({**_particle_effects()[0], "particle_layers": [layer]})
    return effects


def _sparkle_model(ids) -> dict:
    model = _model_dsl("https://example.com/product.png")
    model["layers"] = model["layers"][:1]
    for index, layer_id in enumerate(ids, start=1):
        layer = _particle_layer()
        layer["id"] = layer_id
        layer["name"] = f"Sparkle0{index}"
        model["layers"].append(layer)
    return model


def test_multi_identity_repair_matches_request_names():
    """Three systems named Sparkle01..03 with opaque hex ids come back from the
    model with their names as ids (sparkle01..03): each is matched by its name."""
    model = _sparkle_model(["sparkle01", "sparkle02", "sparkle03"])
    model["layers"][2]["particle"]["emission"]["rateOverTime"] = [0, 8]
    effects = _sparkle_effects()
    before_model, before_effects = copy.deepcopy(model), copy.deepcopy(effects)
    trusted, audit = _validate(model, effects)
    assert [layer["id"] for layer in trusted["layers"][1:]] == _SPARKLE_IDS
    assert trusted["layers"][2]["particle"]["emission"]["rateOverTime"] == [0, 8]
    assert trusted["layers"][1]["particle"]["emission"]["rateOverTime"] == [0, 5]
    id_repairs = [item for item in audit["restored_read_only_fields"] if item["path"] == "id"]
    assert id_repairs == [
        {"layer_id": new, "path": "id", "from": f"sparkle0{index}", "to": new, "reason": "name_match"}
        for index, new in enumerate(_SPARKLE_IDS, start=1)
    ]
    assert model == before_model and effects == before_effects
    _, second_audit = _validate(trusted, effects)
    assert not second_audit["restored_read_only_fields"]


def test_multi_identity_repair_matches_normalized_request_id():
    ids = list(_SPARKLE_IDS)
    ids[1] = ids[1].upper()
    trusted, audit = _validate(_sparkle_model(ids), _sparkle_effects())
    assert [layer["id"] for layer in trusted["layers"][1:]] == _SPARKLE_IDS
    assert [item["from"] for item in audit["restored_read_only_fields"]] == [ids[1]]


def test_multi_identity_repair_handles_partial_rename():
    trusted, audit = _validate(
        _sparkle_model([_SPARKLE_IDS[0], "Sparkle_02", _SPARKLE_IDS[2]]), _sparkle_effects()
    )
    assert [layer["id"] for layer in trusted["layers"][1:]] == _SPARKLE_IDS
    assert audit["restored_read_only_fields"] == [{
        "layer_id": _SPARKLE_IDS[1], "path": "id", "from": "Sparkle_02",
        "to": _SPARKLE_IDS[1], "reason": "name_match",
    }]


def test_multi_identity_repair_cannot_bypass_numeric_validation():
    model = _sparkle_model(["sparkle01", "sparkle02", "sparkle03"])
    model["layers"][3]["particle"]["emission"]["rateOverTime"] = [0, 0]
    with pytest.raises(ValidationError, match="allowed=") as caught:
        _validate(model, _sparkle_effects())
    assert "允许范围" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    assert caught.value.particle_diagnostic["layer_id"] == _SPARKLE_IDS[2]
    assert model["layers"][3]["id"] == "sparkle03"


@pytest.mark.parametrize("change", [
    "ambiguous", "dropped", "prefix", "shape", "collision", "old_reference", "new_reference",
    "extension_reference",
])
def test_multi_identity_repair_rejects_ambiguity_and_structure_changes(change):
    ids = ["sparkle01", "sparkle02", "sparkle03"]
    if change == "ambiguous":
        ids = ["sparkle01", "Sparkle-01", "sparkle03"]
    elif change == "prefix":
        ids = ["sparkle01", "sparkle02", "sparkle03_fx"]
    model = _sparkle_model(ids)
    if change == "dropped":
        model["layers"] = [model["layers"][0], model["layers"][1], model["layers"][3]]
        model["layers"][1]["id"] = _SPARKLE_IDS[0]
        model["layers"][2]["id"] = _SPARKLE_IDS[2]
    elif change == "shape":
        model["layers"][2]["particle"]["shape"]["radius"] = 5
    elif change == "collision":
        model["layers"][0]["id"] = _SPARKLE_IDS[1]
    elif change == "old_reference":
        model["layers"][0]["parent"] = "sparkle02"
    elif change == "new_reference":
        model["layers"][0]["parent"] = _SPARKLE_IDS[1]
    elif change == "extension_reference":
        model["layers"][0]["follow"] = {"target": "sparkle03"}
    before = copy.deepcopy(model)
    with pytest.raises(ValidationError) as caught:
        _validate(model, _sparkle_effects())
    assert caught.value.particle_diagnostic["code"] == "particle_identity_mismatch"
    assert model == before


@pytest.mark.parametrize("source,target,path,lower,upper,code", [
    ([0, 5], [0, 0], "rateOverTime[1]", 0.625, 40, "particle_edit_factor"),
    ([0, 5], [0, 0.001], "rateOverTime[1]", 0.625, 40, "particle_edit_factor"),
    ([0, 0], [0, 1], "rateOverTime[1]", 0, 0, "particle_zero_locked"),
    ([4, [5, 8]], [4, [1, 65]], "rateOverTime[1][1]", 1, 64, "particle_edit_factor"),
])
def test_numeric_errors_report_real_json_path_and_range(source, target, path, lower, upper, code):
    effects = _particle_effects()
    effects[0]["particle_layers"][0]["particle"]["emission"]["rateOverTime"] = source
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = target
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    diagnostic = caught.value.particle_diagnostic
    assert diagnostic["field"].endswith(path)
    assert diagnostic["layer_id"] == _particle_layer()["id"]
    assert (diagnostic["allowed_min"], diagnostic["allowed_max"]) == (lower, upper)
    assert diagnostic["code"] == code
    assert "source=" in str(caught.value) and "generated=" in str(caught.value)
    assert "原值=" in caught.value.model_feedback and "生成值=" in caught.value.model_feedback


@pytest.mark.parametrize("value", [0.625, 40])
def test_factor_boundaries_still_accepted(value):
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, value]
    trusted, _ = _validate(model)
    assert trusted["layers"][1]["particle"]["emission"]["rateOverTime"] == [0, value]


def _run_particle_stub(tmp_path, monkeypatch, llm, *, retries=1, converter=None):
    url = "https://example.com/product.png"
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=url)])
    deps = _deps(tmp_path, llm, retries=retries)
    if converter is not None:
        deps.converter = converter
    return WithParticleEffectsPipeline().run(AgentInput(
        text="加金币爆发", layer_urls=[url], canvas_size=(400, 400),
        output_format=OutputFormat.IR, particle_effects=_particle_effects(),
    ), deps)


@pytest.mark.parametrize("retries", [0, 1])
def test_validation_retry_count_stays_bounded(tmp_path, monkeypatch, retries):
    bad = _model_dsl("https://example.com/product.png")
    bad["layers"][1]["id"] = "unmatched"
    llm = _StubLLM([bad, bad])
    with pytest.raises(ValidationError):
        _run_particle_stub(tmp_path, monkeypatch, llm, retries=retries)
    assert len(llm.calls) == retries + 1
    if retries:
        assert "particle_identity_mismatch" in llm.calls[1]["user"]


@pytest.mark.parametrize("error", [LLMAuthError("403"), LLMNetworkError("429")])
def test_transport_errors_are_not_correction_retries(tmp_path, monkeypatch, error):
    llm = _StubLLM([error])
    with pytest.raises(type(error)):
        _run_particle_stub(tmp_path, monkeypatch, llm)
    assert len(llm.calls) == 1


# Admission (kiwibeat/deadline.py): the deadline is 600 s budget - 60 s
# post-processing reserve = 540 s, and a model call needs at least
# min_attempt_seconds (90) left, so the retry cutoff is 450 s. The previous
# attempt's duration is not used as an estimate.


def test_no_time_left_means_attempt_one_is_never_started(tmp_path, monkeypatch, caplog):
    from kiwibeat.core.error_codes import describe_failure
    from kiwibeat.core.errors import LLMDeadlineExceeded
    from kiwibeat.pipelines import with_particle_effects as module
    clock = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    llm = _StubLLM([_model_dsl("https://example.com/product.png")])

    def enrich(self, inp, deps, logs):
        clock[0] = 451.0  # enrichment ate the budget: 89 s < 90 s left
        return [LayerSplitResult(url=inp.layer_urls[0])]
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas", enrich)
    inp = AgentInput(text="金币", layer_urls=["https://example.com/product.png"],
                     canvas_size=(400, 400), output_format=OutputFormat.IR,
                     particle_effects=_particle_effects())
    with caplog.at_level("WARNING"), pytest.raises(LLMDeadlineExceeded) as caught:
        WithParticleEffectsPipeline().run(inp, _deps(tmp_path, llm))
    assert llm.calls == []
    assert describe_failure(caught.value)["error_code"] == "GENERATION_TIMEOUT"
    assert '"event":"llm_attempt_refused"' in caplog.text


def test_particle_aliases_override_shared_budget_only_when_set():
    from kiwibeat.deadline import request_budget
    base = AgentConfig(request_budget_seconds=300, postprocess_reserve_seconds=30)
    plain = request_budget(base, pipeline_started=0.0, particle=True)
    assert (plain.budget_seconds, plain.reserve_seconds, plain.source) == (300, 30, "config")
    aliased = AgentConfig(request_budget_seconds=300, postprocess_reserve_seconds=30,
                          particle_retry_budget_seconds=480, particle_postprocess_reserve_seconds=20)
    budget = request_budget(aliased, pipeline_started=0.0, particle=True)
    assert (budget.budget_seconds, budget.reserve_seconds, budget.source) == (480, 20, "particle_alias")
    # Other pipelines ignore the particle-only aliases.
    assert request_budget(aliased, pipeline_started=0.0).budget_seconds == 300


def test_retry_budget_can_be_configured_without_changing_shared_transport():
    from kiwibeat.config import load_config
    cfg = load_config(overrides={
        "particle_retry_budget_seconds": 480,
        "particle_postprocess_reserve_seconds": 30,
        "request_started_monotonic": 12.5,
    })
    assert cfg.particle_retry_budget_seconds == 480
    assert cfg.particle_postprocess_reserve_seconds == 30
    assert cfg.request_started_monotonic == 12.5
    assert cfg.connect_timeout == 30
    assert cfg.read_timeout == 180


@pytest.mark.parametrize("text,codes", [
    ("星星闪烁明亮，结尾慢慢淡出。", ["timed_fade_out"]),
    ("雪花缓缓飘落，后半段整体慢慢消失，3秒后整体淡出结束。", ["timed_fade_out"]),
    ("到第3秒停止生成，最后火花渐隐", ["timed_stop", "timed_fade_out"]),
    # Per-particle fade from the source template is not group timing.
    ("保留每个粒子自身的减速和渐隐，持续上升，发射频率加倍", []),
    ("", []),
])
def test_unsupported_particle_timing_is_detected(text, codes):
    from kiwibeat.core.particle_contract import unsupported_particle_intents
    found = unsupported_particle_intents(text)
    assert sorted({item["code"] for item in found}) == sorted(set(codes))


def test_particle_constraints_are_not_added_to_ordinary_prompt(tmp_path):
    registry = _deps(tmp_path, _StubLLM([])).prompts
    shared = dict(layer_urls=["https://example.com/product.png"], canvas_size=(400, 400))
    ordinary, _ = registry.build(PipelineName.WITH_LAYER_URLS, "轻轻浮动", **shared)
    particle, _ = registry.build(PipelineName.WITH_PARTICLE_EFFECTS, "金币", **shared,
                                  particle_effects=_particle_effects())
    assert "工程允许范围" not in ordinary
    assert "0.125～8" in particle and "原值大于 0 时不能改为 0" in particle
    assert "遮挡关系优先服从用户明确要求" not in ordinary
    assert "背景 z < 粒子 z < 主体及文案 z" in particle
    assert "用户明确要求前景" in particle


@pytest.mark.parametrize("finished_at,expected_calls", [(310.0, 2), (451.0, 1)])
def test_previous_attempt_duration_is_not_the_retry_estimate(tmp_path, monkeypatch, finished_at,
                                                            expected_calls):
    # A long first attempt no longer blocks the retry by itself: only the
    # time left before the deadline (540 s) against min_attempt_seconds counts,
    # and the deadline is passed down so the retry's stream is cut there.
    from kiwibeat.pipelines import with_particle_effects as module
    clock = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    llm = _StubLLM([])
    deadlines = []
    def generate(*args, **kwargs):
        llm.calls.append(1)
        deadlines.append(kwargs.get("deadline_monotonic"))
        clock[0] = finished_at
        raise LLMSchemaError("incomplete")
    llm.generate_dsl = generate
    with pytest.raises(LLMSchemaError):
        _run_particle_stub(tmp_path, monkeypatch, llm)
    assert len(llm.calls) == expected_calls
    assert set(deadlines) == {540.0}


def test_correction_feedback_is_bounded_for_logs_and_prompt():
    from kiwibeat.pipelines.with_particle_effects import _correction_feedback
    error = ValidationError("missing " + "x" * 10000)
    error.particle_diagnostic = {"code": "particle_identity_mismatch", "missing": ["x" * 10000]}
    feedback = _correction_feedback(error)
    assert len(json.dumps(feedback, ensure_ascii=False)) < 4000
    assert feedback["details_omitted"] is True


# --- bursts[].cycles = 0: GE default, repeat every interval until the end ---

SINGLE_AND_INFINITE_REQUEST = Path(__file__).parent / "fixtures/particle_effects/single_and_infinite_burst_request.json"


def _burst_effects(bursts, *, lifetime=(4, [0.8, 1.4])):
    effects = _particle_effects()
    particle = effects[0]["particle_layers"][0]["particle"]
    particle["options"] = {"maxCount": 20, "startLifetime": [lifetime[0], lifetime[1]]}
    particle["emission"] = {"rateOverTime": [0, 0], "bursts": bursts}
    return effects


def _source_as_model(effects):
    """Model DSL that returns the source particle layer unchanged."""
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1] = copy.deepcopy(effects[0]["particle_layers"][0])
    return model


def test_request_accepts_ge_infinite_and_missing_cycles():
    effects = _burst_effects([
        {"time": 0, "count": 12, "cycles": 0, "interval": 1},
        {"time": 0.25, "count": 12, "interval": 1},
    ])
    bursts = normalize_particle_effects(effects)[0]["particle_layers"][0]["particle"]["emission"]["bursts"]
    assert bursts[0]["cycles"] == 0 and "cycles" not in bursts[1]


@pytest.mark.parametrize("cycles,message", [
    (-1, "cycles must be >= 0 (got -1)"),
    (1.5, "cycles must be an integer (got 1.5)"),
])
def test_request_rejects_negative_or_fractional_cycles(cycles, message):
    effects = _burst_effects([{"time": 0, "count": 12, "cycles": cycles, "interval": 1}])
    with pytest.raises(ValueError, match=re.escape(message)):
        normalize_particle_effects(effects)


def test_infinite_burst_kept_verbatim_and_capacity_counts_repeats():
    effects = _burst_effects([{"time": 0.25, "count": 12, "cycles": 0, "interval": 1}])
    trusted, audit = _validate(_source_as_model(effects), effects)
    particle = trusted["layers"][1]["particle"]
    assert particle["emission"]["bursts"] == [{"time": 0.25, "count": 12, "cycles": 0, "interval": 1}]
    # duration 4: events at 0.25/1.25/2.25/3.25; lifetime max 1.4 keeps two alive at once: 2 x 12 > 20.
    assert particle["options"]["maxCount"] == 24
    assert audit["infinite_bursts"] == [
        {"layer_id": _particle_layer()["id"], "burst": 0, "events_in_duration": 4}
    ]


# --- One burst-schedule rule: effective rounds inside one play [0, duration).
# 0.25 s every 1 s until 4 s: "until the end" is worth 4 effective rounds.
_UNTIL_END_BURST = {"time": 0.25, "count": 12, "cycles": 0, "interval": 1}


def _cycles_edit(source_burst, **changes):
    effects = _burst_effects([dict(source_burst)])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0].update(changes)
    return model, effects


def _bursts(trusted):
    return trusted["layers"][1]["particle"]["emission"]["bursts"]


@pytest.mark.parametrize("start,interval,expected", [
    (0, 1, 4), (0.25, 0, 4), (0, 0.1, 40), (0.25, 0.1, 38), (3.9, 0.1, 1),
    (4, 1, 0), (4.5, 1, 0), (4 - 1e-12, 1, 1), (0, 1e-12, CAPACITY_SATURATION),
    # Below half an ulp of the start, k*interval rounds back to the start:
    # k = 0..7 stay at 4 - 2**-51, k = 8 ties up to 4.
    (4 - 2**-51, 2**-55, 8),
])
def test_fitting_rounds_is_half_open_closed_form(start, interval, expected):
    assert _fitting_rounds(start, interval, 4) == expected
    if expected < CAPACITY_SATURATION:
        burst = {"time": start, "cycles": 0, "interval": interval}
        assert len(_burst_schedule(burst, duration=4, field="b")) == expected


def test_fitting_rounds_matches_event_list_at_random_float_boundaries():
    rng = random.Random(7351)
    checked = 0
    for _ in range(2000):
        duration = rng.choice([1.0, 3.0, 4.0, 7.5, 10.0, 0.1])
        interval = rng.choice([2**-55, 2**-53, 2**-50, 1e-10, 1e-7, 0.1, 0.25, 1 / 3, 0.7, 1.0])
        start = duration - interval * rng.randint(0, 60)
        direction = rng.choice([math.inf, -math.inf])
        for _step in range(rng.randint(0, 6)):   # nudge by a few ulps
            start = math.nextafter(start, direction)
        if start < 0:
            continue
        schedule = _burst_schedule({"time": start, "cycles": 0, "interval": interval},
                                   duration=duration, field="b", strict=False)
        if schedule is None:
            continue
        assert _fitting_rounds(start, interval, duration) == len(schedule), (start, interval, duration)
        checked += 1
    assert checked > 1000


@pytest.mark.parametrize("cycles", [1, 2])
def test_infinite_burst_can_become_finite_by_effective_rounds(cycles):
    model, effects = _cycles_edit(_UNTIL_END_BURST, cycles=cycles)
    trusted, audit = _validate(model, effects)
    assert _bursts(trusted) == [{**_UNTIL_END_BURST, "cycles": cycles}]
    assert audit["infinite_bursts"] == [] and _clamps(audit) == []


def test_infinite_to_finite_rounds_over_budget_are_clamped_to_what_fits():
    # 4 effective rounds -> 40 declared: same 4 rounds fit, but 40 > the 20 budget.
    model, effects = _cycles_edit(_UNTIL_END_BURST, cycles=40)
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    diagnostic = caught.value.particle_diagnostic
    assert diagnostic["code"] == "particle_edit_budget" and is_clampable_particle_error(caught.value)
    assert diagnostic["field"].endswith("bursts[0].cycles")
    assert {key: diagnostic[key] for key in (
        "source", "effective_source", "target", "effective_target", "allowed_min", "allowed_max",
        "duration")} == {"source": 0, "effective_source": 4, "target": 40, "effective_target": 4,
                         "allowed_min": 1, "allowed_max": 20, "duration": 4}
    assert "cycles=0 until the end" in str(caught.value) and "interval 1s" in str(caught.value)
    assert "cycles=0 直到结束" in caught.value.model_feedback and "interval 按 1s" in caught.value.model_feedback
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [{**_UNTIL_END_BURST, "cycles": 4}]
    (clamp,) = _clamps(audit)
    assert clamp["path"] == "particle.emission.bursts[0].cycles"
    assert (clamp["source"], clamp["requested"], clamp["applied"]) == (0, 40, 4)
    assert clamp["bounds"] == [1, 4] and clamp["reason"] == "edit_budget"
    assert clamp["effective_source"] == 4


def test_lenient_clamps_infinite_to_finite_edit_against_effective_rounds():
    # 0 s every 0.1 s until 4 s: 40 effective rounds; finite rounds in [5, 20].
    model, effects = _cycles_edit({"time": 0, "count": 1, "cycles": 0, "interval": 0.1}, cycles=3)
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted)[0]["cycles"] == 5
    (clamp,) = _clamps(audit)
    assert (clamp["source"], clamp["requested"], clamp["applied"]) == (0, 3, 5)
    assert clamp["bounds"] == [5, 20] and clamp["reason"] == "edit_factor"
    assert clamp["effective_source"] == 40


def test_never_firing_source_schedule_stays_locked_and_count_is_kept():
    source = {**_UNTIL_END_BURST, "time": 5}
    model, effects = _cycles_edit(source, cycles=1, time=1, count=40)
    with pytest.raises(ValidationError, match="source burst never fires within meta.duration=4, so its timing "
                                              "cannot be edited to activate it") as caught:
        _validate(model, effects)
    assert "源 burst 在 meta.duration=4 内不触发，不能通过修改时序激活" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_zero_locked"
    assert not is_clampable_particle_error(caught.value)
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [{**source, "count": 40}]
    (clamp,) = _clamps(audit)
    assert clamp["reason"] == "schedule_restored" and clamp["applied"] == {**source, "count": 40}


def test_positive_source_truncated_by_duration_uses_fitting_rounds():
    # Declared 9 at GE's 1 s interval: only 0/1/2/3 s fit 4 s, so the base is 4.
    source = {"time": 0, "count": 12, "cycles": 9, "interval": 0}
    for cycles in (1, 4):
        model, effects = _cycles_edit(source, cycles=cycles)
        trusted, audit = _validate(model, effects)
        assert _bursts(trusted)[0]["cycles"] == cycles and _clamps(audit) == []
    model, effects = _cycles_edit(source, cycles=5)   # an edit must fit every round
    with pytest.raises(ValidationError, match="last burst round falls after meta.duration=4") as caught:
        _validate(model, effects)
    assert "最后一轮爆发超出 meta.duration=4" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_burst_duration"
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted)[0]["cycles"] == 4
    (clamp,) = _clamps(audit)
    assert clamp["reason"] == "burst_duration" and clamp["bounds"] == [1, 4]


def test_truncated_source_can_become_infinite_with_same_timing():
    source = {"time": 0.25, "count": 12, "cycles": 100, "interval": 1}   # 4 of 100 fit
    model, effects = _cycles_edit(source, cycles=0)
    trusted, audit = _validate(model, effects)
    assert _bursts(trusted) == [{**source, "cycles": 0}]
    assert audit["infinite_bursts"][0]["events_in_duration"] == 4


def test_finite_burst_can_become_infinite_by_effective_rounds():
    # 9 declared rounds, 4 fit; "until the end" at GE's 1 s interval fires 4 too.
    source = {"time": 0, "count": 12, "cycles": 9, "interval": 0}
    model, effects = _cycles_edit(source, cycles=0)
    trusted, audit = _validate(model, effects)
    assert _bursts(trusted) == [{**source, "cycles": 0}]
    assert audit["infinite_bursts"] == [
        {"layer_id": _particle_layer()["id"], "burst": 0, "events_in_duration": 4}
    ]


def test_finite_to_infinite_out_of_range_restores_schedule_and_keeps_count():
    source = {"time": 0, "count": 12, "cycles": 9, "interval": 0}   # 4 effective rounds
    model, effects = _cycles_edit(source, cycles=0, interval=0.1, count=40)   # 40 rounds: 10x
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    diagnostic = caught.value.particle_diagnostic
    assert diagnostic["code"] == "particle_edit_factor"
    assert (diagnostic["source"], diagnostic["target"]) == (9, 0)
    assert (diagnostic["effective_source"], diagnostic["effective_target"]) == (4, 40)
    assert (diagnostic["allowed_min"], diagnostic["allowed_max"]) == (1, 32)
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [{**source, "count": 40}]
    (clamp,) = _clamps(audit)
    assert clamp["reason"] == "schedule_restored" and clamp["path"] == "particle.emission.bursts[0]"


@pytest.mark.parametrize("interval,ok", [(0.2, True), (0.1, False)])
def test_infinite_burst_interval_edit_is_bounded_by_effective_rounds(interval, ok):
    # From 0.25 s: 4 rounds -> 19 (0.2 s, 4.75x) is fine; 38 (0.1 s, 9.5x) is over 8x.
    model, effects = _cycles_edit(_UNTIL_END_BURST, interval=interval)
    if ok:
        trusted, _audit = _validate(model, effects)
        assert _bursts(trusted)[0]["interval"] == interval
        return
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    assert caught.value.particle_diagnostic["effective_target"] == 38
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [_UNTIL_END_BURST]
    assert [clamp["reason"] for clamp in _clamps(audit)] == ["schedule_restored"]


def test_zero_interval_to_tiny_interval_is_a_schedule_change():
    source = {**_UNTIL_END_BURST, "interval": 0}
    assert not _same_schedule(source, {**source, "interval": 1e-10}, field="b")
    model, effects = _cycles_edit(source, interval=1e-10)
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    trusted, _audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [source]


def test_zero_interval_to_sub_snap_interval_is_rejected_not_snapped():
    # 1e-13 is within the literal snap tolerance of 0, but GE fires it ~3.5e13 times.
    source = {**_UNTIL_END_BURST, "interval": 0}
    model, effects = _cycles_edit(source, interval=1e-13)
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [source]
    assert [clamp["reason"] for clamp in _clamps(audit)] == ["schedule_restored"]


def test_changed_schedule_keeps_the_validated_numbers_exactly():
    # 4 - 1e-13 fires once before 4 s; writing it as 4 would never fire.
    time = 4 - 1e-13
    model, effects = _cycles_edit(_UNTIL_END_BURST, time=time)
    trusted, _audit = _validate(model, effects)
    burst = _bursts(trusted)[0]
    assert burst["time"] == time
    assert _burst_schedule(burst, duration=4, field="b") == [time]


def test_zero_interval_and_one_second_are_the_same_schedule():
    # GE fires interval 0 every 1 s: no change, and the source literal is kept.
    source = {**_UNTIL_END_BURST, "interval": 0}
    assert _same_schedule(source, {**source, "interval": 1}, field="b")
    model, effects = _cycles_edit(source, interval=1)
    trusted, audit = _validate(model, effects)
    assert _bursts(trusted) == [source]
    assert not any(c["path"] == "particle.emission.bursts" for c in audit["applied_changes"])


@pytest.mark.parametrize("time,effective", [(4, 0), (4 - 1e-6, 1)])
def test_moving_burst_to_duration_edge(time, effective):
    model, effects = _cycles_edit(_UNTIL_END_BURST, time=time)
    if effective:
        trusted, _audit = _validate(model, effects)   # 1 of 4 rounds: 0.25x
        assert _bursts(trusted)[0]["time"] == time
        return
    with pytest.raises(ValidationError, match="fires 0,") as caught:
        _validate(model, effects)
    assert "等效 0 轮" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"


def test_dense_infinite_source_has_no_feasible_finite_rounds():
    # 400 effective rounds: finite rounds need >= 50 but the budget is 20.
    source = {"time": 0, "count": 1, "cycles": 0, "interval": 0.01}
    model, effects = _cycles_edit(source, cycles=30)
    with pytest.raises(ValidationError, match="no finite cycles value fits") as caught:
        _validate(model, effects)
    assert "有限 cycles 无可行值" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [source]
    assert [clamp["reason"] for clamp in _clamps(audit)] == ["schedule_restored"]


def test_empty_feasible_rounds_restore_source_timing_with_clamped_rounds():
    # 40 effective rounds (0.1 s): finite rounds must be in [5, 20], but the
    # model's 3.9 s start fits only 1 -> source time/interval back, 6 rounds kept.
    source = {"time": 0, "count": 12, "cycles": 0, "interval": 0.1}
    model, effects = _cycles_edit(source, time=3.9, cycles=6, count=40)
    with pytest.raises(ValidationError):
        _validate(model, effects)
    trusted, audit = _validate_lenient(model, effects)
    assert _bursts(trusted) == [{"time": 0, "count": 40, "cycles": 6, "interval": 0.1}]
    (clamp,) = _clamps(audit)
    assert clamp == {
        "layer_id": _particle_layer()["id"], "code": "particle_edit_clamped",
        "path": "particle.emission.bursts[0]",
        "source": source, "requested": {"time": 3.9, "count": 40, "cycles": 6, "interval": 0.1},
        "applied": {"time": 0, "count": 40, "cycles": 6, "interval": 0.1},
        "bounds": [5, 20], "reason": "schedule_retimed", "effective_source": 40,
    }
    (warning,) = particle_audit_warnings(audit)
    assert warning["message"] == ("the model's burst timing edit cannot fit the requested rounds; the source "
                                  "time/interval were restored and cycles clamped to 6")


def test_infinite_burst_with_zero_interval_repeats_every_second_like_ge():
    effects = _burst_effects([{"time": 0.25, "count": 12, "cycles": 0, "interval": 0}])
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == 24   # as with interval 1
    assert audit["infinite_bursts"][0]["events_in_duration"] == 4


@pytest.mark.parametrize("burst,expected", [
    ({"time": 0, "cycles": 0, "interval": 1}, [0, 1, 2, 3]),  # GE: timePassed < duration
    ({"time": 4, "cycles": 0, "interval": 1}, []),
    ({"time": 4 - 1e-12, "cycles": 0, "interval": 1}, [4 - 1e-12]),
    ({"time": 0.25, "cycles": 0, "interval": 0}, [0.25, 1.25, 2.25, 3.25]),
    ({"time": 3.5, "cycles": 3, "interval": 0}, [3.5]),
    ({"time": 0, "cycles": 2, "interval": 1.5}, [0, 1.5]),
])
def test_burst_schedule_is_half_open_like_ge(burst, expected):
    assert _burst_schedule(burst, duration=4, field="b") == expected


def test_model_moving_infinite_burst_past_duration_is_rejected():
    effects = _burst_effects([{"time": 0.25, "count": 12, "cycles": 0, "interval": 1}])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0]["time"] = 4.5
    with pytest.raises(ValidationError, match="fires 0,") as caught:
        _validate(model, effects)
    assert "等效 0 轮" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"


def test_untouched_source_burst_after_duration_is_kept():
    # GE simply never fires it; only model edits must fit meta.duration.
    effects = _burst_effects([
        {"time": 0, "count": 10, "cycles": 1, "interval": 0},
        {"time": 4.5, "count": 12, "cycles": 0, "interval": 1},
    ])
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"][1]["time"] == 4.5
    assert audit["infinite_bursts"][0]["events_in_duration"] == 0


def test_finite_cycles_with_zero_interval_use_ge_one_second_interval():
    # Untouched source: GE fires 3.5 s and stops at the end (4.5/5.5 never happen).
    effects = _burst_effects([{"time": 3.5, "count": 10, "cycles": 3, "interval": 0}])
    trusted, _audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"][0]["time"] == 3.5
    # Model edit 2.5 -> 3.5 s: with GE's 1 s interval the last round (5.5 s) is past the end.
    effects = _burst_effects([{"time": 2.5, "count": 10, "cycles": 3, "interval": 0}])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0]["time"] = 3.5
    with pytest.raises(ValidationError, match="last burst round falls after meta.duration=4") as caught:
        _validate(model, effects)
    assert "最后一轮爆发超出 meta.duration=4" in caught.value.model_feedback


def test_infinite_burst_with_small_interval_is_accepted():
    effects = _burst_effects([{"time": 0, "count": 1, "cycles": 0, "interval": 0.004}], lifetime=(0, 0.21))
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert audit["infinite_bursts"][0]["events_in_duration"] == 1000
    # 0.21 s lifetime over 0.004 s spacing keeps 53 bursts of 1 alive at once.
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == 53


def test_capacity_sweep_matches_pairwise_count():
    bursts = [
        {"time": 0, "count": 7, "cycles": 3, "interval": 0.7},
        {"time": 0.35, "count": 5, "cycles": 0, "interval": 0.45},
        {"time": 1.2, "count": 11, "cycles": 1, "interval": 0},
    ]
    events = [(t, b["count"]) for b in bursts for t in _burst_schedule(b, duration=4, field="b")]
    pairwise = max(sum(c for t, c in events if t <= now < t + 1.3) for now, _ in events)
    effects = _burst_effects(copy.deepcopy(bursts), lifetime=(0, 1.3))
    trusted, _audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == pairwise


def test_prompt_states_the_total_burst_event_budget():
    assert f"爆发总次数不得超过 {MAX_BURST_EVENTS}" in PARTICLE_SYSTEM_INSTRUCTIONS
    assert "不会被自动夹紧" in PARTICLE_SYSTEM_INSTRUCTIONS


def test_total_burst_event_budget_is_rejected_and_not_clamped():
    # Each edit is within its own factor (40000 -> 80000 rounds), but the
    # system expands to 120000 events: rejected in both passes, not clampable.
    dense = {"time": 0, "count": 1, "cycles": 0, "interval": 0.0001}   # 40000 rounds in 4 s
    effects = _burst_effects([dict(dense), dict(dense)], lifetime=(0, 0.2))
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][1]["interval"] = 0.00005
    with pytest.raises(ValidationError, match=f"over the limit of {MAX_BURST_EVENTS}") as caught:
        _validate(model, effects)
    assert f"超过上限 {MAX_BURST_EVENTS}" in caught.value.model_feedback
    assert not is_clampable_particle_error(caught.value)
    with pytest.raises(ValidationError, match=f"over the limit of {MAX_BURST_EVENTS}") as caught:
        _validate_lenient(model, effects)
    assert f"超过上限 {MAX_BURST_EVENTS}" in caught.value.model_feedback


def test_burst_event_budget_rejects_tiny_interval_edit():
    effects = _burst_effects([{"time": 0, "count": 1, "cycles": 0, "interval": 1}], lifetime=(0, 0.2))
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0]["interval"] = 0.00001
    with pytest.raises(ValidationError, match="interval"):
        _validate(model, effects)


def test_untouched_source_burst_over_event_budget_saturates_capacity():
    # Source budgets only constrain model edits: the unchanged burst passes and
    # the capacity estimate saturates to the cap with an audit warning.
    effects = _burst_effects([{"time": 0, "count": 1, "cycles": 0, "interval": 0.00001}], lifetime=(0, 0.2))
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == MAX_PARTICLE_COUNT
    assert audit["warnings"] == [{"layer_id": _particle_layer()["id"], "code": "capacity_over_budget",
                                  "estimated": "saturated", "cap": MAX_PARTICLE_COUNT}]
    assert audit["infinite_bursts"][0]["events_in_duration"] == f">{MAX_BURST_EVENTS}"


def test_request_with_single_and_infinite_burst_passes_validation():
    request = json.loads(SINGLE_AND_INFINITE_REQUEST.read_text(encoding="utf-8"))
    effects = normalize_particle_effects(request["particle_effects"])
    source = effects[0]["particle_layers"][0]
    assert source["particle"]["emission"]["bursts"][1] == {"time": 1, "count": 10, "cycles": 0, "interval": 1}
    model = {
        "meta": {"name": "sample", "duration": request["duration_hint"], "fps": request["fps_hint"],
                 "width": request["canvas_size"][0], "height": request["canvas_size"][1],
                 "loop": True, "background_color": None},
        "layers": [_ordinary_layer(request["layer_urls"][0]), copy.deepcopy(source)],
    }
    trusted, audit = validate_and_restore_particle_dsl(
        model, particle_effects=effects, canvas_size=request["canvas_size"],
    )
    particle = trusted["layers"][1]["particle"]
    assert particle["emission"]["bursts"] == source["particle"]["emission"]["bursts"]
    # Duration 4, lifetime up to 2.5 s: the single burst at 0 (20) and the repeats at 1, 2, 3
    # (10 each; 4 is outside [0, 4)). At 2 s the bursts of 0, 1 and 2 s are alive: 40 > maxCount 25.
    assert particle["options"]["maxCount"] == 40
    assert audit["infinite_bursts"] == [{"layer_id": source["id"], "burst": 1, "events_in_duration": 3}]


# --- Source values beyond engineering budgets pass through; budgets bound model edits.

def _source_layer_with(**particle_changes):
    effects = _particle_effects()
    particle = effects[0]["particle_layers"][0]["particle"]
    for key, value in particle_changes.items():
        section, field = key.split("__")
        particle[section][field] = value
    return effects


def _warning_codes(audit):
    return [item["code"] for item in audit["warnings"]]


def test_audit_has_empty_warnings_for_in_budget_request():
    _trusted, audit = _validate(_model_dsl("https://example.com/product.png"))
    assert audit["warnings"] == []


# Source 28 rounds at 0.1 s (all fit 4 s) is over the 20 budget, so the bound widens to 28;
# the factor floor is ceil(28 / 8) = 4.
@pytest.mark.parametrize("cycles,ok", [(28, True), (4, True), (30, False), (3, False), (21, True)])
def test_source_cycles_over_budget_bounds_model_edits(cycles, ok):
    effects = _burst_effects([{"time": 0, "count": 10, "cycles": 28, "interval": 0.1}])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0]["cycles"] = cycles
    if ok:
        trusted, audit = _validate(model, effects)
        assert trusted["layers"][1]["particle"]["emission"]["bursts"][0]["cycles"] == cycles
        assert audit["warnings"] == []
    else:
        with pytest.raises(ValidationError) as caught:
            _validate(model, effects)
        diagnostic = caught.value.particle_diagnostic
        assert diagnostic["code"] in {"particle_edit_budget", "particle_edit_factor"}
        assert (diagnostic["allowed_min"], diagnostic["allowed_max"]) in {(4, 28), (3.5, 224)}


def test_in_budget_source_cycles_edit_still_capped_by_budget():
    effects = _burst_effects([{"time": 0, "count": 10, "cycles": 5, "interval": 0.1}])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][0]["cycles"] = 21
    with pytest.raises(ValidationError) as caught:
        _validate(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_budget"
    assert caught.value.particle_diagnostic["allowed_max"] == 20


def test_source_max_count_over_budget_passes_unchanged():
    effects = _source_layer_with(options__maxCount=8000)
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == 8000
    assert audit["warnings"] == []


def test_source_max_count_over_runtime_limit_is_capped():
    effects = _source_layer_with(options__maxCount=20000)
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == MAX_RUNTIME_PARTICLES
    assert _warning_codes(audit) == ["maxcount_runtime_capped"]


def test_model_max_count_over_budget_is_clamped_not_raised():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["options"]["maxCount"] = 9000
    trusted, _audit = _validate(model)
    # Source 20: 8x edit bound 160 wins over the 5000 budget.
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == 160


def test_huge_source_rate_and_lifetime_saturate_without_overflow():
    effects = _source_layer_with(options__startLifetime=[0, 1e200], emission__rateOverTime=[0, 1e200])
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == MAX_PARTICLE_COUNT
    assert audit["warnings"] == [{"layer_id": _particle_layer()["id"], "code": "capacity_over_budget",
                                  "estimated": "saturated", "cap": MAX_PARTICLE_COUNT}]


def test_capacity_over_budget_from_model_edit_is_capped_with_warning():
    effects = _source_layer_with(emission__rateOverTime=[0, 1000], options__maxCount=4000)
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 3000]
    trusted, audit = _validate(model, effects)
    # 3000/s * 2 s + 10 = 6010 > cap 5000.
    assert trusted["layers"][1]["particle"]["options"]["maxCount"] == MAX_PARTICLE_COUNT
    assert audit["warnings"][0]["estimated"] == 6010


def test_tiny_positive_source_lifetime_is_kept_verbatim():
    effects = _source_layer_with(options__startLifetime=[0, 1e-14])
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["options"]["startLifetime"] == [0, 1e-14]
    assert not any(c["path"] == "particle.options.startLifetime" for c in audit["applied_changes"])


def test_string_source_burst_values_stay_verbatim():
    effects = _burst_effects([{"time": "0.50", "count": "40", "cycles": "1", "interval": "0"}])
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"] == [
        {"time": "0.50", "count": "40", "cycles": "1", "interval": "0"}
    ]
    assert not any(c["path"] == "particle.emission.bursts" for c in audit["applied_changes"])


def test_source_size_over_budget_passes_but_model_cannot_grow_past_it():
    effects = _particle_effects()
    effects[0]["particle_layers"][0].update(width=2000, height=1500)   # 5x the 400 canvas
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert (trusted["layers"][1]["width"], trusted["layers"][1]["height"]) == (2000, 1500)
    assert _warning_codes(audit) == ["size_over_budget"]
    model = _source_as_model(effects)
    model["layers"][1].update(width=2400, height=1800)   # 6x
    with pytest.raises(ValidationError, match="over the safe limit") as caught:
        _validate(model, effects)
    assert "安全上限" in caught.value.model_feedback


def test_source_position_over_budget_passes_but_model_cannot_move_further():
    effects = _particle_effects()
    effects[0]["particle_layers"][0]["position"] = {"a": False, "value": [4000, 200, 0.5]}  # 10x
    trusted, audit = _validate(_source_as_model(effects), effects)
    assert trusted["layers"][1]["position"]["value"] == [4000.0, 200.0, 0.5]
    assert _warning_codes(audit) == ["position_over_budget"]
    model = _source_as_model(effects)
    model["layers"][1]["position"]["value"] = [4400, 200, 0.5]
    with pytest.raises(ValidationError, match="outside the safe range") as caught:
        _validate(model, effects)
    assert "安全范围" in caught.value.model_feedback
    model["layers"][1]["position"]["value"] = [3300, 200, 0.5]   # back toward the canvas
    trusted, _audit = _validate(model, effects)
    assert trusted["layers"][1]["position"]["value"][0] == 3300


def test_count_only_edit_keeps_source_schedule_exemption():
    effects = _burst_effects([
        {"time": 0, "count": 10, "cycles": 1, "interval": 0},
        {"time": 4.5, "count": 12, "cycles": 1, "interval": 0},
    ])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["bursts"][1]["count"] = 13
    trusted, _audit = _validate(model, effects)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"][1] == {
        "time": 4.5, "count": 13, "cycles": 1, "interval": 0
    }
    model["layers"][1]["particle"]["emission"]["bursts"][1]["time"] = 4.4
    with pytest.raises(ValidationError, match="cannot be edited to activate it") as caught:
        _validate(model, effects)
    assert "不能通过修改时序激活" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_zero_locked"


# --- Lenient last-resort clamp and unsupported GE sources.

def _validate_lenient(model, effects=None):
    return validate_and_restore_particle_dsl(
        model, particle_effects=normalize_particle_effects(effects or _particle_effects()),
        canvas_size=(400, 400), lenient=True,
    )


def _clamps(audit):
    return [item for item in audit["warnings"] if item["code"] == "particle_edit_clamped"]


def test_lenient_clamps_expression_to_factor_bound_never_to_zero():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 0]
    with pytest.raises(ValidationError) as caught:
        _validate(model)
    assert is_clampable_particle_error(caught.value)
    trusted, audit = _validate_lenient(model)
    assert trusted["layers"][1]["particle"]["emission"]["rateOverTime"] == [0, 0.625]
    (clamp,) = _clamps(audit)
    assert clamp == {
        "layer_id": _particle_layer()["id"], "code": "particle_edit_clamped",
        "path": "particle.emission.rateOverTime[1]", "source": 5.0, "requested": 0.0,
        "applied": 0.625, "bounds": [0.625, 40.0], "reason": "edit_factor",
    }


def test_lenient_keeps_zero_lock_and_structure_errors():
    effects = _source_layer_with(emission__rateOverTime=[0, 0])
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 1]
    with pytest.raises(ValidationError) as caught:
        _validate_lenient(model, effects)
    assert caught.value.particle_diagnostic["code"] == "particle_zero_locked"
    assert not is_clampable_particle_error(caught.value)
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["emission"]["bursts"].append(
        {"time": 1, "count": 5, "cycles": 1, "interval": 0})
    with pytest.raises(ValidationError, match="count must not change") as caught:
        _validate_lenient(model)
    assert "数量不可修改" in caught.value.model_feedback


def test_lenient_clamps_burst_cycles_inward():
    model = _model_dsl("https://example.com/product.png")
    model["meta"]["duration"] = 12
    model["layers"][1]["particle"]["emission"]["bursts"][0]["cycles"] = 12
    trusted, audit = _validate_lenient(model)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"][0]["cycles"] == 8
    (clamp,) = _clamps(audit)
    assert clamp["path"] == "particle.emission.bursts[0].cycles"
    assert (clamp["source"], clamp["requested"], clamp["applied"]) == (1, 12, 8)
    assert clamp["bounds"] == [1, 8] and clamp["reason"] == "edit_factor"


def test_lenient_clamps_rounds_that_miss_duration_and_keeps_count():
    model = _model_dsl("https://example.com/product.png")   # duration 4
    model["layers"][1]["particle"]["emission"]["bursts"] = [
        {"time": 0, "count": 24, "cycles": 12, "interval": 1}]
    with pytest.raises(ValidationError, match="last burst round falls after") as caught:
        _validate(model)
    assert "最后一轮爆发超出" in caught.value.model_feedback
    trusted, audit = _validate_lenient(model)
    assert trusted["layers"][1]["particle"]["emission"]["bursts"] == [
        {"time": 0, "count": 24, "cycles": 4, "interval": 1}]
    (clamp,) = _clamps(audit)
    assert clamp["path"] == "particle.emission.bursts[0].cycles"
    assert (clamp["requested"], clamp["applied"], clamp["bounds"]) == (12, 4, [1, 4])
    assert clamp["reason"] == "burst_duration"


def test_strict_duration_size_and_position_errors_carry_clampable_codes():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["emission"]["bursts"][0].update(time=0, cycles=5)   # 4 fit
    with pytest.raises(ValidationError) as caught:
        _validate(model)
    assert caught.value.particle_diagnostic["code"] == "particle_burst_duration"
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1].update(width=3200, height=2400)
    with pytest.raises(ValidationError, match="over the safe limit") as caught:
        _validate(model)
    assert "安全上限" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_size_range"
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["position"]["value"] = [5000, 200, 0]
    with pytest.raises(ValidationError, match="outside the safe range") as caught:
        _validate(model)
    assert "安全范围" in caught.value.model_feedback
    assert caught.value.particle_diagnostic["code"] == "particle_position_range"
    assert caught.value.particle_diagnostic["allowed_max"] == 3200


def test_lenient_scales_size_uniformly_and_clamps_position():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1].update(width=3200, height=2400)            # 8x canvas, 4:3 like the source
    model["layers"][1]["position"]["value"] = [5000, -2000, 0]
    trusted, audit = _validate_lenient(model)
    layer = trusted["layers"][1]
    assert (layer["width"], layer["height"]) == (1600, 1200)       # common factor 0.5
    assert layer["position"]["value"][:2] == [3200, -1600]
    reasons = {item["path"]: item["reason"] for item in _clamps(audit)}
    assert reasons == {"width": "size_budget", "height": "size_budget",
                       "position.value[0]": "position_range", "position.value[1]": "position_range"}


def test_strict_validation_never_records_clamps():
    _trusted, audit = _validate(_model_dsl("https://example.com/product.png"))
    assert _clamps(audit) == []


_RETIMED = "the model's burst timing edit cannot fit the requested rounds; the source time/interval were restored"


@pytest.mark.parametrize("applied,message", [
    ({"time": 0, "count": 1, "cycles": 3, "interval": 1}, _RETIMED + " and cycles clamped to 3"),
    ({"time": 0, "count": 1}, _RETIMED + " and cycles clamped"),
    (None, _RETIMED + " and cycles clamped"),
])
def test_retimed_warning_message_formats_applied_cycles(applied, message):
    item = {"code": "particle_edit_clamped", "reason": "schedule_retimed", "path": "b", "applied": applied}
    (warning,) = particle_audit_warnings({"warnings": [item]})
    assert warning["message"] == message


def test_pipeline_structure_error_still_fails_after_retries(tmp_path, monkeypatch):
    bad = _model_dsl("https://example.com/product.png")
    bad["layers"][1]["particle"]["emission"]["bursts"].append(
        {"time": 1, "count": 5, "cycles": 1, "interval": 0})
    llm = _StubLLM([bad, bad])
    with pytest.raises(ValidationError, match="count must not change") as caught:
        _run_particle_stub(tmp_path, monkeypatch, llm)
    assert "数量不可修改" in caught.value.model_feedback
    assert len(llm.calls) == 2


def test_pipeline_failed_lenient_pass_raises_the_remaining_error(tmp_path, monkeypatch, caplog):
    bad = _model_dsl("https://example.com/product.png")
    bad["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 0]   # clampable
    bad["layers"][0]["asset"]["url"] = "https://example.com/other.png"   # but drops the user image
    llm = _StubLLM([bad, bad])
    with caplog.at_level(logging.INFO), pytest.raises(UserAssetError, match="other.png"):
        _run_particle_stub(tmp_path, monkeypatch, llm)
    assert '"event":"particle_final_clamp_failed"' in caplog.text
    assert '"event":"particle_final_clamp_applied"' not in caplog.text


@pytest.mark.parametrize("tag", [5, 6, 21])
def test_curve_source_expression_is_unsupported_not_malformed(tag):
    effects = _source_layer_with(options__startLifetime=[tag, [[0, 1], [1, 2]]])
    with pytest.raises(ParticleSourceUnsupportedError, match=re.escape(f"tag={tag} (a curve)")):
        normalize_particle_effects(effects)


def test_unknown_or_malformed_source_expression_stays_plain_value_error():
    effects = _source_layer_with(options__startLifetime=[3, [1, 2, 3]])
    with pytest.raises(ValueError) as caught:
        normalize_particle_effects(effects)
    assert not isinstance(caught.value, ParticleSourceUnsupportedError)


def test_model_switching_to_curve_tag_is_a_validation_error():
    model = _model_dsl("https://example.com/product.png")
    model["layers"][1]["particle"]["options"]["startLifetime"] = [21, [[0, 1]]]
    with pytest.raises(ValidationError, match="tag/structure must not change") as caught:
        _validate(model)
    assert "tag/结构不可修改" in caught.value.model_feedback


# --- "Burst once, then stop" edits both bursts' cycles: a finite burst that declares
# more rounds than fit, and one that repeats until the end.

_FINITE_AND_UNTIL_END_BURSTS = [
    {"time": 0, "count": 12, "cycles": 9, "interval": 0},
    {"time": 0.25, "count": 8, "cycles": 0, "interval": 1},
]


def _both_cycles_cut_model():
    effects = _burst_effects(copy.deepcopy(_FINITE_AND_UNTIL_END_BURSTS))
    model = _source_as_model(effects)
    bursts = model["layers"][1]["particle"]["emission"]["bursts"]
    bursts[0]["cycles"] = 1   # declared 9, but only 4 fit 4 s (0, 1, 2, 3): 4 -> 1 is 0.25x
    bursts[1]["cycles"] = 1   # until the end (0.25, 1.25, 2.25, 3.25: 4 rounds) -> 1
    return model, effects


def test_both_cycles_cut_to_one_round_pass_strict_without_clamps():
    model, effects = _both_cycles_cut_model()
    trusted, audit = _validate(model, effects)
    assert _bursts(trusted) == [
        {"time": 0, "count": 12, "cycles": 1, "interval": 0},
        {"time": 0.25, "count": 8, "cycles": 1, "interval": 1},
    ]
    assert audit["warnings"] == [] and audit["infinite_bursts"] == []


def _run_effects(tmp_path, monkeypatch, effects, responses, *, retries=1):
    url = "https://example.com/product.png"
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=url)])
    llm = _StubLLM(responses)
    out = WithParticleEffectsPipeline().run(AgentInput(
        text="火花爆发后逐渐消退", layer_urls=[url], canvas_size=(400, 400),
        output_format=OutputFormat.IR, particle_effects=effects,
    ), _deps(tmp_path, llm, retries=retries))
    return llm, out


def _clampable_then_zero_locked_model():
    effects = _burst_effects(copy.deepcopy(_FINITE_AND_UNTIL_END_BURSTS))
    effects[0]["particle_layers"][0]["particle"]["emission"]["bursts"][1]["count"] = 0
    model = _source_as_model(effects)
    model["layers"][1]["particle"]["options"]["startLifetime"] = [4, [0.8, 20]]   # 20 / 1.4 = 14.3x: clampable
    model["layers"][1]["particle"]["emission"]["bursts"][1]["count"] = 5           # 0 -> 5: zero lock
    return model, effects


def test_pipeline_failed_lenient_pass_raises_lenient_zero_lock(tmp_path, monkeypatch, caplog):
    model, effects = _clampable_then_zero_locked_model()
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        _run_effects(tmp_path, monkeypatch, effects, [model, model])
    diagnostic = caught.value.particle_diagnostic
    assert diagnostic["code"] == "particle_zero_locked"
    assert diagnostic["field"].endswith("bursts[1].count")
    assert "cannot change from 0 to non-zero" in str(caught.value)
    assert "首版不能从 0 修改为非 0" in caught.value.model_feedback
    assert '"event":"particle_final_clamp_failed"' in caplog.text
    assert '"strict_diagnostic":{"code":"particle_edit_factor"' in caplog.text
    assert '"event":"particle_final_clamp_applied"' not in caplog.text


def test_pipeline_lenient_render_error_keeps_the_strict_error(tmp_path, monkeypatch, caplog):
    def no_lottie_to_ge(*args, **kwargs):  # was default_converter().lottie_to_ge (no converter is shipped)
        raise AssertionError("lottie_to_ge must not be called")

    def broken_conversion(*args, **kwargs):
        raise LottieConvertError("IR → Lottie 失败: boom")

    # Strict fails on the particle edit before conversion; only the lenient pass converts.
    converter = SimpleNamespace(dsl_to_lottie=broken_conversion, lottie_to_ge=no_lottie_to_ge)
    bad = _model_dsl("https://example.com/product.png")
    bad["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 0]   # clampable
    llm = _StubLLM([bad, bad])
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        _run_particle_stub(tmp_path, monkeypatch, llm, converter=converter)
    assert caught.value.particle_diagnostic["code"] == "particle_edit_factor"
    assert not isinstance(caught.value, UserAssetError)
    assert '"event":"particle_final_clamp_failed"' in caplog.text
    assert '"lenient_error_type":"LottieConvertError"' in caplog.text


# --- Caller-facing wording of size/position over-budget warnings.

def test_over_budget_warning_messages_carry_the_numbers():
    effects = _particle_effects()
    effects[0]["particle_layers"][0].update(width=2000, height=1500)
    effects[0]["particle_layers"][0]["position"] = {"a": False, "value": [4000, 200, 0.5]}
    model = _source_as_model(effects)
    model["layers"][1].update(width=1800, height=1350)   # shrunk, still over the 1600 budget
    _trusted, audit = _validate(model, effects)
    size, position = particle_audit_warnings(audit)
    assert size["message"] == ("particle area size 1800×1350 is over the engineering budget 1600×1600 "
                               "(source 2000×1500); kept, not rejected")
    assert position["message"] == (
        "particle position (4000, 200) is outside the engineering budget range x∈[-1600, 3200], "
        "y∈[-1600, 3200] (source (4000, 200)); kept, not rejected"
    )


def test_size_warning_uses_the_aspect_restored_size():
    effects = _particle_effects()
    effects[0]["particle_layers"][0].update(width=2000, height=1500)   # source over the 1600 budget
    model = _source_as_model(effects)
    model["layers"][1].update(width=1800, height=900)   # stretched: restored to 1200x900
    trusted, audit = _validate(model, effects)
    assert (trusted["layers"][1]["width"], trusted["layers"][1]["height"]) == (1200, 900)
    assert "size_over_budget" not in _warning_codes(audit)


_SIZE_FALLBACK = "particle area size is over the engineering budget; kept, not rejected"
_POSITION_FALLBACK = "particle position is outside the engineering budget range; kept, not rejected"


@pytest.mark.parametrize("item,message", [
    ({"code": "size_over_budget", "width": 10}, _SIZE_FALLBACK),
    ({"code": "size_over_budget", "width": None, "height": 1, "budget_width": 1,
      "budget_height": 1, "source_width": 1, "source_height": 1}, _SIZE_FALLBACK),
    ({"code": "position_over_budget", "position": [1], "source_position": [1, 2],
      "budget_x": [0, 1], "budget_y": [0, 1]}, _POSITION_FALLBACK),
    ({"code": "position_over_budget"}, _POSITION_FALLBACK),
])
def test_over_budget_warning_falls_back_on_missing_numbers(item, message):
    (warning,) = particle_audit_warnings({"warnings": [item]})
    assert warning["message"] == message
