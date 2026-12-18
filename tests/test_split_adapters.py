"""The public splitters against answers shaped like the providers' public
documentation (built here by hand with tiny Pillow images; no network):

- Gemini API Interactions endpoint, model ``gemini-nano-banana-3``:
  ``steps[] -> model_output -> content[] -> {"type": "image", "data", "mime_type"}``,
  full-canvas layers, background first;
- OpenAI image-edits protocol of the ming-image layer model (Novita, Ant
  Digital MaaS): ``data[] -> {"b64_json"}`` with Novita's
  ``data[0].revised_prompt`` = ``{"canvas", "regions": [{"category", "bbox"}]}``.

Also: settings from the environment, key redaction, retries, error codes,
``build_splitter`` and the capability flags as ``from_ref_image`` reads them.
"""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any, List, Optional

import pytest
import requests
from PIL import Image

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import AgentError, SplitterEmptyResultError, SplitterError, SplitterTimeoutError
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.splitter import transport
from kiwibeat.splitter.base import build_splitter, splitter_capability
from kiwibeat.splitter.gemini_layers import API_REVISION, GeminiLayerSplitter
from kiwibeat.splitter.ming_public import DEFAULT_PROMPT, ImageEditsLayerSplitter
from kiwibeat.splitter.mock import MockLayerSplitter
from kiwibeat.splitter.settings import SplitterSettings, load_splitter_settings
from kiwibeat.storage.local import LocalImageStore

KEY = "sk-test-0123456789abcdef"
SOURCE = (120, 80)
BG = (20, 60, 160, 255)
RED = (220, 30, 30, 255)
GOLD = (250, 200, 0, 255)


# --- images ----------------------------------------------------------------------------

def png(image) -> bytes:
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def b64(image) -> str:
    return base64.b64encode(png(image)).decode("ascii")


def opaque(size, color=BG):
    return Image.new("RGBA", size, color)


def block(size, box, color=RED):
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    image.paste(color, box)
    return image


def reference(path: Path) -> Path:
    """The flat 120x80 reference: blue background, red block, gold block."""
    image = opaque(SOURCE)
    image.paste(RED, (10, 20, 40, 50))
    image.paste(GOLD, (70, 10, 110, 50))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.convert("RGB").save(path)
    return path


# --- fake transport ----------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status: int = 200, body: Any = None, text: Optional[str] = None,
                 headers: Optional[dict] = None, content: bytes = b""):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else (json.dumps(body) if body is not None else "")
        self.headers = headers or {}
        self.content = content
        self.closed = False

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def close(self):
        self.closed = True


class FakeHTTP:
    """Stands in for ``requests.post`` / ``requests.get``: answers (or raises)
    the queued items in turn and records every call."""

    def __init__(self, *answers, downloads: Optional[dict] = None):
        self.answers = list(answers)
        self.calls: List[dict] = []
        self.downloads = downloads or {}
        self.gets: List[str] = []

    def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        item = self.answers.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def get(self, url, **kwargs):
        self.gets.append(url)
        if url not in self.downloads:
            raise requests.ConnectionError(f"unexpected download {url}")
        return FakeResponse(200, content=self.downloads[url])


@pytest.fixture
def http(monkeypatch):
    """Install a FakeHTTP; tests queue answers with ``http.answers.append``."""
    fake = FakeHTTP()
    monkeypatch.setattr(requests, "post", fake.post)
    monkeypatch.setattr(requests, "get", fake.get)
    sleeps: List[float] = []
    monkeypatch.setattr(transport, "_sleep", sleeps.append)
    fake.sleeps = sleeps
    return fake


@pytest.fixture
def split_env(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_SPLIT_API_KEY", KEY)


# --- documented answer shapes ----------------------------------------------------------------

def gemini_answer(*images, status="completed", text=None) -> dict:
    content = [{"type": "image", "mime_type": "image/png", "data": b64(image)} for image in images]
    if text:
        content.insert(0, {"type": "text", "text": text})
    return {
        "id": "interaction-1", "object": "interaction", "model": "gemini-nano-banana-3",
        "status": status, "created": "2026-12-15T00:00:00Z", "updated": "2026-12-15T00:00:01Z",
        "steps": [
            {"type": "thought", "content": [{"type": "text", "text": "planning layers"}]},
            {"type": "model_output", "content": content},
        ],
        "usage": {"total_input_tokens": 1000, "total_output_tokens": 4000, "total_tokens": 5000},
    }


def gemini_layers_2x():
    """What the guide documents, at twice the reference's resolution: the
    background, the red block, the gold block, an empty layer, a speck."""
    size = (240, 160)
    return [
        opaque(size),
        block(size, (20, 40, 80, 100), RED),
        block(size, (140, 20, 220, 100), GOLD),
        Image.new("RGBA", size, (0, 0, 0, 0)),
        block(size, (5, 5, 8, 8), GOLD),
    ]


def image_edits_answer(*images, layout: Optional[dict] = None, urls: Optional[dict] = None) -> dict:
    data = []
    for index, image in enumerate(images):
        if urls and index in urls:
            data.append({"url": urls[index]})
        else:
            data.append({"b64_json": b64(image)})
    if layout is not None:
        data[0]["revised_prompt"] = json.dumps(layout)
    return {
        "created": 1789642431, "data": data, "output_format": "png", "size": None,
        "usage": {"input_tokens": 4096, "input_tokens_details": {"image_tokens": 4096, "text_tokens": 0},
                  "output_tokens": 12288, "total_tokens": 16384},
        "model": "ming-image-0.1-design-layer", "id": "req-1",
    }


def settings(provider: str, **kwargs) -> SplitterSettings:
    return SplitterSettings(provider=provider, api_key=KEY, **kwargs)


def ref_bytes(tmp_path) -> bytes:
    return reference(tmp_path / "ref.png").read_bytes()


def boxes(result) -> list:
    return [(layer.role, layer.box) for layer in result.layers]


# --- gemini ------------------------------------------------------------------------------------

def test_gemini_request_matches_the_documented_interactions_call(tmp_path, http):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    splitter = GeminiLayerSplitter(settings("gemini"), layers_description="title, sun and background")
    splitter.decompose(ref_bytes(tmp_path))

    (call,) = http.calls
    assert call["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert call["headers"] == {"x-goog-api-key": KEY, "Content-Type": "application/json",
                               "Api-Revision": API_REVISION}
    assert call["timeout"] == (30.0, 300.0)
    body = call["json"]
    assert body["model"] == "gemini-nano-banana-3"
    image_part, text_part = body["input"]
    assert image_part["type"] == "image" and image_part["mime_type"] == "image/png"
    assert base64.b64decode(image_part["data"]) == (tmp_path / "ref.png").read_bytes()
    assert text_part["type"] == "text" and "full-canvas" in text_part["text"]
    assert text_part["text"].endswith("Layer plan: title, sun and background")
    assert body["generation_config"] == {"thinking_level": "high"}
    # No "background": the guide says to omit it for decomposition.
    assert body["response_format"] == {"type": "image", "mime_type": "image/png", "aspect_ratio": "3:2",
                                       "image_size": "1K"}
    assert call.get("data") is None and call.get("files") is None


def test_gemini_layers_are_cropped_scaled_back_and_empty_ones_dropped(tmp_path, http):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    result = GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert result.canvas_size == SOURCE and result.order_documented is True
    assert boxes(result) == [
        ("background", (0, 0, 120, 80)),
        ("foreground", (10, 20, 30, 30)),
        ("foreground", (70, 10, 40, 40)),
    ]
    assert [layer.provider_index for layer in result.layers] == [0, 1, 2]
    assert [layer.image.size for layer in result.layers] == [(120, 80), (30, 30), (40, 40)]
    assert result.layers[1].image.getpixel((15, 15)) == RED
    assert "layer 3 is empty and was dropped" in result.notes
    assert "layer 4 is empty and was dropped" in result.notes


def test_gemini_other_aspect_is_noted_and_scaled_per_axis(tmp_path, http):
    # A 4:3 answer for the 3:2 reference.
    http.answers.append(FakeResponse(200, gemini_answer(opaque((160, 120)), block((160, 120), (16, 30, 64, 90)))))
    result = GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (12, 20, 36, 40))]
    assert any("came back 160x120 for a 120x80 reference" in note for note in result.notes)


def test_gemini_base_url_model_and_timeout_come_from_settings(tmp_path, http):
    http.answers.append(FakeResponse(200, gemini_answer(opaque((240, 160)))))
    custom = settings("gemini", base_url="https://proxy.example.test/v1/interactions", model="custom-model",
                      timeout_seconds=42.0)
    GeminiLayerSplitter(custom).decompose(ref_bytes(tmp_path))
    call = http.calls[0]
    assert call["url"] == "https://proxy.example.test/v1/interactions"
    assert call["json"]["model"] == "custom-model" and call["timeout"] == (30.0, 42.0)


@pytest.mark.parametrize("answer, message", [
    (gemini_answer(status="failed") | {"errors": [{"code": "x", "message": "quota exhausted"}]},
     "status 'failed': quota exhausted"),
    (gemini_answer(status="in_progress"), "status 'in_progress'"),
    (gemini_answer(text="I can only describe this image."), "the model wrote: I can only describe this image."),
    ({"steps": "nope"}, "holds no image"),
    ([1, 2], "not a JSON object"),
])
def test_gemini_answers_without_layers_are_splitter_failures(tmp_path, http, answer, message):
    http.answers.append(FakeResponse(200, answer))
    with pytest.raises(SplitterError) as caught:
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert message in str(caught.value)
    assert type(caught.value) is SplitterError and caught.value.stage == "split_reference_image"
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_FAILED"


def test_only_empty_layers_is_the_empty_result_error(tmp_path, http):
    http.answers.append(FakeResponse(200, gemini_answer(Image.new("RGBA", (240, 160)))))
    with pytest.raises(SplitterEmptyResultError, match="no usable layer"):
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))


def test_an_undecodable_layer_is_a_splitter_failure(tmp_path, http):
    answer = gemini_answer(opaque((240, 160)))
    answer["steps"][1]["content"][0]["data"] = base64.b64encode(b"not an image").decode()
    http.answers.append(FakeResponse(200, answer))
    with pytest.raises(SplitterError, match="layer 0 is not a readable image"):
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))


# --- ming (OpenAI image-edits protocol) --------------------------------------------------------------

NOVITA_LAYOUT = {"canvas": [120, 80], "regions": [
    {"category": "Image", "bbox": [10.0, 20.0, 40.0, 50.0]},
    {"category": "BackgroundImage", "bbox": [0.0, 0.0, 120.0, 80.0]},
]}


def test_ming_request_is_the_documented_multipart_call(tmp_path, http, monkeypatch):
    http.answers.append(FakeResponse(200, image_edits_answer(opaque(SOURCE))))
    ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    (call,) = http.calls
    assert call["url"] == "https://api.novita.ai/openai/v1/images/edits"
    assert call["headers"] == {"Authorization": f"Bearer {KEY}"}
    assert call["data"] == {"model": "ming-image-0.1-design-layer", "prompt": DEFAULT_PROMPT,
                            "output_format": "png", "response_format": "b64_json"}
    ((field, (name, raw, mime)),) = call["files"]
    assert field == "image[]" and name == "reference.png" and mime == "image/png"
    assert raw == (tmp_path / "ref.png").read_bytes()
    assert call.get("json") is None


def test_ming_layer_plan_size_and_the_ant_digital_base_url(tmp_path, http):
    http.answers.append(FakeResponse(200, image_edits_answer(opaque(SOURCE))))
    custom = settings("ming", base_url="https://maas-api.antdigital.com/v1", size="1024x1024")
    ImageEditsLayerSplitter(custom, layers_description="分三层").decompose(ref_bytes(tmp_path))
    call = http.calls[0]
    assert call["url"] == "https://maas-api.antdigital.com/v1/images/edits"
    assert call["data"]["prompt"] == "分三层" and call["data"]["size"] == "1024x1024"


def test_ming_default_prompt_is_a_front_to_back_layer_specification():
    # Without a caller plan the model gets a structured plan in its own format: a front-to-back
    # list from Layer 1 (topmost) to a clean full-bleed background, 4 to 7 layers.
    text = DEFAULT_PROMPT
    assert text.startswith("Decompose this image into 4 to 7 layers with the following specifications")
    assert "front to back" in text and "Layer 1" in text
    assert text.index("Layer 1 ") < text.index("hero") < text.index("Last layer:")
    lowered = text.lower()
    for phrase in ("text glyphs", "text-free surface", "cta button", "offer badge", "ribbon",
                   "intact on its own layer", "pure transparency", "haze", "vignette bridge",
                   "shared backing tint", "full-bleed background", "no movable foreground objects"):
        assert phrase in lowered, phrase
    assert len(text.split()) < 200   # concise: a specification, not an essay


def test_ming_blank_layer_plan_falls_back_to_the_default_prompt(tmp_path, http):
    http.answers.append(FakeResponse(200, image_edits_answer(opaque(SOURCE))))
    ImageEditsLayerSplitter(settings("ming"), layers_description="  \n ").decompose(ref_bytes(tmp_path))
    assert http.calls[0]["data"]["prompt"] == DEFAULT_PROMPT


def test_ming_documented_answer_with_composite_and_regions(tmp_path, http):
    # Novita's documented shape: revised_prompt on data[0]; one image more than
    # regions: a leading composite, then front-most first, background last.
    composite = opaque(SOURCE)
    composite.paste(RED, (10, 20, 40, 50))
    http.answers.append(FakeResponse(200, image_edits_answer(
        composite, block(SOURCE, (10, 20, 40, 50)), opaque(SOURCE), layout=NOVITA_LAYOUT)))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert result.order_documented is False and result.canvas_size == SOURCE
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (10, 20, 30, 30))]
    assert [(layer.provider_index, layer.category) for layer in result.layers] == [
        (2, "BackgroundImage"), (1, "Image")]
    assert "image 0 is a composite of the whole design and was skipped" in result.notes


def test_ming_cropped_layers_are_placed_in_their_regions(tmp_path, http):
    layout = {"canvas": [240, 160], "regions": [
        {"category": "Image", "bbox": [20, 40, 80, 100]},
        {"category": "BackgroundImage", "bbox": [0, 0, 240, 160]},
    ]}
    http.answers.append(FakeResponse(200, image_edits_answer(opaque((60, 60), RED), opaque((240, 160)), layout=layout)))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (10, 20, 30, 30))]
    assert result.notes == []


def test_ming_answer_without_layout_uses_the_images_alone(tmp_path, http):
    # Ant Digital's example documents only data[0].b64_json.
    http.answers.append(FakeResponse(200, image_edits_answer(
        block(SOURCE, (70, 10, 110, 50), GOLD), block(SOURCE, (10, 20, 40, 50)), opaque(SOURCE))))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [
        ("background", (0, 0, 120, 80)), ("foreground", (10, 20, 30, 30)), ("foreground", (70, 10, 40, 40))]
    assert [layer.provider_index for layer in result.layers] == [2, 1, 0]


def test_ming_composite_with_a_few_soft_pixels_is_still_skipped(tmp_path, http):
    # One anti-aliased and one transparent corner pixel must not make the
    # composite "not opaque": the regions then pair with the layers after it.
    composite = opaque(SOURCE)
    composite.paste(RED, (10, 20, 40, 50))
    composite.putpixel((0, 0), BG[:3] + (128,))
    composite.putpixel((119, 79), BG[:3] + (0,))
    http.answers.append(FakeResponse(200, image_edits_answer(
        composite, opaque((30, 30), RED), opaque(SOURCE), layout=NOVITA_LAYOUT)))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (10, 20, 30, 30))]
    assert result.notes == ["image 0 is a composite of the whole design and was skipped"]


def test_ming_without_a_canvas_reads_the_shared_image_size_as_the_canvas(tmp_path, http):
    # No revised_prompt (Ant Digital's documented answer): every image is
    # 240x160, so that is the canvas, mapped back to the 120x80 reference.
    size = (240, 160)
    http.answers.append(FakeResponse(200, image_edits_answer(block(size, (20, 40, 80, 100)), opaque(size))))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (10, 20, 30, 30))]
    assert result.notes == []

    # A shared size of another aspect is still the canvas; the note says the boxes were scaled per axis.
    http.answers.append(FakeResponse(200, image_edits_answer(block((160, 120), (16, 30, 64, 90)), opaque((160, 120)))))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result) == [("background", (0, 0, 120, 80)), ("foreground", (12, 20, 36, 40))]
    assert result.notes == ["the answer canvas is 160x120 for a 120x80 reference: layer boxes were scaled per axis"]


@pytest.mark.parametrize("images, index", [
    # An opaque cropped element first was read as the composite and dropped.
    ((opaque((30, 30), RED), block(SOURCE, (70, 10, 110, 50), GOLD), opaque(SOURCE)), 0),
    # An opaque cropped element was read as a background stretched over the whole reference.
    ((opaque((30, 30), RED), opaque(SOURCE)), 0),
    # A cropped layer (visible in its lower-right quarter) was stretched over the whole reference.
    ((opaque(SOURCE), block((30, 30), (15, 15, 30, 30))), 1),
])
def test_ming_without_a_canvas_a_smaller_image_cannot_be_placed(tmp_path, http, images, index):
    http.answers.append(FakeResponse(200, image_edits_answer(*images)))
    with pytest.raises(SplitterError) as caught:
        ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert f"layer {index} is 30x30, the largest layer image is 120x80" in str(caught.value)
    assert "no canvas or box" in str(caught.value)
    assert type(caught.value) is SplitterError
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_FAILED"


def test_ming_composite_without_regions_is_skipped_when_a_background_follows(tmp_path, http):
    http.answers.append(FakeResponse(200, image_edits_answer(opaque(SOURCE, GOLD), block(SOURCE, (10, 20, 40, 50)),
                                                      opaque(SOURCE))))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert [layer.provider_index for layer in result.layers] == [2, 1]


def test_ming_regions_that_do_not_pair_are_not_used(tmp_path, http):
    layout = {"canvas": [120, 80], "regions": [{"category": "Image", "bbox": [0, 0, 10, 10]}]}
    http.answers.append(FakeResponse(200, image_edits_answer(
        block(SOURCE, (10, 20, 40, 50)), block(SOURCE, (70, 10, 110, 50), GOLD), opaque(SOURCE), layout=layout)))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert len(result.layers) == 3 and all(layer.category is None for layer in result.layers)
    assert any("1 regions for 3 layer images" in note for note in result.notes)


def test_ming_live_diffusion_grid_answer_tags_background_and_drops_mismatched_regions(tmp_path, http):
    # Live Ant Digital MaaS / Novita answer shape: revised_prompt.canvas is the
    # 120x80 input size with bottom-to-top planner regions (BackgroundImage
    # first), while data[] holds full-canvas PNGs on the model's 150x100
    # diffusion grid (same 3:2 aspect) ordered front-most first, opaque
    # background last.
    grid = (150, 100)
    planner_3 = {
        "canvas": [120, 80],
        "regions": [
            {"category": "BackgroundImage", "bbox": [0.0, 0.0, 120.0, 80.0]},
            {"category": "Image", "bbox": [10.0, 20.0, 40.0, 50.0]},
            {"category": "Image", "bbox": [70.0, 10.0, 110.0, 50.0]},
        ],
    }
    # 4 layer images vs 3 planner regions: opaque background at data[-1] must
    # still be tagged "background" even though 150x100 != 120x80.
    http.answers.append(FakeResponse(200, image_edits_answer(
        block(grid, (90, 60, 140, 90)),
        block(grid, (88, 12, 138, 62), GOLD),
        block(grid, (12, 25, 50, 62)),
        opaque(grid),
        layout=planner_3,
    )))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert [layer.role for layer in result.layers] == ["background", "foreground", "foreground", "foreground"]
    assert result.layers[0].box == (0, 0, 120, 80) and result.layers[0].provider_index == 3

    # Equal count (3 bottom-to-top regions vs 3 top-to-bottom full-canvas grid
    # layers): must NOT squash full-canvas layers into planner regions or tag
    # the front-most cutout as "background".
    http.answers.append(FakeResponse(200, image_edits_answer(
        block(grid, (88, 12, 138, 62), GOLD),
        block(grid, (12, 25, 50, 62)),
        opaque(grid),
        layout=planner_3,
    )))
    result_eq = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert boxes(result_eq) == [
        ("background", (0, 0, 120, 80)),
        ("foreground", (10, 20, 30, 30)),
        ("foreground", (70, 10, 40, 40)),
    ]
    assert any("regions do not match" in note for note in result_eq.notes)


def test_ming_layer_links_are_downloaded(tmp_path, http):
    link = "https://files.example.test/layer0.png?X-Signature=abcdef123456"
    http.downloads[link] = png(block(SOURCE, (10, 20, 40, 50)))
    http.answers.append(FakeResponse(200, image_edits_answer(None, opaque(SOURCE), urls={0: link})))
    result = ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert http.gets == [link] and len(result.layers) == 2


def test_ming_image_that_cannot_be_placed_fails(tmp_path, http):
    layout = {"canvas": [120, 80], "regions": []}
    http.answers.append(FakeResponse(200, image_edits_answer(opaque((50, 50)), layout=layout)))
    with pytest.raises(SplitterError, match="layer 0 is 50x50, the canvas is 120x80"):
        ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))


@pytest.mark.parametrize("body", [{"data": []}, {"data": "x"}, {"error": None}, {"data": [{"foo": 1}]}])
def test_ming_answers_without_images_fail(tmp_path, http, body):
    http.answers.append(FakeResponse(200, body))
    with pytest.raises(SplitterError) as caught:
        ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_FAILED"


# --- transport: errors, retries, redaction ---------------------------------------------------------

def test_http_error_reports_the_provider_message_with_the_key_redacted(tmp_path, http):
    http.answers.append(FakeResponse(401, {"error": {"message": f"Invalid API key {KEY}", "code": 401}}))
    with pytest.raises(SplitterError) as caught:
        ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    text = str(caught.value)
    assert KEY not in text and "[REDACTED]" in text
    assert "HTTP 401 (check KIWIBEAT_SPLIT_API_KEY): Invalid API key" in text
    assert caught.value.http_status == 401 and caught.value.__cause__ is None
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_FAILED"


def test_rate_limit_and_gateway_errors_are_retried_once(tmp_path, http):
    http.answers.extend([FakeResponse(429, {"error": {"message": "slow down"}}, headers={"Retry-After": "7"}),
                         FakeResponse(200, gemini_answer(opaque((240, 160))))])
    result = GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert len(http.calls) == 2 and http.sleeps == [7.0] and len(result.layers) == 1

    http.answers.extend([FakeResponse(503, text="unavailable"), FakeResponse(502, text="bad gateway")])
    with pytest.raises(SplitterError, match="HTTP 502: bad gateway") as caught:
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert caught.value.http_status == 502 and len(http.calls) == 4


def test_connection_errors_are_retried_once_then_fail(tmp_path, http):
    url = "https://api.novita.ai/openai/v1/images/edits"
    http.answers.extend([requests.ConnectionError(f"Max retries exceeded with url: {url}?token={KEY}"),
                         requests.ConnectionError("connection reset")])
    with pytest.raises(SplitterError) as caught:
        ImageEditsLayerSplitter(settings("ming")).decompose(ref_bytes(tmp_path))
    assert type(caught.value) is SplitterError and len(http.calls) == 2 and http.sleeps == [2.0]
    assert "network error" in str(caught.value) and KEY not in str(caught.value)
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_FAILED"


def test_read_timeout_is_not_retried_and_is_splitter_timeout(tmp_path, http):
    http.answers.append(requests.ReadTimeout("read timed out"))
    with pytest.raises(SplitterTimeoutError, match="no answer .* within 300s") as caught:
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert len(http.calls) == 1
    described = describe_failure(caught.value)
    assert (described["error_code"], described["error_stage"], described["retryable"]) == (
        "SPLITTER_TIMEOUT", "splitter", True)


def test_connect_timeout_twice_is_splitter_timeout(tmp_path, http):
    http.answers.extend([requests.ConnectTimeout("connect"), requests.ConnectTimeout("connect")])
    with pytest.raises(SplitterTimeoutError, match="could not connect"):
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))
    assert len(http.calls) == 2


def test_a_body_that_is_not_json_fails(tmp_path, http):
    http.answers.append(FakeResponse(200, None, text="<html>proxy</html>"))
    with pytest.raises(SplitterError, match="not JSON"):
        GeminiLayerSplitter(settings("gemini")).decompose(ref_bytes(tmp_path))


def test_settings_repr_and_secrets_never_show_the_key():
    value = settings("ming", base_url="https://user:pa55word-xyz@proxy.example.test/v1?api_key=qk-123456789")
    assert KEY not in repr(value)
    assert {KEY, "pa55word-xyz", "qk-123456789"} <= set(value.secrets())
    assert transport.redact(f"{KEY} and qk-123456789", value.secrets()) == "[REDACTED] and [REDACTED]"


# --- settings from the environment ---------------------------------------------------------------------

def test_settings_defaults_and_overrides(monkeypatch, split_env):
    gemini = load_splitter_settings("gemini")
    assert (gemini.base_url, gemini.model, gemini.timeout_seconds, gemini.size) == (
        "https://generativelanguage.googleapis.com/v1beta", "gemini-nano-banana-3", 300.0, None)
    monkeypatch.setenv("KIWIBEAT_SPLIT_BASE_URL", "https://maas-api.antdigital.com/v1")
    monkeypatch.setenv("KIWIBEAT_SPLIT_MODEL", "ming-image-0.1-design-layer")
    monkeypatch.setenv("KIWIBEAT_SPLIT_TIMEOUT", "600")
    monkeypatch.setenv("KIWIBEAT_SPLIT_SIZE", "1280*1280")
    ming = load_splitter_settings("ming")
    assert (ming.base_url, ming.timeout_seconds, ming.size) == (
        "https://maas-api.antdigital.com/v1", 600.0, "1280*1280")
    monkeypatch.setenv("KIWIBEAT_SPLIT_TIMEOUT", "-3")
    assert load_splitter_settings("ming").timeout_seconds == 300.0


def test_missing_key_is_splitter_not_configured(monkeypatch):
    monkeypatch.delenv("KIWIBEAT_SPLIT_API_KEY", raising=False)
    with pytest.raises(SplitterError, match="KIWIBEAT_SPLIT_API_KEY is not set") as caught:
        load_splitter_settings("gemini")
    described = describe_failure(caught.value)
    assert (described["error_code"], described["retryable"]) == ("SPLITTER_NOT_CONFIGURED", False)


@pytest.mark.parametrize("name, value", [
    ("KIWIBEAT_SPLIT_BASE_URL", "ftp://example.test/v1"),
    ("KIWIBEAT_SPLIT_BASE_URL", "not a url"),
    ("KIWIBEAT_SPLIT_SIZE", "big"),
])
def test_invalid_settings_are_config_invalid(monkeypatch, split_env, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(AgentError, match=name) as caught:
        load_splitter_settings("ming")
    assert describe_failure(caught.value)["error_code"] == "CONFIG_INVALID"
    assert value not in str(caught.value) or name == "KIWIBEAT_SPLIT_SIZE"


# --- build_splitter and the LayerSplitter protocol ----------------------------------------------------

def test_build_splitter_selection(tmp_path, monkeypatch, split_env):
    assert build_splitter(AgentConfig()) is None
    assert isinstance(build_splitter(AgentConfig(splitter_impl="mock")), MockLayerSplitter)
    gemini = build_splitter(AgentConfig(splitter_impl="gemini", asset_dir=tmp_path / "assets"))
    assert isinstance(gemini, GeminiLayerSplitter) and isinstance(gemini.store, LocalImageStore)
    assert gemini.store.root == tmp_path / "assets"
    monkeypatch.setenv("KIWIBEAT_SPLIT_BASE_URL", "https://maas-api.antdigital.com/v1")
    ming = build_splitter(AgentConfig(splitter_impl="ming", asset_dir=tmp_path / "assets"))
    assert isinstance(ming, ImageEditsLayerSplitter)
    assert ming.endpoint() == "https://maas-api.antdigital.com/v1/images/edits"


@pytest.mark.parametrize("raw", ["gemini", " Ming "])
def test_public_providers_are_accepted_by_load_config(monkeypatch, raw):
    monkeypatch.setenv("KIWIBEAT_SPLITTER", raw)
    assert load_config().splitter_impl == raw.strip().lower()


def test_build_splitter_without_a_key_or_a_place_for_the_layers(tmp_path, monkeypatch):
    with pytest.raises(SplitterError) as caught:
        build_splitter(AgentConfig(splitter_impl="gemini", asset_dir=tmp_path))
    assert describe_failure(caught.value)["error_code"] == "SPLITTER_NOT_CONFIGURED"

    monkeypatch.setenv("KIWIBEAT_SPLIT_API_KEY", KEY)
    # File URLs off: the configured uploader (the conftest's fake) takes the layers.
    cfg = AgentConfig(splitter_impl="gemini", allow_file_urls=False)
    from kiwibeat.core import image_resources
    assert build_splitter(cfg).store is image_resources.DEFAULT_UPLOADER
    monkeypatch.setattr(image_resources, "DEFAULT_UPLOADER", None)
    with pytest.raises(SplitterError, match="nowhere to save") as caught:
        build_splitter(cfg)
    assert caught.value.not_configured is True


@pytest.mark.parametrize("cls", [GeminiLayerSplitter, ImageEditsLayerSplitter])
def test_capability_flags(cls):
    splitter = cls(settings("gemini" if cls is GeminiLayerSplitter else "ming"))
    assert splitter_capability(splitter, "preserves_source_order") is False
    assert splitter_capability(splitter, "needs_text_transcription") is True


def test_split_saves_layers_through_the_store_and_returns_layer_metas(tmp_path, http):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    store = LocalImageStore(tmp_path / "assets")
    splitter = GeminiLayerSplitter(settings("gemini"), store=store)
    ref = reference(tmp_path / "ref.png")
    metas = splitter.split(path_to_file_url(ref))
    assert [meta.role_hint for meta in metas] == ["background", "foreground", "foreground"]
    assert [meta.bbox for meta in metas] == [(0, 0, 120, 80), (10, 20, 30, 30), (70, 10, 40, 40)]
    for meta in metas:
        assert meta.url.startswith("file://") and len(meta.url) < 300
        assert meta.extra["canvas_size"] == [120, 80] and meta.extra["splitter_provider"] == "gemini"
    from kiwibeat.core.local_files import file_url_to_path
    with Image.open(file_url_to_path(metas[1].url)) as image:
        assert image.size == (30, 30) and image.mode == "RGBA"


def test_split_reads_http_references_and_reports_unreadable_ones(tmp_path, http):
    ref = reference(tmp_path / "ref.png")
    link = "https://images.example.test/ref.png"
    http.downloads[link] = ref.read_bytes()
    http.answers.append(FakeResponse(200, gemini_answer(opaque((240, 160)))))
    splitter = GeminiLayerSplitter(settings("gemini"), store=LocalImageStore(tmp_path / "assets"))
    assert len(splitter.split(link)) == 1
    with pytest.raises(SplitterError, match="cannot read the reference image"):
        splitter.split("https://images.example.test/missing.png?token=" + KEY)
    with pytest.raises(SplitterError, match="unsupported URL scheme 'ftp'"):
        splitter.split("ftp://images.example.test/ref.png")
    with pytest.raises(SplitterError, match="no place to save") as caught:
        GeminiLayerSplitter(settings("gemini")).split(path_to_file_url(ref))
    assert caught.value.not_configured is True


# --- from_ref_image: the capability flags drive the pipeline -----------------------------------------

class _Recorder:
    """Stands in for WithLayerUrlsPipeline inside from_ref_image."""

    seen: dict = {}

    def __init__(self, layer_metas=None, auto_plan=False, *, preserve_source_order=False, transcribe_text=False):
        _Recorder.seen = {"metas": layer_metas, "preserve_source_order": preserve_source_order,
                          "transcribe_text": transcribe_text}

    def run(self, inp, deps):
        from kiwibeat.core.types import AgentOutput, PipelineName
        _Recorder.seen["canvas_size"] = inp.canvas_size
        _Recorder.seen["layer_urls"] = list(inp.layer_urls)
        _Recorder.seen["preserve_layer_order"] = inp.preserve_layer_order
        return AgentOutput(lottie_json="{}", dsl={}, pipeline=PipelineName.WITH_LAYER_URLS)


@pytest.mark.parametrize("provider", ["gemini", "ming"])
def test_from_ref_image_keeps_no_source_order_and_transcribes_text(tmp_path, http, monkeypatch, provider):
    from kiwibeat.core.types import AgentInput
    from kiwibeat.pipelines.base import PipelineDeps
    from kiwibeat.pipelines.from_ref_image import FromRefImagePipeline

    monkeypatch.setattr("kiwibeat.pipelines.from_ref_image.WithLayerUrlsPipeline", _Recorder)
    if provider == "gemini":
        http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
        splitter = GeminiLayerSplitter(settings("gemini"), store=LocalImageStore(tmp_path / "assets"))
    else:
        http.answers.append(FakeResponse(200, image_edits_answer(
            opaque(SOURCE), block(SOURCE, (10, 20, 40, 50)), opaque(SOURCE), layout=NOVITA_LAYOUT)))
        splitter = ImageEditsLayerSplitter(settings("ming"), store=LocalImageStore(tmp_path / "assets"))
    ref = reference(tmp_path / "ref.png")
    deps = PipelineDeps(llm=object(), prompts=object(), config=AgentConfig(output_root=tmp_path),
                        splitter=splitter, run_id="split-test")
    FromRefImagePipeline().run(AgentInput(text="animate it", ref_image_url=path_to_file_url(ref),
                                          use_ref_splitter=True), deps)
    seen = _Recorder.seen
    assert seen["preserve_source_order"] is False and seen["transcribe_text"] is True
    assert seen["canvas_size"] == SOURCE and seen["preserve_layer_order"] is False
    assert seen["layer_urls"] == [meta.url for meta in seen["metas"]]
    assert seen["metas"][0].bbox == (0, 0, 120, 80) and seen["metas"][1].bbox == (10, 20, 30, 30)


def test_generate_with_a_public_splitter_end_to_end(tmp_path, http, monkeypatch, split_env):
    """orchestrator.run with KIWIBEAT_SPLITTER=ming: the layers land in the
    asset folder and reach the model prompt with their boxes."""
    from kiwibeat import orchestrator
    from kiwibeat.core.types import AgentInput
    from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline

    from .conftest import stub_config
    from .test_pipeline_with_layers import _user_layer

    monkeypatch.setenv("KIWIBEAT_SPLITTER", "ming")
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: list(self._layer_metas))
    http.answers.append(FakeResponse(200, image_edits_answer(
        opaque(SOURCE), block(SOURCE, (10, 20, 40, 50)), opaque(SOURCE), layout=NOVITA_LAYOUT)))

    class EchoModel:
        """Writes one static layer per listed layer, at its start_bbox."""

        def __init__(self):
            self.calls = []

        def generate_dsl(self, system_prompt, user_message, **kwargs):
            self.calls.append(user_message)
            rows = re.findall(r"\[(\d+)\] url=(\S+?), .*?start_bbox=\[([^\]]+)\]", user_message)
            layers = []
            for index, url, box in rows:
                x, y, w, h = (float(v) for v in box.split(","))
                layer = _user_layer(f"L{index}", url, int(w), int(h))
                layer["position"] = {"a": False, "value": [x, y, int(index)]}
                layer["anchor"] = {"a": False, "value": [0, 0, 0]}
                layers.append(layer)
            return {"meta": {"name": "t", "duration": 1.0, "fps": 30, "width": 120, "height": 80, "loop": False},
                    "layers": layers}

    cfg = stub_config(output_root=tmp_path / "out", asset_dir=tmp_path / "assets", motion_check=False,
                      splitter_impl=load_config().splitter_impl)
    model = EchoModel()
    ref = reference(tmp_path / "ref.png")
    out = orchestrator.run(AgentInput(text="animate it", ref_image_url=path_to_file_url(ref),
                                      use_ref_splitter=True), cfg, llm=model)
    assert out.pipeline.value == "from_ref_image" and len(model.calls) == 1
    prompt = model.calls[0]
    assert "start_bbox=[0, 0, 120, 80]" in prompt and "start_bbox=[10, 20, 30, 30]" in prompt
    assert "role_hint='background'" in prompt
    urls = [layer["asset"]["url"] for layer in out.dsl["layers"]]
    assert len(urls) == 2 and all(url.startswith(path_to_file_url(tmp_path / "assets")) for url in urls)
    assert out.dsl["meta"]["width"] == 120 and out.dsl["meta"]["height"] == 80
    assert len(http.calls) == 1 and KEY not in json.dumps(out.dsl)
