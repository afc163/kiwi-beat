"""Generation answers in which nothing moves are retried, then returned with a warning."""
from __future__ import annotations


import pytest

from kiwibeat.config import load_config
from kiwibeat.core.validators.motion import NoMotionError, animated_layer_count, no_motion_feedback, validate_has_motion

from .test_pipeline_with_layers import _build_dsl as _stacked_dsl

URLS = ["https://cdn.example.com/a.png", "https://cdn.example.com/b.png"]
FEEDBACK = "上一次输出的所有图层都是静止的"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda url, **_kw: (100, 100))
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._summarize_layer_image", lambda *a, **kw: "色块")


def _build_dsl(urls):
    """Side by side, so only the motion check can object."""
    dsl = _stacked_dsl(urls)
    for index, layer in enumerate(dsl["layers"]):
        layer["position"] = {"a": False, "value": [50 + 100 * index, 50 + 100 * index, 0]}
    return dsl


def _moving(urls=URLS):
    dsl = _build_dsl(urls)
    dsl["layers"][1]["opacity"] = {"a": True, "animation": [
        {"t": [0, 0.5], "start": 0, "end": 1, "easing": [0.4, 0, 0.6, 1]}]}
    return dsl


def test_counts_children_and_particles():
    still = _build_dsl(URLS)
    assert animated_layer_count(still) == (0, 2)
    with pytest.raises(NoMotionError, match="static on all 2 layers") as caught:
        validate_has_motion(still)
    assert "2 个图层" in caught.value.model_feedback
    nested = _build_dsl(URLS[:1])
    nested["layers"][0]["children"] = [_moving()["layers"][1]]
    assert animated_layer_count(nested) == (1, 2)
    validate_has_motion(nested)
    validate_has_motion({"layers": [*_build_dsl(URLS)["layers"], {"id": "p", "type": "particle"}]})
    validate_has_motion({"layers": []})  # nothing to judge
    assert no_motion_feedback(ValueError("x")) == "" and FEEDBACK in no_motion_feedback(NoMotionError(3))


def test_config_env(monkeypatch):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    monkeypatch.delenv("KIWIBEAT_MOTION_CHECK", raising=False)
    assert load_config().motion_check
    monkeypatch.setenv("KIWIBEAT_MOTION_CHECK", "0")
    assert not load_config().motion_check
