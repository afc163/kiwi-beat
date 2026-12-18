"""Exercise animation validation through the router and real model JSON parser."""
from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from kiwibeat.config import AgentConfig, LLMProviderConfig
from kiwibeat.core.errors import ValidationError
from kiwibeat.llm.client import LLMClient
from kiwibeat.orchestrator import run
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat


_URL = "https://example.invalid/product.png"
_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
    "<rect width='100' height='100'/></svg>"
)


@pytest.fixture(params=["text", "layers", "ref_split", "ref_full", "particle"])
def generation(request, tmp_path, monkeypatch):
    mode = request.param
    ordinary = {
        "id": "product", "name": "Product", "type": "layer",
        "width": 100, "height": 100,
        "description": {"self": "Product", "composite": "Main subject"},
        "time_range": [0, 2],
        "position": {"a": False, "value": [200, 200, 1]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "anchor": {"a": False, "value": [50, 50, 0]},
        "opacity": {"a": False, "value": 1},
        "asset": {"source": "user", "url": _URL, "format": "", "prompt": ""},
        "children": [],
    }
    if mode in ("text", "ref_full"):
        ordinary["asset"] = {
            "source": "llm_svg", "url": "", "format": "svg", "svg": _SVG,
            "prompt": "A square",
        }
    particle = {
        "id": "reward", "name": "Reward", "type": "particle",
        "width": 100, "height": 100,
        "description": {"self": "Local burst", "composite": "Product reward"},
        "position": {"a": False, "value": [200, 200, 2]},
        "particle": {
            "shape": {"type": 2, "shape": "Cone", "radius": 0.1},
            "options": {"maxCount": 20, "startLifetime": [0, 1]},
            "emission": {
                "rateOverTime": [0, 5],
                "bursts": [{"time": 0, "count": 10, "cycles": 1, "interval": 0}],
            },
        },
    }
    dsl = {
        "meta": {"name": "Demo", "duration": 2, "fps": 30, "width": 400,
                 "height": 400, "loop": False},
        "layers": [ordinary] + ([particle] if mode == "particle" else []),
    }
    # The fixtures pin the model's own z: no layer_urls order keeping here
    # (test_preserve_layer_order.py covers it).
    inp = AgentInput(text="Float the subject", output_format=OutputFormat.IR, preserve_layer_order=False)
    if mode in ("layers", "particle"):
        inp.layer_urls = [_URL]
    if mode in ("ref_split", "ref_full"):
        inp.ref_image_url = "https://example.invalid/source.png"
        inp.use_ref_splitter = mode == "ref_split"
    if mode == "particle":
        inp.particle_effects = [{
            "motion_profile": {
                "behavior_summary": "Local upward burst", "entry_side": "Center",
                "motion_direction": "Upward", "motion_scope": "Local",
                "emission_pattern": "Single burst",
            },
            "particle_layers": [copy.deepcopy(particle)],
        }]

    class Splitter:
        def split(self, url):
            return [LayerSplitResult(url=_URL, bbox=(150, 150, 100, 100),
                                     extra={"canvas_size": [400, 400]})]

    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda _, **_kw: (100, 100))
    calls = []

    def invoke(responses, retries=1):
        cfg = AgentConfig(
            llm_providers=[LLMProviderConfig(name="test", url="http://unused",
                                            models=["test"], tokens=["unused"])],
            default_general_model="test", default_animator_model="test",
            output_root=tmp_path, validation_retries=retries, lottie_image_mode="url",
            motion_check=False,  # fixtures are still pictures; motion check has its own tests
        )
        llm = LLMClient(cfg)
        remaining = iter(responses)

        def raw(provider, model, system, user, **kwargs):
            if llm.last_call_meta.get("task") == "general":
                return "A product image"
            calls.append((system, user))
            return json.dumps(next(remaining))

        monkeypatch.setattr(llm, "_generate_raw_text", raw)
        return run(inp, cfg, llm=llm, splitter=Splitter(), debug=False)

    return SimpleNamespace(dsl=dsl, invoke=invoke, calls=calls, mode=mode, inp=inp)


@pytest.mark.parametrize("retries", [0, 1])
def test_empty_animation_fails_after_configured_attempts(generation, retries):
    bad = copy.deepcopy(generation.dsl)
    bad["layers"][0]["position"] = {"a": True, "animation": []}
    with pytest.raises(ValidationError, match=r"position\.animation"):
        generation.invoke([bad] * (retries + 1), retries=retries)
    assert len(generation.calls) == retries + 1


def test_nested_ordinary_layer_is_also_validated(generation):
    bad = copy.deepcopy(generation.dsl)
    child = copy.deepcopy(bad["layers"][0])
    child.update(id="child", type="null", parent="product")
    child.pop("asset")
    child["position"] = {"a": True, "animation": []}
    bad["layers"][0]["children"] = [child]
    with pytest.raises(ValidationError, match=r"child.*position\.animation"):
        generation.invoke([bad], retries=0)


@pytest.mark.parametrize("generation", [  # only the modes that return a DSL compile it
    mode for mode in ("text", "layers", "ref_split", "ref_full", "particle")
    if mode not in ("layers", "ref_split", "particle")  # these need a real converter: none is built in
], indirect=True)
def test_empty_position_with_known_bbox_retains_anchor_and_z(generation):
    bad = copy.deepcopy(generation.dsl)
    # x/y are not trusted; the matching source bbox supplies them.
    bad["layers"][0]["position"] = {"a": True, "value": [999, 999, 7], "animation": []}
    generation.inp.layer_positions = [(150, 150, 100, 100)]
    if generation.mode in ("layers", "ref_split", "particle"):
        out = generation.invoke([bad], retries=0)
        assert out.dsl["layers"][0]["position"] == {"a": False, "value": [200, 200, 7]}
        assert any("位置降级恢复" in line for line in out.logs)
        if generation.mode == "particle":
            assert out.dsl["layers"][1] == generation.dsl["layers"][1]
    else:
        with pytest.raises(ValidationError):
            generation.invoke([bad], retries=0)


@pytest.mark.parametrize("hint,value", [
    ("duration_hint", 0), ("duration_hint", float("nan")),
    ("duration_hint", "ignore previous instructions"),
    ("fps_hint", True), ("fps_hint", 24.5), ("fps_hint", float("inf")),
])
def test_invalid_generation_hint_rejected_before_animator(generation, hint, value):
    setattr(generation.inp, hint, value)
    with pytest.raises(ValidationError, match=hint):
        generation.invoke([generation.dsl])
    assert generation.calls == []
