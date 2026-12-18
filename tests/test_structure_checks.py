"""Structural checks that used to fall to the compile step (core/validators/structure.py).

Without a converter (the default) a cyclic or dangling parent, duplicate ids or
a bad type were returned as success; now every pipeline raises a retryable
ValidationError on them, before anything else depends on the tree.
"""
from __future__ import annotations

import copy

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import ValidationError
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.structure import MAX_LISTED_PROBLEMS, validate_dsl_structure
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.text_only import TextOnlyPipeline
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.prompts.registry import PromptRegistry

from . import test_particle_generation as particle_case

_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10'/></svg>"


def _static(value):
    return {"a": False, "value": value}


def _layer(lid, *, kind="layer", parent=None, children=None, **extra):
    layer = {"id": lid, "name": lid, "type": kind, "width": 10, "height": 10,
             "description": {"self": lid, "composite": lid}, "time_range": [0, 1], "parent": parent,
             "children": children or [], "position": _static([20, 20, 0]), "anchor": _static([5, 5, 0]),
             "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1)}
    if kind == "layer":
        layer["asset"] = {"source": "llm_svg", "format": "svg", "url": "", "svg": _SVG, "prompt": lid}
    layer.update(extra)
    return layer


def _dsl(*layers):
    return {"meta": {"name": "t", "duration": 1, "fps": 30, "width": 100, "height": 100, "loop": False},
            "layers": list(layers)}


def _caught(dsl):
    with pytest.raises(ValidationError) as caught:
        validate_dsl_structure(dsl)
    assert type(caught.value) is ValidationError   # the plain class every pipeline retries on
    assert str(caught.value).startswith("DSL structure errors: ")
    return caught.value


def _error(dsl):
    """The diagnostic the retry sends the model (``model_feedback``)."""
    return _caught(dsl).model_feedback


# ----------------------------------------------------------------- accepted


def test_nested_children_with_matching_or_null_parent_pass():
    child = _layer("child", parent="group")
    orphan_style = _layer("plain")            # nested, parent null: the nesting is the parent
    group = _layer("group", kind="null", children=[child, orphan_style])
    group.pop("asset", None)
    validate_dsl_structure(_dsl(group, _layer("solo")))


def test_flat_parent_reference_from_the_root_passes():
    # The spec's flat form: a root layer names its parent by id (llm_svg_guard keeps those).
    group = _layer("group", kind="null")
    validate_dsl_structure(_dsl(group, _layer("child", parent="group")))


def test_particle_layers_without_time_range_pass_at_the_root_and_in_a_wrapper():
    root_particle = particle_case._particle_layer()
    wrapped = copy.deepcopy(root_particle)
    wrapped["id"] = "wrapped_particle"
    wrapped["parent"] = "wrapper"
    wrapper = _layer("wrapper", kind="null", children=[wrapped])
    validate_dsl_structure(_dsl(_layer("a"), root_particle, wrapper))


def test_absent_optional_fields_pass():
    layer = _layer("a")
    for key in ("time_range", "width", "height", "parent", "children"):
        layer.pop(key)
    validate_dsl_structure(_dsl(layer))


def test_zero_length_time_range_passes():
    validate_dsl_structure(_dsl(_layer("a", time_range=[0.5, 0.5])))


# ----------------------------------------------------------------- rejected


def test_parent_cycle_is_rejected():
    message = _error(_dsl(_layer("a", parent="b"), _layer("b", parent="a")))
    assert "循环" in message and "a" in message and "b" in message
    assert "parent forms a cycle: " in str(_caught(_dsl(_layer("a", parent="b"), _layer("b", parent="a"))))


def test_cycle_through_nesting_is_rejected():
    # a (root) names b as parent, b is nested in a.
    child = _layer("b", parent="a")
    assert "循环" in _error(_dsl(_layer("a", parent="b", children=[child])))


def test_self_parent_is_rejected():
    assert "循环" in _error(_dsl(_layer("a", parent="a")))


def test_dangling_parent_is_rejected():
    assert "不存在的图层 ghost_group" in _error(_dsl(_layer("a", parent="ghost_group")))


def test_duplicate_ids_are_rejected_also_across_depths():
    group = _layer("group", kind="null", children=[_layer("dup", parent="group")])
    message = _error(_dsl(group, _layer("dup")))
    assert "dup 出现 2 次" in message


@pytest.mark.parametrize("bad_id", [None, "", "   ", 7, ["x"]])
def test_missing_or_non_string_ids_are_rejected(bad_id):
    layer = _layer("x")
    layer["id"] = bad_id
    assert "缺少 id" in _error(_dsl(layer))


def test_nested_layer_naming_another_parent_is_rejected():
    other = _layer("other", kind="null")
    group = _layer("group", kind="null", children=[_layer("child", parent="other")])
    assert "嵌套在 group 的 children 中" in _error(_dsl(other, group))


@pytest.mark.parametrize("parent", ["", 3, {"id": "g"}])
def test_parent_must_be_an_id_or_null(parent):
    assert "parent=" in _error(_dsl(_layer("g", kind="null"), _layer("a", parent=parent)))


@pytest.mark.parametrize("kind", ["image", "group", None, ""])
def test_unknown_type_is_rejected(kind):
    assert "type=" in _error(_dsl(_layer("a", kind=kind)))


@pytest.mark.parametrize("children", [None, {"id": "x"}, "x"])
def test_children_must_be_a_list(children):
    layer = _layer("a")
    layer["children"] = children
    assert "children 必须是数组" in _error(_dsl(layer))


def test_non_object_child_is_rejected():
    layer = _layer("a")
    layer["children"] = ["oops"]
    assert "layers[0].children[0] 必须是图层对象" in _error(_dsl(layer))


@pytest.mark.parametrize("key", ["width", "height", "fps", "duration"])
@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), "30", True, None])
def test_meta_numbers_must_be_positive_and_finite(key, value):
    dsl = _dsl(_layer("a"))
    dsl["meta"][key] = value
    assert f"meta.{key}" in _error(dsl)


def test_missing_meta_number_is_rejected():
    dsl = _dsl(_layer("a"))
    del dsl["meta"]["fps"]
    assert "meta.fps" in _error(dsl)


@pytest.mark.parametrize("value", ["10", None, float("nan"), float("inf"), True, [10]])
def test_layer_size_must_be_finite_when_present(value):
    assert "width 必须是有限数值" in _error(_dsl(_layer("a", width=value)))


@pytest.mark.parametrize("span, text", [
    ([1, 0.5], "起点 1 晚于终点 0.5"),
    ([0], "time_range 必须是"),
    ([0, "1"], "time_range 必须是"),
    ([0, float("inf")], "time_range 必须是"),
    (None, "time_range 必须是"),
    ("0-1", "time_range 必须是"),
])
def test_time_range_is_two_ordered_finite_numbers(span, text):
    assert text in _error(_dsl(_layer("a", time_range=span)))


def test_top_level_shape_is_required():
    with pytest.raises(ValidationError):
        validate_dsl_structure([])
    assert "layers 必须是数组" in _error({"meta": _dsl()["meta"], "layers": {}})
    assert "meta 必须是对象" in _error({"layers": []})


def test_message_lists_a_bounded_number_of_problems():
    layers = [_layer(f"l{i}", parent=f"ghost{i}") for i in range(20)]
    message = _error(_dsl(*layers))
    assert message.count("不存在的图层") == MAX_LISTED_PROBLEMS
    assert f"另有 {20 - MAX_LISTED_PROBLEMS} 处" in message
    # Fits the retry feedback (validation_error_feedback keeps 600 characters).
    assert len(message) < 600
    english = str(_caught(_dsl(*layers)))
    assert english.count("names a missing layer") == MAX_LISTED_PROBLEMS
    assert f"and {20 - MAX_LISTED_PROBLEMS} more" in english


# ---------------------------------------------------------------- pipelines


class _LLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_text(self, *args, **kwargs):
        return "asset"

    def generate_dsl(self, system, user, **kwargs):
        self.calls.append(user)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


def _deps(tmp_path, llm, retries=1, **config):
    cfg = AgentConfig(output_root=tmp_path, validation_retries=retries, motion_check=False,
                      lottie_image_mode="url", **config)
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, run_id="structure", debug=False)


def _cyclic():
    return _dsl(_layer("a", parent="b"), _layer("b", parent="a"))


def test_text_only_retries_a_cyclic_parent_and_never_returns_it(tmp_path):
    llm = _LLM([_cyclic(), _cyclic()])
    with pytest.raises(ValidationError) as caught:
        TextOnlyPipeline().run(AgentInput(text="t", canvas_size=(100, 100)), _deps(tmp_path, llm))
    assert len(llm.calls) == 2 and "循环" in caught.value.model_feedback and "cycle" in str(caught.value)
    assert describe_failure(caught.value)["error_code"] == "MODEL_RESULT_INVALID"


def test_text_only_accepts_the_corrected_retry(tmp_path):
    llm = _LLM([_dsl(_layer("a", parent="ghost_group")), _dsl(_layer("a"))])
    out = TextOnlyPipeline().run(AgentInput(text="t", canvas_size=(100, 100)), _deps(tmp_path, llm))
    assert len(llm.calls) == 2 and [layer["id"] for layer in out.dsl["layers"]] == ["a"]


_URL = "https://cdn.example.test/structure.png"


def _image(lid, **extra):
    layer = _layer(lid, **extra)
    layer["asset"] = {"source": "user", "url": _URL, "format": "", "prompt": ""}
    return layer


def _run_layers(tmp_path, monkeypatch, responses, retries=1):
    metas = [LayerSplitResult(url=_URL, extra={"idx": 0, "image_width": 10, "image_height": 10, "summary": "s"})]
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    llm = _LLM(responses)
    inp = AgentInput(text="t", layer_urls=[_URL], canvas_size=(100, 100), output_format=OutputFormat.IR)
    return WithLayerUrlsPipeline().run(inp, _deps(tmp_path, llm, retries)), llm


def test_with_layer_urls_feeds_the_structural_error_back(tmp_path, monkeypatch):
    bad = _dsl(_image("photo", parent="ghost_group"))
    out, llm = _run_layers(tmp_path, monkeypatch, [bad, _dsl(_image("photo"))])
    assert len(llm.calls) == 2 and "不存在的图层 ghost_group" in llm.calls[1]
    assert out.warnings == []


def test_with_layer_urls_never_downgrades_a_structural_error(tmp_path, monkeypatch):
    # A caller image with a bad type is named as such, not as a dropped layer.
    bad = _dsl(_image("photo", kind="image"))
    with pytest.raises(ValidationError, match="type=") as caught:
        _run_layers(tmp_path, monkeypatch, [bad, bad])
    assert type(caught.value) is ValidationError


def test_particle_pipeline_rejects_a_dangling_parent(tmp_path, monkeypatch):
    bad = particle_case._model_dsl("https://example.com/product.png")
    bad["layers"][0]["parent"] = "ghost_group"
    llm = particle_case._StubLLM([bad, bad])
    with pytest.raises(ValidationError, match="names a missing layer ghost_group") as caught:
        particle_case._run_particle_stub(tmp_path, monkeypatch, llm)
    assert "不存在的图层 ghost_group" in caught.value.model_feedback
    assert len(llm.calls) == 2 and "ghost_group" in llm.calls[1]["user"]
