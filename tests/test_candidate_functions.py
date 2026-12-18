"""Per-response steps of each pipeline without the model or the prompt registry.

``prepare_candidate`` -> ``validate_candidate`` -> ``finalize_accepted_dsl``
on a context built the way ``run()`` builds it, with ``deps.llm`` and
``deps.prompts`` failing on any attribute access, give the DSL that ``run()``
returns for the same model response.
"""
from __future__ import annotations

import inspect

import pytest
from PIL import Image

from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.core.types import LayerSplitResult
from kiwibeat.core.validators.layer_rotation import rotated_bounds

from .test_summary_preview import URL as PREVIEW_URL
from .test_summary_preview import _LLM, _png, _serve, _text_like


class _Forbidden:
    """``deps.llm`` / ``deps.prompts`` stand-in: any attribute access fails."""

    def __getattr__(self, name):
        raise AssertionError(f"model or prompt registry used: {name}")


# --- text_only ------------------------------------------------------------------


# --- with_layer_urls ------------------------------------------------------------


# --- with_particle_effects ------------------------------------------------------


# --- edit_dsl -------------------------------------------------------------------


# --- edit_layers ----------------------------------------------------------------


# --- layer enrichment split -----------------------------------------------------

def test_measure_layer_takes_no_deps_and_calls_no_model(monkeypatch):
    assert "deps" not in inspect.signature(wlu._measure_layer).parameters
    monkeypatch.setattr(wlu, "_summarize_layer_image", lambda *a, **k: pytest.fail("model call"))
    size = wlu._ImageSize((40, 20))
    size.alpha_bbox, size.content = [1, 2, 30, 10], b"bytes"
    seen = []
    monkeypatch.setattr(wlu, "_read_image_size", lambda url, **kw: seen.append(kw) or size)
    meta = LayerSplitResult(url="http://x/a.png", extra={"rotation": 30.0})
    result = wlu._LayerEnrichResult()

    assert wlu._measure_layer(0, meta, result) is size
    assert seen == [{}]  # deadline forwarded only when set
    assert result.extra == {"image_width": 40, "image_height": 20, "alpha_bbox": [1, 2, 30, 10],
                            "aspect_ratio": 2.0, "rotated_size": rotated_bounds([0, 0, 40, 20], 30.0)[2:]}
    assert result.logs == [] and result.llm_meta == {} and result.summary_status == {}

    wlu._measure_layer(0, meta, wlu._LayerEnrichResult(), deadline_monotonic=5.0)
    assert seen[-1] == {"deadline_monotonic": 5.0}


def test_measure_layer_failure_is_logged(monkeypatch):
    def fail(url, **kw):
        raise OSError("down")

    monkeypatch.setattr(wlu, "_read_image_size", fail)
    result = wlu._LayerEnrichResult()
    assert wlu._measure_layer(3, LayerSplitResult(url="http://x/a.png"), result) is None
    assert result.logs == ["  layer[3] size read failed: OSError: down"] and result.extra == {}


def test_enrich_one_layer_transparent_image_gets_the_contrast_preview(monkeypatch):
    downloads = _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    llm = _LLM(["白色标题文字；含文字：「示例标题」"])
    deps = PipelineDeps(llm=llm, prompts=_Forbidden(), config=None, run_id="trace-1")
    result = wlu._enrich_one_layer(deps, 0, LayerSplitResult(url=PREVIEW_URL), detailed=True)

    assert downloads == [PREVIEW_URL]
    (call,) = llm.calls
    assert call["image_url"].startswith("data:image/png;base64,") and "深灰背景" in call["user"]
    assert result.extra == {"image_width": 300, "image_height": 120, "alpha_bbox": [60, 40, 181, 41],
                            "aspect_ratio": 2.5, "summary": "白色标题文字；含文字：「示例标题」"}
    assert result.summary_status == {"summary_bg": "#303030", "finish_reason": "stop", "truncated": False,
                                     "attempts": 1}
    assert result.logs == [] and result.llm_meta == {"finish_reason": "stop"}


def test_enrich_one_layer_locked_summary_still_measures(monkeypatch):
    _serve(monkeypatch, _png(Image.new("RGB", (40, 30), (200, 10, 10))))
    llm = _LLM([])
    deps = PipelineDeps(llm=llm, prompts=_Forbidden(), config=None)
    meta = LayerSplitResult(url=PREVIEW_URL, extra={"summary_locked": True})
    result = wlu._enrich_one_layer(deps, 0, meta, detailed=True)
    assert llm.calls == [] and result.llm_meta == {}
    assert result.extra["image_width"] == 40 and "summary" not in result.extra
