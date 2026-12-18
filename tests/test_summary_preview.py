"""Vision-summary previews: transparent layers are shown on a contrasting background."""

from __future__ import annotations

import base64
import logging
import os
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

import kiwibeat.pipelines.with_layer_urls as wlu
from kiwibeat.config import AgentConfig, LLMProviderConfig
from kiwibeat.llm.client import LLMClient
from kiwibeat.pipelines import summary_preview
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.summary_preview import (
    MAX_DATA_URL_CHARS, MAX_SIDE, choose_background, prepare_summary_preview, preview_from_bytes,
)
from kiwibeat.core.types import AgentInput, LayerSplitResult, PipelineName

URL = "https://x.invalid/title.png"


def _png(image: Image.Image) -> bytes:
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _text_like(fill, size=(300, 120)) -> Image.Image:
    """Transparent canvas with a solid block in ``fill`` (stands in for title text)."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([60, 40, 240, 80], fill=fill)
    return image


def _decode(data_url: str) -> Image.Image:
    header, payload = data_url.split(",", 1)
    assert header.startswith("data:image/") and header.endswith(";base64")
    return Image.open(BytesIO(base64.b64decode(payload))).convert("RGB")


# --- background choice ----------------------------------------------------------

def test_white_text_gets_dark_background_and_is_cropped():
    preview = prepare_summary_preview(_text_like((255, 255, 255, 255)))
    assert preview.background == "dark" and preview.background_hex == "#303030"
    image = _decode(preview.data_url)
    # Cropped to the alpha bbox (181x41) plus 8px padding on every side.
    assert preview.crop_box == [52, 32, 197, 57] and image.size == (197, 57)
    assert image.getpixel((0, 0)) == (0x30, 0x30, 0x30)
    assert image.getpixel((100, 28)) == (255, 255, 255)


def test_black_text_gets_light_background():
    preview = prepare_summary_preview(_text_like((10, 10, 10, 255)))
    assert preview.background == "light"
    assert _decode(preview.data_url).getpixel((0, 0)) == (0xE8, 0xE8, 0xE8)


def test_white_and_black_content_gets_mid_grey():
    image = _text_like((255, 255, 255, 255))
    ImageDraw.Draw(image).rectangle([60, 82, 240, 110], fill=(0, 0, 0, 255))
    assert prepare_summary_preview(image).background == "mid"


def test_faint_white_icon_still_counts_as_light():
    preview = prepare_summary_preview(_text_like((255, 255, 255, 90)))
    assert preview.background == "dark"


@pytest.mark.parametrize("light,dark,kind", [
    (0.9, 0.0, "dark"), (0.0, 0.9, "light"), (0.3, 0.3, "mid"), (0.1, 0.05, "dark"), (0.02, 0.1, "light"),
])
def test_choose_background(light, dark, kind):
    assert choose_background(light, dark) == kind


@pytest.mark.parametrize("image", [
    Image.new("RGB", (40, 40), (255, 255, 255)),
    Image.new("RGBA", (40, 40), (255, 255, 255, 255)),
    Image.new("RGBA", (40, 40), (255, 255, 255, 0)),       # fully transparent: nothing to show
], ids=["rgb", "opaque_rgba", "empty"])
def test_opaque_or_empty_images_get_no_preview(image):
    assert prepare_summary_preview(image) is None


def test_preview_size_is_bounded(monkeypatch):
    image = Image.new("RGBA", (3000, 2000), (0, 0, 0, 0))
    noise = Image.frombytes("RGBA", (1300, 900), os.urandom(1300 * 900 * 4)).resize((2600, 1800))
    image.paste(noise, (200, 100))
    noisy = preview_from_bytes(_png(image))
    assert max(noisy.size) == MAX_SIDE == noisy.size[0]
    assert noisy.image_format == "jpeg"        # noisy 1024px PNG exceeds the PNG budget
    assert len(noisy.data_url) <= MAX_DATA_URL_CHARS

    flat = _png(_text_like((255, 255, 255, 255), size=(3000, 2000)))
    assert preview_from_bytes(flat).image_format == "png"
    monkeypatch.setattr(summary_preview, "MAX_PNG_BYTES", 100)
    assert preview_from_bytes(flat).data_url.startswith("data:image/jpeg;base64,")


# --- pipeline wiring -----------------------------------------------------------------

class _LLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.last_call_meta = {}

    def generate_text(self, system_prompt, user_message, **kwargs):
        self.calls.append({"user": user_message, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        self.last_call_meta = {"finish_reason": "stop"}
        return reply


def _serve(monkeypatch, content: bytes):
    class _Resp:
        def __init__(self):
            self.content = content

        def raise_for_status(self):
            pass

    import requests
    calls = []
    monkeypatch.setattr(requests, "get", lambda url, timeout: calls.append(url) or _Resp())
    return calls


def _deps(llm):
    return PipelineDeps(llm=llm, prompts=None, config=None, run_id="trace-1")


def test_transparent_layer_summary_uses_composited_data_url(monkeypatch, caplog):
    downloads = _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    llm = _LLM(["白色标题文字；含文字：「示例标题」"])
    with caplog.at_level(logging.INFO, logger="kiwibeat.pipelines.with_layer_urls"):
        metas = wlu.WithLayerUrlsPipeline()._enrich_layer_metas(
            AgentInput(text="x", layer_urls=[URL]), _deps(llm), [])
    assert downloads == [URL]                      # one download feeds size, alpha bbox and preview
    sent = llm.calls[0]["image_url"]
    assert sent.startswith("data:image/png;base64,")
    assert _decode(sent).getpixel((0, 0)) == (0x30, 0x30, 0x30)
    assert "深灰背景" in llm.calls[0]["user"] and "不是素材的一部分" in llm.calls[0]["user"]
    assert metas[0].extra["summary"] == "白色标题文字；含文字：「示例标题」"
    assert "summary_bg" not in metas[0].extra and "content" not in metas[0].extra
    done = next(r.getMessage() for r in caplog.records if "layer_enrichment_completed" in r.getMessage())
    assert '"summary_bg":"#303030"' in done and '"summary_image_fallback":false' in done


def test_opaque_layer_summary_keeps_original_url(monkeypatch):
    _serve(monkeypatch, _png(Image.new("RGB", (40, 30), (200, 10, 10))))
    llm = _LLM(["红色方块；无文字"])
    result = wlu._enrich_one_layer(_deps(llm), 0, LayerSplitResult(url=URL), detailed=True)
    assert llm.calls[0]["image_url"] == URL
    assert "背景" not in llm.calls[0]["user"]
    assert result.extra["summary"] == "红色方块；无文字"
    assert result.summary_status.get("summary_bg") is None


def test_data_url_rejection_falls_back_to_original_url(monkeypatch, caplog):
    _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    llm = _LLM([RuntimeError("data url rejected"), "白色文字；含文字：「刮刮乐」"])
    with caplog.at_level(logging.WARNING, logger="kiwibeat.pipelines.with_layer_urls"):
        result = wlu._enrich_one_layer(_deps(llm), 2, LayerSplitResult(url=URL), detailed=True)
    assert llm.calls[0]["image_url"].startswith("data:image/png")
    assert llm.calls[1]["image_url"] == URL and "背景" not in llm.calls[1]["user"]
    assert result.extra["summary"] == "白色文字；含文字：「刮刮乐」"
    assert result.summary_status["image_fallback"] is True and result.summary_status["summary_bg"] is None
    record = next(r for r in caplog.records if "layer_summary_image_fallback" in r.getMessage())
    assert '"layer_index":2' in record.getMessage() and '"summary_bg":"#303030"' in record.getMessage()


def test_fallback_failure_is_reported_not_raised(monkeypatch):
    _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    llm = _LLM([RuntimeError("data url rejected"), RuntimeError("down")])
    result = wlu._enrich_one_layer(_deps(llm), 0, LayerSplitResult(url=URL), detailed=True)
    assert len(llm.calls) == 2 and "summary" not in result.extra
    assert any("summary failed" in line for line in result.logs)


def test_ref_image_metas_use_preview_too(monkeypatch):
    _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    llm = _LLM(["白色块"])
    result = wlu._enrich_one_layer(_deps(llm), 0, LayerSplitResult(url=URL), detailed=False)
    assert llm.calls[0]["image_url"].startswith("data:image/png")
    assert result.extra["summary"] == "白色块"


def test_locked_summary_skips_preview(monkeypatch):
    _serve(monkeypatch, _png(_text_like((255, 255, 255, 255))))
    monkeypatch.setattr(wlu, "preview_from_bytes", lambda content: pytest.fail("preview built"))
    llm = _LLM([])
    meta = LayerSplitResult(url=URL, extra={"summary_locked": True})
    wlu._enrich_one_layer(_deps(llm), 0, meta, detailed=False)
    assert llm.calls == []


# --- provider payloads ------------------------------------------------------------

DATA_URL = "data:image/png;base64," + base64.b64encode(_png(_text_like((255, 255, 255, 255)))).decode()

@pytest.mark.parametrize("stream, content_blocks, image_mode", [
    (False, False, "inline"), (True, True, "inline"), (True, False, "url"),
])
def test_data_url_reaches_the_provider_unchanged(monkeypatch, stream, content_blocks, image_mode):
    provider = LLMProviderConfig(name="test", url="https://llm.invalid/v1/chat/completions", models=["m"],
                                 tokens=["t"], stream=stream, content_blocks=content_blocks, image_mode=image_mode)
    client = LLMClient(AgentConfig(llm_providers=[provider], default_general_model="m"))
    captured = {}

    def fake_post(url, headers, payload, *, provider_name, model):
        captured["payload"] = payload
        return "OK"

    monkeypatch.setattr(client, "_post_and_extract_text", fake_post)
    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("data URL must not be downloaded"))

    assert client.generate_text("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, task="general",
                                image_url=DATA_URL) == "OK"
    user = captured["payload"]["messages"][1]["content"]
    assert user == [{"type": "text", "text": "U"}, {"type": "image_url", "image_url": {"url": DATA_URL}}]
