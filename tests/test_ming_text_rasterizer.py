from __future__ import annotations


from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.core.types import LayerSplitResult


def test_prompt_explains_linked_text_rasters_and_residual_layers():
    metas = [
        LayerSplitResult(
            url="https://cdn/text-a.png",
            role_hint="独立文字：示例价格",
            bbox=(10, 10, 20, 8),
            extra={
                "summary": "文字素材“示例价格”",
                "text_candidate_id": "text_price",
            },
        ),
        LayerSplitResult(
            url="https://cdn/residual.png",
            bbox=(0, 0, 40, 30),
            extra={"text_residual_of": "text_pixels"},
        ),
    ]

    prompt = PromptRegistry._build_user_with_layers(
        "让价格轻微跳动",
        [meta.url for meta in metas],
        metas,
        False,
        (40, 30),
    )

    assert "text_group='text_price'" in prompt
    assert "text_residual_of='text_pixels'" in prompt
    assert "具有相同 text_group" in prompt
    assert "页脚声明、版权信息和极小辅助文字默认保持静止" in prompt
    assert "必须保持原始位置和静态状态" in prompt
