"""End-to-end tests for the secondary-edit pipeline (EDIT_DSL) using a stub LLM.

Exercises the real base→edit→restore→validate→IR→Lottie path, plus the
orchestrator-level normalize/route behavior for regenerate.
"""
from __future__ import annotations

import copy

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import EditError, ValidationError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.orchestrator import normalize_for_run
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_dsl import EditDslPipeline
from kiwibeat.router import Router
from kiwibeat.core.types import AgentInput, PipelineName

from .conftest import stub_config


_GOOD_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'>"
    "<rect width='10' height='10'/></svg>"
)
_EVIL_SVG = "<svg xmlns='http://www.w3.org/2000/svg'><script>x</script></svg>"


def _svg_layer(layer_id: str, svg: str = _GOOD_SVG):
    return {
        "id": layer_id, "name": layer_id, "type": "layer", "width": 10, "height": 10,
        "description": {"self": layer_id, "composite": layer_id},
        "time_range": [0, 2.0],
        "position": {"a": False, "value": [50, 50, 0]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1.0, 1.0, 1.0]},
        "anchor": {"a": False, "value": [5, 5, 0]},
        "opacity": {"a": False, "value": 1.0},
        "asset": {"source": "llm_svg", "format": "svg", "svg": svg, "url": "", "prompt": layer_id},
    }


def _user_layer(layer_id: str, url: str, source: str = "user"):
    layer = _svg_layer(layer_id)
    layer["asset"] = {"source": source, "url": url, "format": "", "prompt": ""}
    return layer


def _base(layers, w: int = 806, h: int = 606, duration: float = 2.0):
    return {
        "meta": {"name": "demo", "duration": duration, "fps": 30, "width": w, "height": h, "loop": True},
        "layers": layers,
    }


class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls.append({"system": system_prompt, "user": user_message, "mode": mode_hint})
        if not self.responses:
            raise RuntimeError("Stub LLM exhausted")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)  # pipeline mutates the result; isolate the fixture


def _config(tmp_path, **kw):
    return stub_config(
        output_root=tmp_path / "agent_output",
        **kw,
    )


def _deps(cfg, llm, debug=True):
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=debug)


def _edit(cfg, llm, **input_kw):
    inp = AgentInput(text="", edit_instruction="改一下", **input_kw)
    return EditDslPipeline().run(inp, _deps(cfg, llm))


# ---------------------------------------------------------------- happy path


# -------------------------------------------------- decision B: asset restore


# ----------------------------------------------- decision A: canvas handling


# --------------------------------------- base variants that used to mis-fire


# ------------------------------------------------------- base resolution

def test_edit_missing_base_raises(tmp_path):
    cfg = _config(tmp_path)
    with pytest.raises(EditError):
        EditDslPipeline().run(AgentInput(text="", edit_instruction="改"), _deps(cfg, _StubLLM([])))


def test_edit_parent_run_id_traversal_rejected(tmp_path):
    cfg = _config(tmp_path)
    with pytest.raises(EditError):
        EditDslPipeline().run(
            AgentInput(text="", edit_instruction="改", parent_run_id="../etc"),
            _deps(cfg, _StubLLM([])),
        )


def test_edit_size_guard(tmp_path):
    cfg = _config(tmp_path, max_base_dsl_chars=10)  # absurdly small
    with pytest.raises(EditError, match="too large"):
        _edit(cfg, _StubLLM([_base([_svg_layer("L1")])]), base_dsl=_base([_svg_layer("L1")]))


# --------------------------------------------------- prompt / injection guard


# ------------------------------------------------------------ version chain


# ----------------------------------------------------- validation + retry


def test_edit_validation_fails_after_retries(tmp_path):
    cfg = _config(tmp_path, allow_llm_svg=True)  # new SVG layers: KIWIBEAT_ALLOW_LLM_SVG=1 only
    base = _base([_svg_layer("L1")])
    bad = _base([_svg_layer("L1"), _svg_layer("L2", _EVIL_SVG)])
    with pytest.raises(ValidationError):
        _edit(cfg, _StubLLM([bad, bad]), base_dsl=base)


def test_edit_duplicate_ids_rejected_even_when_assets_can_be_restored(tmp_path):
    cfg = _config(tmp_path, lottie_image_mode="url", validation_retries=0)
    base = _base([_user_layer("product", "https://example.invalid/original.png")])
    bad = copy.deepcopy(base)
    bad["layers"].append(copy.deepcopy(bad["layers"][0]))
    with pytest.raises(ValidationError, match="id"):
        EditDslPipeline().run(
            AgentInput(base_dsl=base, edit_instruction="Float the product"),
            _deps(cfg, _StubLLM([bad]), debug=False),
        )


def test_edit_existing_non_asset_id_cannot_acquire_an_external_url(tmp_path):
    cfg = _config(tmp_path, lottie_image_mode="url", validation_retries=0)
    group = _svg_layer("group")
    group["type"] = "null"
    group.pop("asset")
    base = _base([group])
    edited = _base([_user_layer("group", "https://example.invalid/forged.png")])
    with pytest.raises(ValidationError, match="URL"):
        EditDslPipeline().run(
            AgentInput(base_dsl=base, edit_instruction="Float the group"),
            _deps(cfg, _StubLLM([edited]), debug=False),
        )


# ------------------------------------ orchestrator-level regenerate behavior

def test_regenerate_derives_layer_urls_from_base():
    base = _base([_user_layer("L1", "http://x/a.png"), _user_layer("L2", "http://x/b.png")])
    inp = AgentInput(text="原始", edit_instruction="整体放慢", regenerate=True, base_dsl=base)
    norm = normalize_for_run(inp)
    assert norm.edit_instruction is None
    assert "原始" in norm.text and "整体放慢" in norm.text
    assert norm.layer_urls == ["http://x/a.png", "http://x/b.png"]
    assert Router.route(norm) == PipelineName.WITH_LAYER_URLS


def test_regenerate_text_only_base_routes_text_only():
    base = _base([_svg_layer("L1")])  # no user assets
    norm = normalize_for_run(AgentInput(text="", edit_instruction="改色", regenerate=True, base_dsl=base))
    assert norm.layer_urls == []
    assert Router.route(norm) == PipelineName.TEXT_ONLY


def test_non_regenerate_edit_routes_edit_dsl():
    base = _base([_svg_layer("L1")])
    norm = normalize_for_run(AgentInput(text="", edit_instruction="改", base_dsl=base))
    assert norm.edit_instruction == "改"
    assert Router.route(norm) == PipelineName.EDIT_DSL


# --------------------------------- regenerate: retrieval modality + ref reminder

def test_regenerate_retrieved_base_auto_enables_retrieval():
    """A base built with image retrieval keeps that modality on redo."""
    base = _base([_user_layer("L1", "http://x/r.png", source="retrieved")])
    norm = normalize_for_run(
        AgentInput(text="", edit_instruction="重做", regenerate=True, base_dsl=base)
    )
    assert norm.enable_retrieval is True
    # retrieved isn't a user URL → falls back to TEXT_ONLY (re-retrieve, not reuse)
    assert Router.route(norm) == PipelineName.TEXT_ONLY


def test_regenerate_non_retrieved_base_does_not_enable_retrieval():
    base = _base([_svg_layer("L1")])
    norm = normalize_for_run(
        AgentInput(text="", edit_instruction="重做", regenerate=True, base_dsl=base)
    )
    assert norm.enable_retrieval is False




def test_external_image_identity_errors_keep_the_model_feedback():
    from kiwibeat.pipelines.edit_dsl import _validate_external_asset_identity
    base = _base([_user_layer("photo", "https://x/photo.png")])
    renumbered = copy.deepcopy(base)
    renumbered["layers"][0]["id"] = "photo_2"
    with pytest.raises(ValidationError) as caught:
        _validate_external_asset_identity(renumbered, base)
    assert str(caught.value) == "external image layer photo_2 must keep its original layer id (no renumbering)"
    assert caught.value.model_feedback == "外部图片层 photo_2 必须保留原始 Layer id，不得重新编号"
    forged = copy.deepcopy(base)
    forged["layers"][0]["asset"]["url"] = "https://x/forged.png"
    with pytest.raises(ValidationError) as caught:
        _validate_external_asset_identity(forged, base)
    assert caught.value.model_feedback == "图层 photo 引用了非输入来源的外部图片 URL"
