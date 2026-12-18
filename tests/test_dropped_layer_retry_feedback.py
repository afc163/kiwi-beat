"""Retries after the model drops input layers name the omitted prompt [idx]s."""
from __future__ import annotations

import copy

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import UserAssetError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult
from kiwibeat.core.validators.user_assets import (
    dropped_layer_feedback,
    missing_layer_indices,
    validate_user_assets,
)

from .conftest import stub_config

from .test_pipeline_with_layers import _build_dsl


class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls.append({"system": system_prompt, "user": user_message})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


def _deps(tmp_path, llm, retries=1):
    cfg = stub_config(
        output_root=tmp_path / "agent_output",
        validation_retries=retries,
    )
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=False)


def _no_enrich(cls, monkeypatch):
    monkeypatch.setattr(
        cls, "_enrich_layer_metas",
        lambda self, inp, deps, logs: [LayerSplitResult(url=u) for u in inp.layer_urls],
    )


def test_missing_layer_indices_with_duplicates():
    urls = ["a", "b", "a", "c", "a", "b"]
    assert missing_layer_indices(urls, {"a": 1, "b": 2}) == [2, 3, 4]
    with pytest.raises(UserAssetError) as info:
        validate_user_assets(_build_dsl(["a", "b"]), expected_urls=urls)
    assert info.value.missing_indices == [2, 3, 4, 5]
    assert info.value.missing_count == 1  # distinct absent URLs; error_code semantics unchanged


def test_partial_duplicate_shortfall_also_carries_indices():
    urls = ["a", "a", "a", "b"]
    with pytest.raises(UserAssetError, match="too few layer instances") as info:
        validate_user_assets(_build_dsl(["a", "b"]), expected_urls=urls)
    assert "数量不足" in info.value.model_feedback
    assert info.value.missing_indices == [1, 2]
    assert not getattr(info.value, "missing_count", 0)


def test_feedback_caps_index_list():
    text = dropped_layer_feedback(list(range(75)))
    assert "输出漏掉了 75 个输入图层" in text
    assert "[59]" in text and "[60]" not in text
    assert "仅列出前 60 个" in text


def test_ming_path_adds_list_once(tmp_path, monkeypatch):
    urls = [f"http://x/{i}.png" for i in range(4)]
    metas = [LayerSplitResult(url=u) for u in urls]
    pipeline = WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True)
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: metas)
    llm = _StubLLM([_build_dsl(urls[:2]), UserAssetError("stop")])
    with pytest.raises(UserAssetError):
        pipeline.run(AgentInput(text="t", layer_urls=urls), _deps(tmp_path, llm))
    second = llm.calls[1]["user"][len(llm.calls[0]["user"]):]
    assert second.count("上一次生成未通过校验") == 1
    assert second.count("输出漏掉了 2 个输入图层：[2] [3]。") == 1
    assert "源层序" in second  # existing Ming guidance is kept


