"""End-to-end M2 test using stub LLM. Exercises real DSL → IR → Lottie path."""
from __future__ import annotations

from pathlib import Path

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import UserAssetError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput

from .conftest import stub_config


def _user_layer(layer_id: str, url: str, w: int = 100, h: int = 100):
    return {
        "id": layer_id,
        "name": layer_id,
        "type": "layer",
        "width": w,
        "height": h,
        "description": {"self": layer_id, "composite": layer_id},
        "time_range": [0, 1],
        "position": {"a": False, "value": [50, 50, 0]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1.0, 1.0, 1.0]},
        "anchor": {"a": False, "value": [w / 2, h / 2, 0]},
        "opacity": {"a": False, "value": 1.0},
        "asset": {"source": "user", "url": url, "format": "", "prompt": ""},
    }


def _build_dsl(urls):
    return {
        "meta": {"name": "demo", "duration": 1.0, "fps": 30, "width": 200, "height": 200, "loop": False},
        "layers": [_user_layer(f"L{i}", u) for i, u in enumerate(urls)],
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
        return item


def _config(tmp_path):
    return stub_config(
        output_root=tmp_path / "agent_output",
        motion_check=False,  # fixtures are still pictures; motion check has its own tests
    )


def _deps(cfg, llm, debug=True):
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=debug)


# -------- Single URL (M2) --------


# -------- Multi URL (M3) --------


def test_regenerate_retains_reused_asset_instances():
    from kiwibeat.orchestrator import normalize_for_run
    url = "https://assets.example.test/shared.png"
    base = _build_dsl([url, url])
    inp = AgentInput(edit_instruction="重新编排", regenerate=True, base_dsl=base)
    normalized = normalize_for_run(inp)
    assert normalized.layer_urls == [url, url]
    assert inp.layer_urls == []


# -------- Validation paths --------


def test_validation_fails_after_retries(tmp_path):
    cfg = _config(tmp_path)
    urls = ["http://x/a.png", "http://x/b.png"]
    bad = _build_dsl(["http://x/a.png"])  # always wrong
    llm = _StubLLM([bad, bad])
    with pytest.raises(UserAssetError):
        WithLayerUrlsPipeline().run(
            AgentInput(text="t", layer_urls=urls), _deps(cfg, llm)
        )


def test_extra_url_caught(tmp_path):
    cfg = _config(tmp_path)
    urls = ["http://x/a.png"]
    bad = _build_dsl(["http://x/a.png", "http://x/INVENTED.png"])
    llm = _StubLLM([bad, bad])
    with pytest.raises(UserAssetError, match="not among the inputs") as caught:
        WithLayerUrlsPipeline().run(
            AgentInput(text="t", layer_urls=urls), _deps(cfg, llm)
        )
    assert "未在输入集合中" in caught.value.model_feedback


def test_no_layer_urls_raises(tmp_path):
    cfg = _config(tmp_path)
    with pytest.raises(Exception):
        WithLayerUrlsPipeline().run(
            AgentInput(text="t"), _deps(cfg, _StubLLM([]))
        )


# -------- layer_rotations without layer_positions: clamp into the canvas --------

