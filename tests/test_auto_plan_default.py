"""Auto-planning on the open-source entry points.

``run()`` (so ``kiwibeat generate``), ``kiwibeat prepare`` and ``kiwibeat
enrich`` give a with_layer_urls request the auto-plan section of the user
message however short its text is. Direct callers of
``WithLayerUrlsPipeline()`` and ``PromptRegistry.build`` keep their defaults
(the digest-pinned prompts in test_no_llm_svg.py / test_preserve_layer_order.py).

All inputs are built here; the model is a stub.
"""
from __future__ import annotations

import json

import pytest

from kiwibeat import cli
from kiwibeat.commands.enrich import enrich
from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.types import PipelineName
from kiwibeat.llm.client import LLMClient
from kiwibeat.orchestrator import WITH_LAYER_URLS_AUTO_PLAN
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.prompts.registry import PromptRegistry

from .test_cmd_prepare import draw_images, generate, prepare, write_json

ONE_SENTENCE = "Make it lively."


def _auto_plan_section() -> str:
    """What ``PromptRegistry.build(auto_plan=True)`` adds to a with-layers user message."""
    registry = PromptRegistry(AgentConfig())
    common = dict(layer_urls=["https://img.example.com/a.png"], canvas_size=(300, 400))
    on = registry.build(PipelineName.WITH_LAYER_URLS, ONE_SENTENCE, auto_plan=True, **common)[1]
    off = registry.build(PipelineName.WITH_LAYER_URLS, ONE_SENTENCE, auto_plan=False, **common)[1]
    assert on.startswith(off) and len(on) > len(off)
    return on[len(off):]


SECTION = _auto_plan_section()


def test_the_section_is_the_registry_auto_plan_text():
    assert SECTION.startswith("\n\n优先遵循用户明确的动效要求")


def _one_sentence_request(tmp_path, **extra):
    draw_images(tmp_path / "art")
    data = {"text": ONE_SENTENCE, "layer_urls": ["art/bg.png", "art/title.png", "art/sun.png"],
            "canvas_size": [300, 400]}
    data.update(extra)
    return write_json(tmp_path / "one_sentence.json", data)


class _FirstCall:
    """Records the first DSL call, then stops the run; no vision summaries."""

    def __init__(self):
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, **kwargs):
        self.calls.append((system_prompt, user_message))
        raise RuntimeError("stop after the first model call")

    def generate_text(self, *args, **kwargs):
        raise RuntimeError("no vision model in this test")


def _first_generate_call(request, tmp_path):
    model = _FirstCall()
    with pytest.raises(RuntimeError, match="stop after the first model call"):
        generate(request, tmp_path, model, validation_retries=0)
    return model.calls[0]


def test_run_gives_a_one_sentence_with_layers_request_the_auto_plan_section(tmp_path):
    assert WITH_LAYER_URLS_AUTO_PLAN is True
    _, user = _first_generate_call(_one_sentence_request(tmp_path), tmp_path)
    assert user.startswith(f"用户描述:\n{ONE_SENTENCE}\n")
    assert user.count(SECTION) == 1 and user.endswith(SECTION)


def test_the_section_comes_before_the_generation_hints(tmp_path):
    _, user = _first_generate_call(_one_sentence_request(tmp_path, duration_hint=2), tmp_path)
    assert user.count(SECTION) == 1
    assert user.index(SECTION) < user.index("duration_hint=2")


def test_kiwibeat_generate_sends_the_auto_plan_section(tmp_path, capsys, monkeypatch):
    for name, value in {"KIWIBEAT_LLM_BASE_URL": "https://llm.example.com/v1", "KIWIBEAT_LLM_API_KEY": "test-key-0001",
                        "KIWIBEAT_MODEL": "model-a", "KIWIBEAT_VISION_MODEL": "model-v"}.items():
        monkeypatch.setenv(name, value)
    sent = []

    def post(self, url, headers, payload, *, provider_name, model, **kwargs):
        if payload["model"] == "model-v":
            return "A plain shape；无文字"
        sent.append(payload["messages"][1]["content"])
        raise RuntimeError("stop after the first DSL call")

    monkeypatch.setattr(LLMClient, "_post_stream_and_extract_text", post)
    request = _one_sentence_request(tmp_path)
    code = cli.main(["generate", "--request", str(request), "--out", str(tmp_path / "out")])
    capsys.readouterr()
    assert code == 1 and len(sent) >= 1
    assert sent[0].count(SECTION) == 1 and "summary='A plain shape" in sent[0]


def test_prepare_writes_the_auto_plan_section_generate_sends(tmp_path, capsys):
    request = _one_sentence_request(tmp_path)
    out = tmp_path / "ctx"
    code, result = prepare(capsys, request, out)
    assert code == 0 and result["pipeline"] == "with_layer_urls", result
    user = (out / "user_message.md").read_text(encoding="utf-8")
    assert user.count(SECTION) == 1 and user.endswith(SECTION)
    system, sent = _first_generate_call(request, tmp_path)
    assert user == sent
    assert (out / "system_prompt.md").read_text(encoding="utf-8") == system


def test_enrich_keeps_the_auto_plan_section(tmp_path, capsys):
    out = tmp_path / "ctx"
    assert prepare(capsys, _one_sentence_request(tmp_path), out)[0] == 0

    class Summaries:
        last_call_meta = {"finish_reason": "stop"}

        def generate_text(self, *args, **kwargs):
            return "A plain shape；无文字"

    assert enrich(out, llm=Summaries(), config=load_config())["summaries"] == 3
    user = (out / "user_message.md").read_text(encoding="utf-8")
    assert user.count(SECTION) == 1 and "summary='A plain shape" in user


def test_direct_callers_keep_auto_plan_off():
    # The pinned prompts are built this way; only run(), prepare and enrich turn it on.
    assert WithLayerUrlsPipeline()._auto_plan is False
    user = PromptRegistry(AgentConfig()).build(
        PipelineName.WITH_LAYER_URLS, ONE_SENTENCE, layer_urls=["https://img.example.com/a.png"],
        canvas_size=(300, 400))[1]
    assert SECTION not in user


@pytest.mark.parametrize("data", [
    {"text": ONE_SENTENCE, "canvas_size": [300, 400]},                    # text_only
    {"text": ONE_SENTENCE, "ref_image_url": "art/title.png"},             # from_ref_image without the splitter
])
def test_text_only_prompts_have_no_auto_plan_section(tmp_path, capsys, data):
    # PromptRegistry.build ignores auto_plan for text-only prompts (a reference
    # image without the splitter runs as text-only); recorded here so a change
    # to that is a deliberate one.
    draw_images(tmp_path / "art")
    request = write_json(tmp_path / "request.json", data)
    code, result = prepare(capsys, request, tmp_path / "ctx")
    assert code == 0 and result["pipeline"] in ("text_only", "from_ref_image"), result
    user = (tmp_path / "ctx" / "user_message.md").read_text(encoding="utf-8")
    assert "优先遵循用户明确的动效要求" not in user
