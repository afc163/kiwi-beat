"""Coordinate guidance must not silently enable layout preservation."""

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.core.types import LayerSplitResult, PipelineName


def _meta(bbox=(100, 50, 200, 80)):
    return LayerSplitResult(url="https://example.invalid/title.png", bbox=bbox)


@pytest.mark.parametrize("preserve", [False, True])
def test_bbox_guidance_handles_entry_and_parent_coordinates(preserve):
    prompt = PromptRegistry._build_user_with_layers(
        "从小变大入场后保持原位", [_meta().url], [_meta()], False, (800, 600),
        preserve_source_order=preserve,
    )
    for phrase in ("不等于入场动画第一帧", "scale=0 或 0.2", "rotation 非零",
                   "opacity=0", "不能混用左上角坐标与锚点坐标", "组和子层的 anchor 必须分别配对",
                   "嵌套组逐级换算", "不要求离场末帧回原位", "用户要求重新排版时另定布局基准"):
        assert phrase in prompt
    assert ("source_z=0 (只读)" in prompt) is preserve
    assert ("保留源层序" in prompt) is preserve
    assert prompt.count("例：bbox=[100,50,200,80]") == 1


@pytest.mark.parametrize("metas", [None, [], [_meta(None)]])
def test_without_bbox_does_not_gain_anchor_policy(metas):
    prompt = PromptRegistry._build_user_with_layers("自由排版", [_meta().url], metas, False, (800, 600))
    assert "以下坐标配对" not in prompt
    assert "先确定未旋转" not in prompt


def test_mixed_inputs_scope_guidance_to_source_images():
    prompt = PromptRegistry._build_user_with_layers(
        "添加粒子和装饰", [_meta().url], [_meta()], False, (800, 600),
    )
    assert "仅针对有 start_bbox 的用户图片层及其 null 编组" in prompt
    assert "不是粒子范围规则" in prompt
    assert "不强制新增装饰套用源 bbox" in prompt
    assert "Z 层级按视觉角色决定" in prompt


@pytest.mark.parametrize("mode", [PipelineName.TEXT_ONLY, PipelineName.EDIT_DSL, PipelineName.EDIT_LAYERS])
def test_other_prompt_builders_unchanged(mode, monkeypatch):
    # The loaded template verbatim: the KIWIBEAT_ALLOW_LLM_SVG=1 mode (the
    # SVG-free edits need the real prompt files).
    registry = PromptRegistry(AgentConfig(allow_llm_svg=True))
    monkeypatch.setattr(registry, "_load", lambda path: "existing system prompt")
    system, user = registry.build(mode, text="保持原位", layer_metas=[_meta()], base_dsl={}, target_ids=[])
    assert system == "existing system prompt"
    assert "以下坐标配对" not in user


def test_system_template_not_modified_by_bbox_guidance(monkeypatch):
    registry = PromptRegistry(AgentConfig(allow_llm_svg=True))  # template verbatim, as above
    monkeypatch.setattr(registry, "_load", lambda path: "existing image system prompt")
    system, user = registry.build(PipelineName.WITH_LAYER_URLS, text="原位缩放",
                                  layer_urls=[_meta().url], layer_metas=[_meta()])
    assert system == "existing image system prompt"
    assert "以下坐标配对" in user
