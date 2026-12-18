"""Animated anchors: design-bridge plays the anchor static (its first value),
so a changing anchor animation is a validation error in generation, and in an
edit only the ones its base already had stay (with a warning).

All DSLs are tiny and built here.
"""
from __future__ import annotations

import copy
import json

import pytest

from kiwibeat import bridge, cli
from kiwibeat.core.errors import ValidationError
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.animation_schema import (
    anchor_motion_layer_ids, anchor_motion_warnings, validate_animation_schema,
)
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_dsl import EditDslPipeline
from kiwibeat.pipelines.edit_layers import EditLayersPipeline
from kiwibeat.pipelines.text_only import TextOnlyPipeline
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.prompts.registry import PromptRegistry

from .conftest import stub_config
from .test_cmd_prepare import layers_answer, layers_request, prepare

RECT_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 40 40'><rect width='40' height='40' fill='#e33'/></svg>"
EASE = [0.42, 0, 0.58, 1]


def _sliding_anchor(start=(20, 20, 0), end=(0, 0, 0)) -> dict:
    return {"a": True, "animation": [{"t": [0, 1], "start": list(start), "end": list(end), "easing": EASE}]}


def _held_anchor(value=(20, 20, 0)) -> dict:
    return {"a": True, "animation": [{"t": [0, 1], "start": list(value), "end": list(value), "easing": EASE},
                                     {"t": [1, 2], "start": list(value), "end": list(value), "easing": EASE}]}


def _box(layer_id="box", *, anchor=None, **extra) -> dict:
    layer = {
        "id": layer_id, "name": layer_id, "type": "layer", "width": 40, "height": 40, "time_range": [0, 2],
        "description": {"self": layer_id, "composite": layer_id},
        "asset": {"source": "llm_svg", "format": "svg", "svg": RECT_SVG, "prompt": layer_id},
        "position": {"a": True, "animation": [{"t": [0, 1], "start": [100, 40, 0], "end": [100, 160, 0],
                                               "easing": EASE}]},
        "rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
        "anchor": anchor or {"a": False, "value": [20, 20, 0]}, "opacity": {"a": False, "value": 1},
    }
    layer.update(extra)
    return layer


def _dsl(*layers) -> dict:
    return {"meta": {"name": "anchors", "duration": 2, "fps": 30, "width": 200, "height": 200, "loop": True},
            "layers": list(layers)}


# --- the rule ---------------------------------------------------------------------------------

def test_a_changing_anchor_animation_is_an_error_for_the_model():
    with pytest.raises(ValidationError) as caught:
        validate_animation_schema(_dsl(_box("a"), _box("b", anchor=_sliding_anchor())))
    exc = caught.value
    assert type(exc) is ValidationError
    assert str(exc).startswith("anchor animation is not supported: the anchor of layer(s) b changes over time")
    assert "position, rotation or scale" in str(exc)
    assert exc.model_feedback.startswith("图层 b 的 anchor 写成了随时间变化的动画")
    assert "position / rotation / scale" in exc.model_feedback


def test_every_offending_layer_is_named_children_included():
    child = _box("child", anchor=_sliding_anchor(), parent="group")
    group = _box("group", anchor=_sliding_anchor((0, 0, 0), (5, 0, 0)), children=[child])
    with pytest.raises(ValidationError) as caught:
        validate_animation_schema(_dsl(group))
    assert "layer(s) group, child changes" in str(caught.value)
    assert anchor_motion_layer_ids(_dsl(group)) == ["group", "child"]


def test_an_anchor_animation_holding_one_value_is_no_error():
    dsl = _dsl(_box(anchor=_held_anchor()))
    before = copy.deepcopy(dsl)
    validate_animation_schema(dsl)
    assert dsl == before                          # left as written (nothing collapses it to static)
    assert anchor_motion_layer_ids(dsl) == []


def test_layers_outside_the_checked_ids_are_not_checked():
    dsl = _dsl(_box("a"), _box("b", anchor=_sliding_anchor()))
    validate_animation_schema(dsl, layer_ids={"a"})
    with pytest.raises(ValidationError):
        validate_animation_schema(dsl, layer_ids={"b"})


def test_a_schema_error_is_reported_before_the_anchor_rule():
    broken = _box("b", anchor=_sliding_anchor())
    broken["opacity"] = {"a": True, "animation": []}
    with pytest.raises(ValidationError, match="opacity.animation must be a non-empty array") as caught:
        validate_animation_schema(_dsl(broken))
    assert "opacity.animation 必须是非空数组" in caught.value.model_feedback


def test_with_a_base_only_new_anchor_animations_are_errors():
    base = _dsl(_box("kept", anchor=_sliding_anchor()), _box("plain"))
    retimed = copy.deepcopy(base)
    retimed["layers"][0]["anchor"]["animation"][0]["t"] = [0, 2]       # an edit may change its own timing
    validate_animation_schema(retimed, anchor_base=base)

    added = copy.deepcopy(base)
    added["layers"][1]["anchor"] = _sliding_anchor()
    with pytest.raises(ValidationError) as caught:
        validate_animation_schema(added, anchor_base=base)
    assert "layer(s) plain changes" in str(caught.value) and "the base DSL has no anchor animation" in str(caught.value)
    assert caught.value.model_feedback.startswith("图层 plain 的 anchor 在编辑结果里新增了随时间变化的动画（基底 DSL 中")


def test_the_warning_names_the_kept_anchor_animations():
    dsl = _dsl(_box("kept", anchor=_sliding_anchor()), _box("plain"), _box("held", anchor=_held_anchor()))
    [warning] = anchor_motion_warnings(dsl, stage="validate_dsl")
    assert warning["code"] == "anchor_animation_unsupported" and warning["stage"] == "validate_dsl"
    assert warning["layer_id"] == "kept" and warning["layer_ids"] == ["kept"] and warning["count"] == 1
    assert warning["message"].startswith("1 layer(s) keep the anchor animation of the base DSL (kept)")
    assert anchor_motion_warnings(_dsl(_box("plain")), stage="validate_dsl") == []
    assert anchor_motion_warnings(dsl, stage="validate_dsl", layer_ids={"plain"}) == []


# --- generation pipelines: an error the model is told about --------------------------------

class _Model:
    def __init__(self, *answers):
        self.answers = [copy.deepcopy(answer) for answer in answers]
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, **kwargs):
        self.calls.append(user_message)
        return self.answers.pop(0)

    def generate_text(self, *args, **kwargs):
        raise RuntimeError("no vision model in this test")


def _deps(tmp_path, model, *, retries=1):
    cfg = stub_config(output_root=tmp_path / "out", validation_retries=retries)
    return PipelineDeps(llm=model, prompts=PromptRegistry(cfg), config=cfg)


def test_text_only_retries_an_answer_with_a_moving_anchor(tmp_path):
    model = _Model(_dsl(_box(anchor=_sliding_anchor())), _dsl(_box()))
    out = TextOnlyPipeline().run(AgentInput(text="a box drops", canvas_size=(200, 200)), _deps(tmp_path, model))
    assert len(model.calls) == 2 and out.dsl["layers"][0]["anchor"] == {"a": False, "value": [20, 20, 0]}

    with pytest.raises(ValidationError, match="anchor animation is not supported"):
        TextOnlyPipeline().run(AgentInput(text="a box drops", canvas_size=(200, 200)),
                               _deps(tmp_path, _Model(_dsl(_box(anchor=_sliding_anchor()))), retries=0))


def _particle_layer() -> dict:
    return {
        "id": "sparks", "name": "sparks", "type": "particle", "width": 100, "height": 50,
        "description": {"self": "sparks", "composite": "sparks"},
        "position": {"a": False, "value": [100, 100, 2]},
        "particle": {"shape": {"type": 2, "shape": "Cone", "arcMode": 0, "angle": 20, "radius": 0.5, "arc": 180},
                     "options": {"maxCount": 30, "startLifetime": [0, 1.5]},
                     "emission": {"rateOverTime": [0, 0], "bursts": [{"time": 0, "count": 10, "cycles": 1}]}},
    }


def test_the_particle_pipeline_sends_the_anchor_diagnostic_back(tmp_path, monkeypatch):
    url = "https://example.com/anchor/product.png"
    effects = [{"motion_profile": {"behavior_summary": "sparks", "entry_side": "centre",
                                   "motion_direction": "outward", "motion_scope": "centre",
                                   "emission_pattern": "source_defined"},
                "particle_layers": [_particle_layer()]}]
    product = _box("product", asset={"source": "user", "url": url, "format": "", "prompt": ""},
                   anchor=_sliding_anchor())
    bad = _dsl(product, _particle_layer())
    good = copy.deepcopy(bad)
    good["layers"][0]["anchor"] = {"a": False, "value": [20, 20, 0]}
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=url)])
    model = _Model(bad, good)
    out = WithParticleEffectsPipeline().run(AgentInput(
        text="sparks", layer_urls=[url], canvas_size=(200, 200), output_format=OutputFormat.IR,
        particle_effects=effects), _deps(tmp_path, model))
    assert len(model.calls) == 2
    assert "anchor 写成了随时间变化的动画" in model.calls[1]
    assert out.dsl["layers"][0]["anchor"]["a"] is False


def test_check_rejects_a_moving_anchor_with_the_model_diagnostic(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bridge, "available", lambda: False)
    code, prepared = prepare(capsys, layers_request(tmp_path), tmp_path / "ctx")
    assert code == 0, prepared
    urls = json.loads((tmp_path / "ctx" / "context.json").read_text(encoding="utf-8"))["request"]["layer_urls"]
    answer = layers_answer(urls)
    answer["layers"][1]["anchor"] = _sliding_anchor((100, 40, 0), (100, 0, 0))     # the title
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps(answer), encoding="utf-8")
    for extra in ((), ("--final",)):
        code = cli.main(["check", "--context", str(tmp_path / "ctx"), "--input", str(raw),
                         "--output", str(tmp_path / "final.json"), *extra])
        result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 1 and result["error_code"] == "MODEL_RESULT_INVALID" and result["soft"] is False, result
        assert "anchor animation is not supported" in result["error_message"]
        assert "图层 title 的 anchor 写成了随时间变化的动画" in result["model_feedback"]


# --- edit pipelines: kept from the base with a warning, new ones are errors -----------------

def _base() -> dict:
    return _dsl(_box("swing", anchor=_sliding_anchor()), _box("still", position={"a": False, "value": [50, 50, 1]}))


def test_edit_dsl_keeps_the_base_anchor_animation_with_a_warning(tmp_path):
    base = _base()
    out = EditDslPipeline().run(AgentInput(text="", edit_instruction="slower", base_dsl=copy.deepcopy(base)),
                                _deps(tmp_path, _Model(base)))
    assert out.dsl["layers"][0]["anchor"] == base["layers"][0]["anchor"]
    [warning] = [w for w in out.warnings if w["code"] == "anchor_animation_unsupported"]
    assert warning["layer_ids"] == ["swing"] and warning["stage"] == "validate_dsl"


def test_edit_dsl_rejects_a_new_anchor_animation(tmp_path):
    base = _base()
    edited = copy.deepcopy(base)
    edited["layers"][1]["anchor"] = _sliding_anchor()
    model = _Model(edited, base)
    out = EditDslPipeline().run(AgentInput(text="", edit_instruction="slower", base_dsl=copy.deepcopy(base)),
                                _deps(tmp_path, model))
    assert len(model.calls) == 2 and out.dsl["layers"][1]["anchor"]["a"] is False
    with pytest.raises(ValidationError, match="layer\\(s\\) still changes"):
        EditDslPipeline().run(AgentInput(text="", edit_instruction="slower", base_dsl=copy.deepcopy(base)),
                              _deps(tmp_path, _Model(edited), retries=0))


def test_edit_layers_new_anchor_animation_on_a_target_is_an_error_kept_ones_warn(tmp_path):
    base = _base()
    edited = copy.deepcopy(base)
    edited["layers"][1]["anchor"] = _sliding_anchor()
    with pytest.raises(ValidationError, match="layer\\(s\\) still changes"):
        EditLayersPipeline().run(
            AgentInput(base_dsl=copy.deepcopy(base), target_layers=["still"], edit_instruction="sway"),
            _deps(tmp_path, _Model(edited), retries=0))

    # The target is unchanged; the untouched layer keeps its base anchor animation.
    out = EditLayersPipeline().run(
        AgentInput(base_dsl=copy.deepcopy(base), target_layers=["still"], edit_instruction="sway"),
        _deps(tmp_path, _Model(base)))
    assert out.dsl["layers"][0]["anchor"] == base["layers"][0]["anchor"]
    [warning] = [w for w in out.warnings if w["code"] == "anchor_animation_unsupported"]
    assert warning["layer_ids"] == ["swing"]


# --- design-bridge itself ---------------------------------------------------------------------

@pytest.mark.skipif(not bridge.available(), reason="Node or the bridge npm packages are not installed")
def test_design_bridge_only_warns_about_a_moving_anchor():
    """Why this is our error: design-bridge accepts the DSL and freezes the
    anchor (warning P015); written static, there is no warning."""
    moving = _dsl(_box(anchor=_sliding_anchor()))
    result = bridge.validate_dsl(moving)
    assert result["ok"] is True and [w["code"] for w in result["warnings"]] == ["P015"]
    with pytest.raises(ValidationError):
        validate_animation_schema(moving)
    still = _dsl(_box())
    validate_animation_schema(still)
    result = bridge.validate_dsl(still)
    assert result["ok"] is True and result["warnings"] == []
