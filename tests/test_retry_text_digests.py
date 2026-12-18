"""What the model receives from the pipelines' own text, pinned by sha256.

The retry text of the with-layers and particle loops, the regenerate text
(``normalize_for_run``) and the layer-summary prompts were built from string
literals inside the pipeline modules; they now live in ``kiwibeat/prompts/``.
The digests were recorded with the code before the move: every message below
must reach the model byte for byte as it did then.
"""
from __future__ import annotations

import hashlib

import pytest

from kiwibeat.core.errors import LLMSchemaError, UserAssetError, ValidationError
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.motion import NoMotionError
from kiwibeat.core.validators.user_assets import validate_user_assets
from kiwibeat.orchestrator import normalize_for_run
from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.summary_preview import SummaryPreview, prompt_note
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.pipelines.with_particle_effects import (
    WithParticleEffectsPipeline, _correction_feedback, _correction_message,
)
from kiwibeat.prompts.registry import PromptRegistry

from .conftest import stub_config
from .test_dropped_layer_retry_feedback import _StubLLM, _deps, _no_enrich
from .test_particle_generation import _model_dsl, _particle_effects
from .test_pipeline_with_layers import _build_dsl

FEEDBACK = "FB_marker diagnostic for the model"
PRODUCT = "https://example.com/product.png"
URLS = [f"http://x/{i}.png" for i in range(3)]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _raise_feedback(*args, **kwargs):
    raise ValidationError("message for logs", model_feedback=FEEDBACK)


def _second_message(llm) -> str:
    assert len(llm.calls) >= 2
    first, second = llm.calls[0]["user"], llm.calls[1]["user"]
    assert second.startswith(first)
    return second


# --- the with-layers loop ------------------------------------------------------

def _run_layers(tmp_path, monkeypatch, responses, *, pipeline=None, allow_llm_svg=False, motion_check=False):
    llm = _StubLLM(responses)
    cfg = stub_config(output_root=tmp_path / "out", validation_retries=1, allow_llm_svg=allow_llm_svg,
                      motion_check=motion_check)
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=False)
    try:
        (pipeline or WithLayerUrlsPipeline()).run(AgentInput(text="t", layer_urls=URLS), deps)
    except Exception:
        pass
    return _second_message(llm)


def _layer_messages(tmp_path, monkeypatch):
    messages = {}
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    # A dropped input layer (the plain retry header, the [idx] list, the closing line).
    messages["layers_dropped"] = _run_layers(tmp_path, monkeypatch, [_build_dsl(URLS[:1]), UserAssetError("stop")])
    # Unparsable JSON (validation_error_feedback, JSON branch).
    messages["layers_invalid_json"] = _run_layers(
        tmp_path, monkeypatch, [LLMSchemaError("Expecting ',' delimiter: line 1 column 9"), UserAssetError("stop")])
    # Images piled up without start_bbox (layout_overlap_feedback inside the plain retry header).
    messages["layers_overlap"] = _run_layers(tmp_path, monkeypatch, [_build_dsl(URLS), _build_dsl(URLS)])
    # A still answer (no_motion_feedback inside the plain retry header).
    with monkeypatch.context() as patch:
        def still(dsl):
            raise NoMotionError(3)
        patch.setattr(wlu, "needs_check", lambda *args, **kwargs: False)
        patch.setattr(wlu, "validate_has_motion", still)
        messages["layers_no_motion"] = _run_layers(
            tmp_path, patch, [_build_dsl(URLS), _build_dsl(URLS)], motion_check=True)
    # Any other validation error (validation_error_feedback, validation branch).
    with monkeypatch.context() as patch:
        patch.setattr(wlu, "validate_text_layers", _raise_feedback)
        messages["layers_validation"] = _run_layers(tmp_path, patch, [_build_dsl(URLS), _build_dsl(URLS)])
    # The source-layout (splitter order) wording, with and without llm_svg.
    metas = [LayerSplitResult(url=u) for u in URLS]
    with monkeypatch.context() as patch:
        patch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas", lambda self, inp, deps, logs: metas)
        patch.setattr(wlu, "validate_text_layers", _raise_feedback)
        for svg in (False, True):
            messages[f"layers_source_layout_svg_{svg}"] = _run_layers(
                tmp_path, patch, [_build_dsl(URLS), _build_dsl(URLS)], allow_llm_svg=svg,
                pipeline=WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True))
    with monkeypatch.context() as patch:
        patch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas", lambda self, inp, deps, logs: metas)
        messages["layers_source_layout_dropped"] = _run_layers(
            tmp_path, patch, [_build_dsl(URLS[:1]), UserAssetError("stop")],
            pipeline=WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True))
    return messages


LAYER_DIGESTS = {
    "layers_dropped": "06bc78d15195f52959ac53329cbaa5a614ee51f3555aca56732ba56515050554",
    "layers_invalid_json": "29785862a562bc663f100bdc95c6fa9a2bb53f8489f127de887eb934f67280d7",
    "layers_overlap": "9e10bf3d2a530688b586dc3abec25b3d1b062dc50c2fd0099d26c646fe95cda6",
    "layers_no_motion": "6e767110db98bcb63ba63e41abc890a11f0cacd409341d043189e94a1d054afb",
    "layers_validation": "36497483534a298fd27980a76c1d6bb685a902eb8bf2693f67e10e242449d39b",
    "layers_source_layout_svg_False": "5ec5514db0fdd2786b81be84fa47f12f2384e0ed3459a0ab1597a9210be4d8f8",
    "layers_source_layout_svg_True": "ecadb11e4ccc4fe6325bceb0041c155ad49768f1afda3f23e48175de7fc87e52",
    "layers_source_layout_dropped": "049dbd474df00e69b62da6b436244946d081af3ae3528c1e6769424ef492f39c",
}


def test_with_layers_retry_messages_are_unchanged(tmp_path, monkeypatch):
    messages = _layer_messages(tmp_path, monkeypatch)
    assert {name: _sha(text) for name, text in messages.items()} == LAYER_DIGESTS


# --- the particle loop ---------------------------------------------------------

def _particle_messages(tmp_path, monkeypatch):
    messages = {}
    _no_enrich(WithParticleEffectsPipeline, monkeypatch)
    inp = AgentInput(text="加金币爆发", layer_urls=[PRODUCT], canvas_size=(400, 400),
                     output_format=OutputFormat.IR, particle_effects=_particle_effects())
    with monkeypatch.context() as patch:
        patch.setattr("kiwibeat.pipelines.with_particle_effects.validate_text_layers", _raise_feedback)
        llm = _StubLLM([_model_dsl(PRODUCT), _model_dsl(PRODUCT)])
        with pytest.raises(ValidationError):
            WithParticleEffectsPipeline().run(inp, _deps(tmp_path, llm))
        messages["particle_validation"] = _second_message(llm)
    llm = _StubLLM([LLMSchemaError("Expecting value: line 1 column 1"), UserAssetError("stop")])
    with pytest.raises(UserAssetError):
        WithParticleEffectsPipeline().run(inp, _deps(tmp_path, llm))
    messages["particle_invalid_json"] = _second_message(llm)
    # Dropped images and caller texts (the prose after the JSON diagnostic).
    with pytest.raises(UserAssetError) as caught:
        validate_user_assets(_build_dsl(URLS[:1]), expected_urls=URLS)
    dropped = caught.value
    dropped.missing_text_ids = ["txt_1"]
    dropped.text_layer_count = 2
    messages["particle_dropped"] = _correction_message("USER", _correction_feedback(dropped))
    return messages


PARTICLE_DIGESTS = {
    "particle_validation": "56f85ecc9b35fd6429ad840fc5d1de633dedf3ae023049e762260e697b76a6f6",
    "particle_invalid_json": "a2ea37ede21064400466713662deb24d24f70f7e4d35c22ab7e11dd75aa010c3",
    "particle_dropped": "34fd31b47b19add31ab637d27f883515ebc6198abf6b443a57511c9539ecdb0b",
}


def test_particle_retry_messages_are_unchanged(tmp_path, monkeypatch):
    messages = _particle_messages(tmp_path, monkeypatch)
    assert {name: _sha(text) for name, text in messages.items()} == PARTICLE_DIGESTS


# --- regenerate ----------------------------------------------------------------

REGENERATE_DIGEST = "73f6b80a30906da0c2bf7085f136af09c75d1d93aa2677f14e6f974f1457792d"


def test_regenerate_text_is_unchanged():
    out = normalize_for_run(AgentInput(text="一只猫在跳", edit_instruction="改成红色", regenerate=True))
    assert _sha(out.text) == REGENERATE_DIGEST
    # Without request text the instruction alone becomes the text.
    alone = normalize_for_run(AgentInput(text="", edit_instruction=" 改成红色 ", regenerate=True))
    assert alone.text == "改成红色"


# --- layer summaries -----------------------------------------------------------

class _VisionLLM:
    last_call_meta: dict = {}

    def __init__(self):
        self.calls = []

    def generate_text(self, system_prompt, user_prompt, **kwargs):
        self.calls.append((system_prompt, user_prompt))
        return "一只红色的猫；无文字"


def _summary_prompts():
    prompts = {}
    for detailed in (True, False):
        llm = _VisionLLM()
        deps = _deps_for(llm)
        wlu._summarize_layer_image(deps, PRODUCT, detailed=detailed)
        prompts[f"summary_detailed_{detailed}"] = "\n=====\n".join(llm.calls[0])
    for kind in ("dark", "light", "mid"):
        preview = SummaryPreview(data_url="data:image/png;base64,AA==", background=kind, background_hex="#000000",
                                 crop_box=[0, 0, 1, 1], size=[1, 1], image_format="png",
                                 light_share=0.0, dark_share=0.0)
        prompts[f"summary_note_{kind}"] = prompt_note(preview)
        llm = _VisionLLM()
        wlu._summarize_layer_image(_deps_for(llm), PRODUCT, detailed=True, preview=preview)
        prompts[f"summary_with_note_{kind}"] = "\n=====\n".join(llm.calls[0])
    return prompts


def _deps_for(llm):
    cfg = stub_config()
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=False)


SUMMARY_DIGESTS = {
    "summary_detailed_True": "f1464db48f22bee0b23355a62daa585a7fd0277308b51937855a1072478547bd",
    "summary_detailed_False": "4957abe5d16a0c6d6084067f8a1d48eed1bdfd6598c20537e150299726624102",
    "summary_note_dark": "7cdac629c4362d1acdd790d52f8ebab9f6a7f4300a9aac3d868b52e363f23710",
    "summary_with_note_dark": "f01dc6b8ca0fa18f315238c45497b31d008404952587d026a98804293386a387",
    "summary_note_light": "8821e456cc607fe9a7dc4055d450812153ef1a79ab162a462d61593207a484bf",
    "summary_with_note_light": "1cf4face8605026e20c9d26f96aff33c6e4ea70aaf7dbdf224373e1ea04e6260",
    "summary_note_mid": "787caa1cb1816497afa4c32d735220af5f502b1c4dc0646ca1f9093d60d38a3c",
    "summary_with_note_mid": "6bc14666ceee0b269264ad7001b2b3d55ee221ccf3e544820f9c0394c6311879",
}


def test_layer_summary_prompts_are_unchanged():
    assert {name: _sha(text) for name, text in _summary_prompts().items()} == SUMMARY_DIGESTS

