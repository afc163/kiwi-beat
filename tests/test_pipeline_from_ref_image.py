from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from kiwibeat.config import AgentConfig, LLMProviderConfig
from kiwibeat.core.errors import ValidationError
from kiwibeat.orchestrator import run
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.from_ref_image import FromRefImagePipeline
from kiwibeat.core.types import AgentInput, AgentOutput, LayerSplitResult, PipelineName


DEFAULT_REF_URL = "https://assets.example.com/ref.png"
_VALID_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><rect width='10' height='10'/></svg>"


def _svg_dsl() -> dict:
    return {
        "meta": {"name": "ref demo", "duration": 1.0, "fps": 30, "width": 100, "height": 100, "loop": False},
        "layers": [
            {
                "id": "L1",
                "name": "ref-layer",
                "type": "layer",
                "width": 10,
                "height": 10,
                "description": {"self": "ref", "composite": "ref"},
                "time_range": [0, 1],
                "position": {"a": False, "value": [50, 50, 0]},
                "rotation": {"a": False, "value": [0, 0, 0]},
                "scale": {"a": False, "value": [1.0, 1.0, 1.0]},
                "anchor": {"a": False, "value": [5, 5, 0]},
                "opacity": {"a": False, "value": 1.0},
                "asset": {"source": "llm_svg", "format": "svg", "svg": _VALID_SVG},
            }
        ],
    }


def _user_dsl(url: str) -> dict:
    dsl = _svg_dsl()
    dsl["layers"][0]["asset"] = {"source": "user", "url": url, "format": "", "prompt": ""}
    return dsl


def _config(tmp_path: object) -> AgentConfig:
    return AgentConfig(
        llm_providers=[
            LLMProviderConfig(
                name="test",
                url="http://stub",
                models=["general-model", "animator-model"],
                tokens=["token"],
            )
        ],
        default_general_model="general-model",
        default_animator_model="animator-model",
        output_root=tmp_path / "agent_output",
    )


class _AnimatorLLM:
    def __init__(self, dsl: dict) -> None:
        self.dsl = dsl
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, **kwargs):
        self.calls.append({"system": system_prompt, "user": user_message, **kwargs})
        return self.dsl


class _Splitter:
    def __init__(self, url: str) -> None:
        self.url = url
        self.calls = []

    def split(self, image_url: str):
        self.calls.append(image_url)
        return [LayerSplitResult(url=self.url, role_hint="主体")]


def _fake_dsl_to_lottie(dsl: dict, **kwargs):
    return object(), {"v": "5.12.2", "fr": 30, "w": 100, "h": 100, "layers": [{"ty": 4}]}


def _no_lottie_to_ge(*args, **kwargs):  # was default_converter().lottie_to_ge (no converter is shipped)
    raise AssertionError("lottie_to_ge must not be called")


def _fake_converter():
    return SimpleNamespace(dsl_to_lottie=_fake_dsl_to_lottie, lottie_to_ge=_no_lottie_to_ge)


def test_ref_image_splitter_flow_reuses_layer_url_pipeline(tmp_path, monkeypatch):
    layer_url = "https://cdn.example.com/layer.png"
    splitter = _Splitter(layer_url)
    animator_llm = _AnimatorLLM(_user_dsl(layer_url))
    monkeypatch.setattr("kiwibeat.pipelines.from_ref_image._read_image_size", lambda _: (800, 600))

    cfg = _config(tmp_path)
    out = run(
        AgentInput(text="让参考图主体弹入", ref_image_url=DEFAULT_REF_URL, use_ref_splitter=True),
        cfg,
        llm=animator_llm,
        splitter=splitter,
        debug=True,
        converter=_fake_converter(),
    )

    assert splitter.calls == [DEFAULT_REF_URL]
    assert "image_url" not in animator_llm.calls[0]
    assert animator_llm.calls[0]["mode_hint"] == PipelineName.WITH_LAYER_URLS
    assert layer_url in animator_llm.calls[0]["user"]
    assert out.pipeline == PipelineName.FROM_REF_IMAGE
    run_dir = cfg.output_root / out.run_id if out.run_id else None
    assert run_dir and run_dir.exists()
    saved_input = json.loads((run_dir / "input.json").read_text(encoding="utf-8"))
    assert saved_input["layer_urls"] == [layer_url]
    assert saved_input["use_ref_splitter"] is True


def _capture_forwarded_canvas(monkeypatch, splitter, cfg, ref_url=DEFAULT_REF_URL):
    captured = {}

    def fake_run(self, inp, deps):
        captured["canvas_size"] = inp.canvas_size
        return AgentOutput(
            lottie_json="{}",
            dsl={},
            pipeline=PipelineName.WITH_LAYER_URLS,
        )

    monkeypatch.setattr(
        "kiwibeat.pipelines.from_ref_image.WithLayerUrlsPipeline.run", fake_run
    )
    deps = PipelineDeps(
        llm=object(),
        prompts=object(),
        config=cfg,
        splitter=splitter,
        run_id="canvas-test",
    )
    FromRefImagePipeline().run(
        AgentInput(
            text="让图层动起来",
            ref_image_url=ref_url,
            use_ref_splitter=True,
        ),
        deps,
    )
    return captured["canvas_size"]


def test_ref_image_canvas_prefers_splitter_manifest(tmp_path, monkeypatch):
    class ManifestSplitter:
        def split(self, image_url):
            return [
                LayerSplitResult(
                    url="https://cdn/cropped-layer.png",
                    extra={"canvas_size": (1920, 1080)},
                )
            ]

    monkeypatch.setattr(
        "kiwibeat.pipelines.from_ref_image._read_image_size",
        lambda url: (_ for _ in ()).throw(AssertionError("must use manifest canvas")),
    )
    canvas = _capture_forwarded_canvas(
        monkeypatch, ManifestSplitter(), _config(tmp_path)
    )
    assert canvas == (1920, 1080)


@pytest.mark.parametrize("requested,explicit,accepted", [
    ((400, 400), True, False),
    ((960, 540), True, False),
    ((960, 540), False, False),
    ((1920, 1080), True, True),
    ((1920, 1080), False, True),
    ((400, 400), False, True),
])
def test_ref_image_canvas_rejects_resize(tmp_path, monkeypatch, requested, explicit, accepted):
    class ManifestSplitter:
        def split(self, image_url):
            return [
                LayerSplitResult(
                    url="https://cdn/cropped-layer.png",
                    extra={"canvas_size": (1920, 1080)},
                )
            ]

    cfg = _config(tmp_path)
    captured = {}

    def fake_run(self, inp, deps):
        captured["canvas_size"] = inp.canvas_size
        captured["canvas_size_explicit"] = inp.canvas_size_explicit
        return AgentOutput(
            lottie_json="{}",
            dsl={},
            pipeline=PipelineName.WITH_LAYER_URLS,
        )

    monkeypatch.setattr(
        "kiwibeat.pipelines.from_ref_image.WithLayerUrlsPipeline.run", fake_run
    )
    deps = PipelineDeps(
        llm=object(),
        prompts=object(),
        config=cfg,
        splitter=ManifestSplitter(),
        run_id="explicit-canvas-test",
    )
    inp = AgentInput(
        text="让图层动起来", ref_image_url=DEFAULT_REF_URL, use_ref_splitter=True,
        canvas_size=requested, canvas_size_explicit=explicit,
    )
    if not accepted:
        with pytest.raises(ValidationError, match="keeps the source canvas size 1920x1080"):
            FromRefImagePipeline().run(inp, deps)
        assert not captured  # No enrichment or LLM generation with mismatched bboxes.
    else:
        FromRefImagePipeline().run(inp, deps)
        assert captured["canvas_size"] == (1920, 1080)
    assert inp.canvas_size == requested


def test_ref_image_canvas_fallback_reads_original_image(tmp_path, monkeypatch):
    layer_url = "https://cdn/cropped-layer.png"
    seen = []

    class NoCanvasSplitter:
        def split(self, image_url):
            return [LayerSplitResult(url=layer_url)]

    def fake_read_image_size(url):
        seen.append(url)
        return 800, 600

    monkeypatch.setattr(
        "kiwibeat.pipelines.from_ref_image._read_image_size", fake_read_image_size
    )
    canvas = _capture_forwarded_canvas(
        monkeypatch, NoCanvasSplitter(), _config(tmp_path)
    )
    assert canvas == (800, 600)
    assert seen == [DEFAULT_REF_URL]


def test_ref_image_missing_canvas_fails_instead_of_using_default(tmp_path, monkeypatch):
    def failed_read(url):
        raise OSError("image unavailable")

    monkeypatch.setattr("kiwibeat.pipelines.from_ref_image._read_image_size", failed_read)
    with pytest.raises(ValidationError, match="cannot read the reference image size"):
        _capture_forwarded_canvas(monkeypatch, _Splitter("https://cdn/crop.png"), _config(tmp_path))


@pytest.mark.parametrize("canvases", [
    [(800, 600), (400, 300)], [(0, 600)], [(800.5, 600)],
    [(True, 600)], [(float("nan"), 600)], ["800x600"],
])
def test_ref_image_invalid_or_inconsistent_manifest_canvas_fails(tmp_path, monkeypatch, canvases):
    class Splitter:
        def split(self, url):
            return [LayerSplitResult(url="https://cdn/crop.png", extra={"canvas_size": c}) for c in canvases]

    with pytest.raises(ValidationError, match="source canvas size"):
        _capture_forwarded_canvas(monkeypatch, Splitter(), _config(tmp_path))


def test_full_reference_mode_still_allows_requested_canvas(tmp_path, monkeypatch):
    llm = _AnimatorLLM(_svg_dsl())
    out = run(
        AgentInput(text="Redraw", ref_image_url=DEFAULT_REF_URL, use_ref_splitter=False,
                   canvas_size=(300, 200), canvas_size_explicit=True),
        _config(tmp_path), llm=llm, debug=False, converter=_fake_converter(),
    )
    assert (out.dsl["meta"]["width"], out.dsl["meta"]["height"]) == (300, 200)
