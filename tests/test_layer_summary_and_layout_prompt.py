"""Layer summary robustness and no-bbox layout / duplicate-text prompt rules."""

import logging

import pytest

from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import (
    WithLayerUrlsPipeline, _single_line_summary, _summarize_layer_image,
)
from kiwibeat.core.types import AgentInput, LayerSplitResult

NO_DUP_TEXT = "不要再用新的 type=text 或 llm_svg 图层重复生成这些文字"
LAYOUT_REGIONS = "互不重叠的区域"
PRICE_BUTTON_GAP = "价格条和 CTA 按钮上下分开并留出间距"
URL = "https://example.invalid/banner.png"


class _SummaryLLM:
    """generate_text stub that records last_call_meta like LLMClient."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.last_call_meta = {}

    def generate_text(self, system_prompt, user_message, **kwargs):
        self.calls.append({"system": system_prompt, "user": user_message, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        text, finish_reason = reply
        self.last_call_meta = {"finish_reason": finish_reason}
        return text


def _deps(llm):
    return PipelineDeps(llm=llm, prompts=None, config=None, run_id="trace-1")


def _build(metas, *, preserve=False):
    return PromptRegistry._build_user_with_layers(
        "按钮弹跳", [URL], metas, False, (800, 600), preserve_source_order=preserve,
    )


@pytest.mark.parametrize("metas", [None, [LayerSplitResult(url=URL)]])
def test_no_bbox_prompt_has_layout_and_no_duplicate_text_rules(metas):
    prompt = _build(metas)
    assert NO_DUP_TEXT in prompt
    assert LAYOUT_REGIONS in prompt
    assert PRICE_BUTTON_GAP in prompt
    assert "不能把两个功能元素放在同一中心点" in prompt


def test_mixed_bbox_prompt_keeps_layout_rule():
    metas = [LayerSplitResult(url=URL, bbox=(0, 0, 100, 100)), LayerSplitResult(url=URL + "?2")]
    assert LAYOUT_REGIONS in _build(metas)


@pytest.mark.parametrize("preserve", [False, True])
def test_bbox_prompt_omits_layout_rule_but_keeps_duplicate_text_rule(preserve):
    prompt = _build([LayerSplitResult(url=URL, bbox=(10, 20, 300, 100))], preserve=preserve)
    assert LAYOUT_REGIONS not in prompt
    assert PRICE_BUTTON_GAP not in prompt
    assert NO_DUP_TEXT in prompt


def test_summary_keeps_text_clause_and_large_budget():
    llm = _SummaryLLM([("蓝色渐变横幅，带圆点装饰\n；含文字：「示例标题」", "stop")])
    status = {}
    summary = _summarize_layer_image(_deps(llm), URL, status=status, layer_index=0)
    assert summary == "蓝色渐变横幅，带圆点装饰；含文字：「示例标题」"
    assert status["truncated"] is False
    assert llm.calls[0]["max_tokens"] >= 1024
    assert "含文字" in llm.calls[0]["user"]


def test_summary_retries_once_on_length_then_succeeds():
    llm = _SummaryLLM([("这是一个呈现紫色和粉色渐", "length"), ("关闭图标 ✕；无文字", "stop")])
    status = {}
    assert _summarize_layer_image(_deps(llm), URL, status=status) == "关闭图标 ✕；无文字"
    assert len(llm.calls) == 2
    assert status["truncated"] is False


def test_summary_degraded_after_two_bad_attempts_keeps_text(caplog):
    llm = _SummaryLLM([("带有彩色碎纸屑装饰的", "length"), ("", "MAX_TOKENS")])
    status = {}
    with caplog.at_level(logging.WARNING, logger="kiwibeat.pipelines.with_layer_urls"):
        summary = _summarize_layer_image(_deps(llm), URL, status=status, layer_index=3)
    assert summary == "带有彩色碎纸屑装饰的"
    assert status == {"finish_reason": "max_tokens", "truncated": True, "attempts": 2}
    record = next(r for r in caplog.records if "layer_summary_degraded" in r.getMessage())
    assert record.levelno == logging.WARNING
    assert '"layer_index":3' in record.getMessage()
    assert '"trace_id":"trace-1"' in record.getMessage()


def test_summary_retry_exception_keeps_first_text():
    llm = _SummaryLLM([("半截", "length"), RuntimeError("boom")])
    status = {}
    assert _summarize_layer_image(_deps(llm), URL, status=status) == "半截"
    assert status["truncated"] is True


def test_ref_image_summary_short_prompt_with_budget_and_retry():
    llm = _SummaryLLM([("一张带紫边和", "length"), ("一张卡片\n第二行", "stop")])
    status = {}
    assert _summarize_layer_image(_deps(llm), URL, detailed=False, status=status) == "一张卡片"
    assert len(llm.calls) == 2
    assert all(call["max_tokens"] >= 1024 for call in llm.calls)
    assert all("含文字" not in call["user"] for call in llm.calls)
    assert status["truncated"] is False


def test_ref_image_summary_single_call_when_complete():
    llm = _SummaryLLM([("一张卡片", "stop")])
    assert _summarize_layer_image(_deps(llm), URL, detailed=False) == "一张卡片"
    assert len(llm.calls) == 1


def test_single_line_summary_joins_lines():
    assert _single_line_summary("  \n主体\n含文字：「A」\n") == "主体；含文字：「A」"
    assert _single_line_summary("") == ""


@pytest.mark.parametrize("ref_metas,expect_detailed", [(None, True), ([LayerSplitResult(url=URL)], False)])
def test_enrichment_routes_detailed_flag_and_logs_truncation(monkeypatch, caplog, ref_metas, expect_detailed):
    seen = {}

    def fake_summary(deps, url, *, detailed, status, layer_index, **_):
        seen["detailed"] = detailed
        status["truncated"] = True
        return "图"

    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda url, **_kw: (10, 10))
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._summarize_layer_image", fake_summary)
    pipeline = WithLayerUrlsPipeline(layer_metas=ref_metas)
    with caplog.at_level(logging.INFO, logger="kiwibeat.pipelines.with_layer_urls"):
        metas = pipeline._enrich_layer_metas(AgentInput(text="x", layer_urls=[URL]), _deps(_SummaryLLM([])), [])
    assert seen["detailed"] is expect_detailed
    assert metas[0].extra["summary"] == "图"
    assert any('"summary_truncated":true' in r.getMessage() for r in caplog.records)
