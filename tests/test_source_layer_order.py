from __future__ import annotations

import copy
import re

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import ValidationError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.from_ref_image import FromRefImagePipeline
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat, PipelineName
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.source_layer_order import (
    restore_source_group_order,
    restore_source_layer_order,
)


def _layer(lid, z=0, *, image=True):
    layer = {
        "id": lid, "name": "same name", "type": "layer" if image else "null",
        "width": 50, "height": 40,
        "description": {"self": "asset", "composite": "reference"},
        "time_range": [0, 2], "parent": None, "children": [],
        "position": {"a": False, "value": [15, 25, z]},
        "anchor": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "opacity": {"a": False, "value": 1},
    }
    if image:
        layer["asset"] = {"source": "user", "url": f"https://example.invalid/{lid}.png?q=1"}
    return layer


def _dsl(*layers):
    return {
        "meta": {"width": 200, "height": 100, "duration": 2, "fps": 30, "loop": True},
        "layers": list(layers),
    }


def _metas(*ids):
    return [LayerSplitResult(
        url=_layer(lid)["asset"]["url"], bbox=(15, 25, 50, 40),
        extra={"canvas_size": [200, 100], "source_index": i, "source_z": i,
               "layer_id": "source_" + lid},
    ) for i, lid in enumerate(ids)]


@pytest.mark.parametrize("problem", ["missing", "duplicate_url", "duplicate_id", "changed_url", "wrong_type"])
def test_ambiguous_source_binding_is_rejected(problem):
    back, front = _layer("back"), _layer("front")
    dsl = _dsl(back, front)
    if problem == "missing":
        dsl["layers"].pop()
    elif problem == "duplicate_url":
        extra = copy.deepcopy(front)
        extra["id"] = "copy"
        dsl["layers"].append(extra)
    elif problem == "duplicate_id":
        front["id"] = back["id"]
    elif problem == "changed_url":
        front["asset"]["url"] += "&invented=1"
    else:
        front["type"] = "null"
    with pytest.raises(ValidationError):
        restore_source_layer_order(dsl, _metas("back", "front"))


@pytest.mark.parametrize("position", [None, {"a": False, "value": [15, 25]}, {"a": True, "animation": []}])
def test_no_position_or_xy_is_invented(position):
    front = _layer("front")
    front["position"] = position
    with pytest.raises(ValidationError):
        restore_source_layer_order(_dsl(front), _metas("front"))


def test_non_z_errors_still_fail_normal_animation_validation():
    front = _layer("front")
    front["position"]["value"][0] = "bad x"
    dsl = _dsl(front)
    restore_source_layer_order(dsl, _metas("front"))
    with pytest.raises(ValidationError):
        validate_animation_schema(dsl)


class _FakeLayoutSplitter:  # a splitter that keeps the source layer order (Ming layout), as a plain class
    preserves_source_order = True

    def __init__(self, metas):
        self.metas = metas

    def split(self, url):
        return copy.deepcopy(self.metas)


class _FakePlainSplitter:
    def __init__(self, metas):
        self.metas = metas

    def split(self, url):
        return copy.deepcopy(self.metas)


class _LLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def generate_text(self, *args, **kwargs):
        return "a reference asset"

    def generate_dsl(self, system, user, **kwargs):
        self.calls.append((system, user))
        return copy.deepcopy(next(self.responses))


def _run(tmp_path, monkeypatch, responses, *, mode="ming", retries=0, converter=None):
    metas = _metas("back", "middle", "front")
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda _, **_kw: (50, 40))
    config = AgentConfig(output_root=tmp_path, validation_retries=retries, lottie_image_mode="url",
                         motion_check=False)  # fixtures are still pictures; motion check has its own tests
    llm = _LLM(responses)
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(config), config=config,
                        splitter=(_FakeLayoutSplitter if mode == "ming" else _FakePlainSplitter)(metas),
                        run_id="source-order-test", debug=False)
    if converter is not None:
        deps.converter = converter
    if mode == "layers":
        # The plain layer_urls control: a request that opted out of order keeping.
        out = WithLayerUrlsPipeline(layer_metas=metas).run(
            AgentInput(text="animate", layer_urls=[m.url for m in metas], output_format=OutputFormat.IR,
                       preserve_layer_order=False), deps,
        )
    else:
        out = FromRefImagePipeline().run(
            AgentInput(text="animate", ref_image_url="https://example.invalid/reference.png",
                       use_ref_splitter=True, output_format=OutputFormat.IR), deps,
        )
    return out, llm


@pytest.mark.parametrize("problem", ["duplicate", "mismatched", "missing_metadata"])
def test_invalid_source_mapping_fails_before_enrichment_or_llm(tmp_path, monkeypatch, problem):
    metas = _metas("back", "front")
    urls = [m.url for m in metas]
    if problem == "duplicate":
        metas.append(copy.deepcopy(metas[0]))
        urls.append(urls[0])
    elif problem == "mismatched":
        urls.reverse()
    else:
        metas = None
    monkeypatch.setattr(
        WithLayerUrlsPipeline, "_enrich_layer_metas",
        lambda *args: pytest.fail("must reject before enrichment"),
    )
    config = AgentConfig(output_root=tmp_path)
    llm = _LLM([])
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(config), config=config, debug=False)
    with pytest.raises(ValidationError, match="one layer meta per layer URL and no repeated URL"):
        WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True).run(
            AgentInput(layer_urls=urls, output_format=OutputFormat.IR), deps,
        )
    assert llm.calls == []


def test_source_z_never_appears_in_particle_model_input():
    _, user = PromptRegistry(AgentConfig()).build(
        PipelineName.WITH_PARTICLE_EFFECTS, "animate", layer_metas=_metas("back"),
        particle_effects=[], preserve_source_order=True,
    )
    assert "source_z=0 (只读)" not in user


def _sortable_group():
    group = _layer("group", 0, image=False)
    group["children"] = [_layer("middle", 1), _layer("front", 2)]
    for child in group["children"]:
        child["parent"] = "group"
    return _dsl(_layer("back", 0), group)


def test_group_z_repair_does_not_guess_three_dimensional_geometry():
    dsl = _sortable_group()
    dsl["layers"][1]["rotation"]["value"][0] = 15
    reports = restore_source_layer_order(dsl, _metas("back", "middle", "front"))
    before = copy.deepcopy(dsl)
    assert restore_source_group_order(dsl, reports)[0]["reason"] == "non_2d_group_order"
    assert before == dsl


def test_ming_opacity_retry_is_bounded_and_never_returns_invalid_dsl(tmp_path, monkeypatch):
    bad = _dsl(_layer("back", 0), _layer("middle", 1), _layer("front", 2))
    bad["layers"][-1]["opacity"] = {"a": True, "animation": [
        {"t": [0, 1], "start": [1], "end": [0], "easing": [0, 0, 1, 1]},
        {"t": [1, 2], "start": [1], "end": [0], "easing": [0, 0, 1, 1]},
    ]}
    with pytest.raises(ValidationError, match="opacity.*does not equal the previous curve's end") as caught:
        _run(tmp_path, monkeypatch, [bad, bad], retries=1)
    assert re.search("opacity.*不连续", caught.value.model_feedback)


