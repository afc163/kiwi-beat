"""Tests for the targeted layer-editing pipeline (EDIT_LAYERS) with a stub LLM.

Non-target layers are asserted by DSL deep-equality (not pixels) per plan.
"""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import EditError, RouterError, ValidationError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_common import iter_layers
from kiwibeat.pipelines.edit_layers import EditLayersPipeline
from kiwibeat.router import Router
from kiwibeat.core.types import AgentInput

from .conftest import stub_config


_GOOD = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10'/></svg>"
_EVIL = "<svg xmlns='http://www.w3.org/2000/svg'><script>x</script></svg>"


def _layer(lid, name, *, typ="layer", src="llm_svg", url="", svg=_GOOD, tr=(0, 2.0),
           parent=None, children=None, anim=None, **extra):
    pos = ({"a": True, "animation": [{"t": list(anim), "start": [0, 0, 0], "end": [5, 5, 0], "easing": [0, 0, 1, 1]}]}
           if anim else {"a": False, "value": [10, 10, 0]})
    d = {
        "id": lid, "name": name, "type": typ, "width": 10, "height": 10,
        "description": {"self": name, "composite": name}, "time_range": list(tr),
        "position": pos, "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1.0, 1.0, 1.0]}, "anchor": {"a": False, "value": [5, 5, 0]},
        "opacity": {"a": False, "value": 1.0},
    }
    if parent:
        d["parent"] = parent
    if typ == "layer":
        d["asset"] = ({"source": src, "format": "svg", "svg": svg, "url": url, "prompt": "p"}
                      if src == "llm_svg" else {"source": src, "format": "", "svg": "", "url": url, "prompt": ""})
    if children is not None:
        d["children"] = children
    d.update(extra)
    return d


def _car(duration=2.0):
    return {
        "meta": {"name": "car", "duration": duration, "fps": 30, "width": 800, "height": 450, "loop": True},
        "layers": [_layer("car", "车组", typ="null", children=[
            _layer("body", "车身", parent="car"),
            _layer("wheel_front", "轮子", parent="car", anim=(0, 1.0)),
            _layer("wheel_back", "轮子", parent="car", anim=(0, 1.0)),
        ])],
    }


def _find(dsl, lid):
    for layer in iter_layers(dsl["layers"]):
        if layer.get("id") == lid:
            return layer
    return None


class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls += 1
        if not self.responses:
            raise RuntimeError("Stub exhausted")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


def _config(tmp_path, **kw):
    return stub_config(
        output_root=tmp_path / "agent_output",
        **kw,
    )


def _deps(cfg, llm, debug=True):
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=debug)


def _edit(cfg, llm, **kw):
    return EditLayersPipeline().run(AgentInput(base_dsl=_car(), **kw), _deps(cfg, llm))


# ----------------------------------------------------------------- hard lock


# -------------------------------------------------------------- asset rules


def test_user_target_forge_url_fails(tmp_path):
    cfg = _config(tmp_path)
    base = {"meta": {"name": "u", "duration": 2.0, "fps": 30, "width": 400, "height": 400, "loop": False},
            "layers": [_layer("dog", "狗", src="user", url="https://x/dog.png")]}
    bad = copy.deepcopy(base)
    _find(bad, "dog")["asset"]["url"] = "https://x/INVENTED.png"
    with pytest.raises(ValidationError):
        EditLayersPipeline().run(
            AgentInput(base_dsl=base, target_layers=["dog"], edit_instruction="换成猫"),
            _deps(cfg, _StubLLM([bad, bad])),
        )


def test_replacement_key_must_be_target(tmp_path):
    cfg = _config(tmp_path)
    with pytest.raises(EditError):
        _edit(cfg, _StubLLM([_car()]), target_layers=["body"],
              replacement_assets={"wheel_front": "https://x/a.png"})


# ------------------------------------------------------ target resolution

def test_duplicate_id_raises(tmp_path):
    cfg = _config(tmp_path)
    dup = _car()
    _find(dup, "body")["id"] = "wheel_front"
    with pytest.raises(EditError):
        EditLayersPipeline().run(
            AgentInput(base_dsl=dup, target_layers=["wheel_front"], edit_instruction="x"),
            _deps(cfg, _StubLLM([dup])),
        )


def test_unknown_target_raises(tmp_path):
    cfg = _config(tmp_path)
    with pytest.raises(EditError):
        _edit(cfg, _StubLLM([_car()]), target_layers=["does_not_exist"], edit_instruction="x")


def test_instruction_without_target_raises(tmp_path):
    """Regression: edit_instruction with no target_layers used to be silently
    ignored (LLM not called, instruction effectively dropped). Now it must
    raise so the user knows to either pick a target or clear the instruction."""
    cfg = _config(tmp_path)
    with pytest.raises(EditError, match="no target layers"):
        _edit(cfg, _StubLLM([_car()]),
              target_layers=[], edit_instruction="让车身放大",
              meta_overrides={"duration": 4.0})


# -------------------------------------------------- LLM-output validations

def test_missing_target_retries_then_fails(tmp_path):
    cfg = _config(tmp_path)
    drop = _car()
    # remove wheel_front from the LLM output entirely
    drop["layers"][0]["children"] = [l for l in drop["layers"][0]["children"] if l["id"] != "wheel_front"]
    with pytest.raises(ValidationError):
        _edit(cfg, _StubLLM([drop, drop]), target_layers=["wheel_front"], edit_instruction="x")


# -------------------------------------------------- global meta overrides


def test_bad_meta_overrides_raises(tmp_path):
    cfg = _config(tmp_path)
    for ov in ({"duration": 0}, {"duration": -1}, {"fps": 0}, {"loop": "yes"}, {"unknown": 1}):
        with pytest.raises(EditError):
            EditLayersPipeline().run(
                AgentInput(base_dsl=_car(), meta_overrides=ov), _deps(cfg, _StubLLM([_car()])),
            )


# ------------------------------------------------------------ text layers


# ----------------------------------------------------- routing / version

def test_regenerate_with_targeting_raises():
    with pytest.raises(RouterError):
        Router.route(AgentInput(text="t", edit_instruction="x", regenerate=True, target_layers=["body"]))
    with pytest.raises(RouterError):
        Router.route(AgentInput(text="t", edit_instruction="x", regenerate=True, meta_overrides={"fps": 60}))


def _no_lottie_to_ge(*args, **kwargs):  # was default_converter().lottie_to_ge (no converter is shipped)
    raise AssertionError("lottie_to_ge must not be called")


def test_target_value_jump_is_bridged_without_crash(tmp_path, monkeypatch):
    # A target edit whose curves jump (loop restart) is bridged; logging the
    # bridge in _run_llm_edit must not fail (it once raised NameError on run_id).
    # no cairo needed: SVG check and rasterizing conversion are not under test here
    monkeypatch.setattr("kiwibeat.pipelines.edit_layers.validate_svg_assets", lambda *a, **k: None)
    converter = SimpleNamespace(dsl_to_lottie=lambda *a, **k: (None, {}),
                                lottie_to_ge=_no_lottie_to_ge)
    cfg = _config(tmp_path)
    ed = _car()
    _find(ed, "wheel_front")["scale"] = {"a": True, "animation": [
        {"t": [0, 1.0], "start": [1, 1, 1], "end": [1.5, 1.5, 1], "easing": [0, 0, 1, 1]},
        {"t": [1.0, 2.0], "start": [1, 1, 1], "end": [1.5, 1.5, 1], "easing": [0, 0, 1, 1]},
    ]}
    deps = _deps(cfg, _StubLLM([ed]))
    deps.converter = converter
    out = EditLayersPipeline().run(
        AgentInput(base_dsl=_car(), target_layers=["wheel_front"], edit_instruction="前轮循环放大"), deps)
    curves = _find(out.dsl, "wheel_front")["scale"]["animation"]
    assert len(curves) == 3 and curves[0]["end"] == [1.5, 1.5, 1] and curves[1]["end"] == [1, 1, 1]


def test_replaced_image_suffix_is_added_once_and_legacy_names_are_recognised(monkeypatch):
    from kiwibeat.pipelines.edit_layers import _apply_replacement_assets
    monkeypatch.setattr("kiwibeat.core.image_meta.fetch_image_size", lambda url, **kw: (10, 10))
    dsl = {"meta": {}, "layers": [
        _layer("a", "front", src="user", url="https://x/a.png"),
        _layer("b", "back·replaced", src="user", url="https://x/b.png"),
        _layer("c", "logo·已换图", src="user", url="https://x/c.png"),  # named by an earlier version
    ]}
    logs = []
    _apply_replacement_assets(dsl, {"a": "https://x/1.png", "b": "https://x/2.png", "c": "https://x/3.png"}, logs)
    assert [layer["name"] for layer in dsl["layers"]] == ["front·replaced", "back·replaced", "logo·已换图"]
    assert [layer["description"]["self"] for layer in dsl["layers"]] == ["image replaced by the user"] * 3
    assert [layer["asset"]["url"] for layer in dsl["layers"]] == [f"https://x/{i}.png" for i in (1, 2, 3)]


def test_target_errors_keep_the_model_feedback():
    from kiwibeat.pipelines.edit_layers import _require_targets_present, _validate_result_assets, _validate_target_timing
    with pytest.raises(ValidationError) as caught:
        _require_targets_present(_car(), {"ghost"})
    assert str(caught.value) == "the LLM output lacks the target layers ['ghost']"
    assert caught.value.model_feedback == "LLM 输出缺少目标图层 ['ghost']"
    late = _car()
    _find(late, "body")["time_range"] = [0, 9]
    with pytest.raises(ValidationError) as caught:
        _validate_target_timing(late, {"body"}, 2.0)
    assert str(caught.value) == "target layer body: time_range end 9 is outside [0,2.0]"
    assert caught.value.model_feedback == "目标图层 body 的 time_range 终点 9 超出 [0,2.0]"
    base = {"meta": {}, "layers": [_layer("dog", "狗", src="user", url="https://x/dog.png")]}
    forged = copy.deepcopy(base)
    _find(forged, "dog")["asset"]["url"] = "https://x/forged.png"
    with pytest.raises(ValidationError) as caught:
        _validate_result_assets(forged, base, {})
    assert caught.value.model_feedback == "图层 dog 出现非输入来源的 url(疑似伪造): https://x/forged.png"
