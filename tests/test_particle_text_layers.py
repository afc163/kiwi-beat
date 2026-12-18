"""``text_layers`` together with ``particle_effects`` (WITH_PARTICLE_EFFECTS pipeline)."""

from __future__ import annotations

import copy

import pytest

from kiwibeat.core.errors import ValidationError
from kiwibeat.core.particle_contract import check_particle_structure
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.text_layers import parse_text_layers

from .test_particle_generation import _StubLLM, _deps, _model_dsl, _particle_effects, _validate

URL = "https://example.com/product.png"
PARTICLE_ID = "particle_reward__system_01"
RAW_TEXT = {"id": "title", "content": "示例标题", "bbox": [100, 40, 200, 50], "font_family": "AlibabaPuHuiTi",
            "font_size": 36, "color": "#FFD700", "align": "center", "letter_spacing": 2}


def _static(value):
    return {"a": False, "value": value}


def _text(spec, **props):
    """A text layer as the model writes it from the prompt: flat style, given position."""
    px, py = spec["position"]
    layer = {
        "id": spec["id"], "name": spec["content"], "type": "text", "width": spec["bbox"][2],
        "height": spec["bbox"][3], "description": {"self": spec["content"], "composite": spec["content"]},
        "parent": None, "time_range": [0, 4], "content": spec["content"], "font": spec["font"],
        "size": spec["size"], "color": spec["color"], "align": spec["align"],
        "letter_spacing": spec["letter_spacing"], "position": _static([px, py, 3]),
        "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]),
        "opacity": _static(1), "children": [],
    }
    layer.update(props)
    return layer


def _response(*extra_layers):
    model = _model_dsl(URL)
    model["layers"].extend(copy.deepcopy(extra_layers))
    return model


def _run(tmp_path, monkeypatch, llm, specs, *, retries=1, metas=None):
    metas = metas or [LayerSplitResult(url=URL)]
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    return WithParticleEffectsPipeline().run(AgentInput(
        text="加金币爆发", layer_urls=[URL], canvas_size=(400, 400), output_format=OutputFormat.IR,
        particle_effects=_particle_effects(), text_layers=specs,
    ), _deps(tmp_path, llm, retries=retries))


# --- success ---------------------------------------------------------------------


# --- retries -----------------------------------------------------------------------


def test_text_error_without_retry_budget_fails_the_request(tmp_path, monkeypatch):
    [spec] = parse_text_layers([RAW_TEXT])
    llm = _StubLLM([_response()])
    with pytest.raises(ValidationError, match=r"text asset title \(示例标题\) is missing from the output") as caught:
        _run(tmp_path, monkeypatch, llm, [spec], retries=0)
    assert "文字素材 title（示例标题） 在输出中缺失" in caught.value.model_feedback
    assert len(llm.calls) == 1


def test_text_spec_id_equal_to_particle_id_cannot_slip_through_the_repair(tmp_path, monkeypatch):
    # The router rejects this request; the pipeline still refuses to create the clash.
    [spec] = parse_text_layers([{**RAW_TEXT, "id": PARTICLE_ID}])
    llm = _StubLLM([_response(_text(spec, id="headline"))])
    with pytest.raises(ValidationError, match="must be unique") as caught:
        _run(tmp_path, monkeypatch, llm, [spec], retries=0)
    assert "全局唯一" in caught.value.model_feedback


def test_text_parented_to_a_particle_is_rejected(tmp_path, monkeypatch):
    [spec] = parse_text_layers([RAW_TEXT])
    llm = _StubLLM([_response(_text(spec, parent=PARTICLE_ID))])
    with pytest.raises(ValidationError, match="have a Particle Layer as parent") as caught:
        _run(tmp_path, monkeypatch, llm, [spec], retries=0)
    assert "Particle Layer 为 parent" in caught.value.model_feedback


def test_text_nested_inside_a_particle_is_not_kept(tmp_path, monkeypatch):
    [spec] = parse_text_layers([RAW_TEXT])
    model = _response()
    model["layers"][1]["children"] = [_text(spec, parent=PARTICLE_ID)]
    llm = _StubLLM([model])
    with pytest.raises(ValidationError, match="is missing from the output") as caught:
        _run(tmp_path, monkeypatch, llm, [spec], retries=0)
    assert "在输出中缺失" in caught.value.model_feedback


# --- structure check -----------------------------------------------------------------

def test_particle_structure_check():
    [spec] = parse_text_layers([RAW_TEXT])
    trusted, _ = _validate(_response(_text(spec)))
    particles = copy.deepcopy([trusted["layers"][1]])
    check_particle_structure(trusted, particles)

    nested = copy.deepcopy(trusted)
    nested["layers"][0]["children"] = [nested["layers"].pop(1)]
    with pytest.raises(ValidationError, match="top-level") as caught:
        check_particle_structure(nested)
    assert "顶层" in caught.value.model_feedback
    duplicated = copy.deepcopy(trusted)
    duplicated["layers"][2]["id"] = "product"
    with pytest.raises(ValidationError, match=r"duplicated: \['product'\]") as caught:
        check_particle_structure(duplicated)
    assert "重复: ['product']" in caught.value.model_feedback
    parented = copy.deepcopy(trusted)
    parented["layers"][2]["parent"] = PARTICLE_ID
    with pytest.raises(ValidationError, match="Particle Layer as parent: title") as caught:
        check_particle_structure(parented)
    assert "Particle Layer 为 parent: title" in caught.value.model_feedback
    changed = copy.deepcopy(trusted)
    changed["layers"][1]["position"] = _static([0, 0, 0])
    check_particle_structure(changed)
    with pytest.raises(ValidationError, match="must not change a Particle Layer") as caught:
        check_particle_structure(changed, particles)
    assert "不能改动 Particle Layer" in caught.value.model_feedback
