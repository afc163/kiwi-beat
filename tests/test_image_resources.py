import base64
import copy
import io
import json

import pytest
from PIL import Image

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import EditError, ImageResourceError, ValidationError
from kiwibeat.core.image_resources import ImageResources, decode_raster_data_uri
from kiwibeat.observability import error_category
from kiwibeat.orchestrator import normalize_for_run, run
from kiwibeat.pipelines.edit_common import prepare_edit_base
from kiwibeat.core.types import AgentInput


def _png():
    image = Image.new("RGBA", (20, 12), (210, 30, 70, 150))
    image.putpixel((0, 0), (17, 38, 51, 0))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _uri(raw=None):
    return "data:image/png;base64," + base64.b64encode(raw or _png()).decode()


def _base(url):
    layer = {
        "id": "can", "name": "可乐罐", "type": "layer", "width": 20, "height": 12,
        "description": {"self": "可乐罐", "composite": ""},
        "parent": None, "children": [], "time_range": [0, 4],
        "position": {"a": False, "value": [50, 30, 1]},
        "anchor": {"a": False, "value": [10, 6, 0]},
        "rotation": {"a": False, "value": [0, 0, 0]},
        "scale": {"a": False, "value": [1, 1, 1]},
        "opacity": {"a": False, "value": 1},
        "asset": {"source": "user", "url": url, "prompt": ""},
    }
    other = copy.deepcopy(layer)
    other.update(id="background", name="背景")
    other["position"]["value"][2] = 0
    return {
        "meta": {"name": "test", "width": 100, "height": 60, "duration": 4, "fps": 30, "loop": True},
        "layers": [layer, other],
    }


class Editor:
    def __init__(self, forge=False):
        self.calls = 0
        self.prompts = []
        self.forge = forge

    def generate_dsl(self, system, user, **kwargs):
        self.calls += 1
        self.prompts.append(user)
        dsl = json.loads(user.splitlines()[-1])
        dsl["layers"][0]["scale"]["value"] = [1.5, 1.5, 1]
        if self.forge:
            dsl["layers"][0]["asset"]["url"] = _uri(b"invented")
        return dsl


def test_url_passthrough_no_upload(uploaded_images):
    resources = ImageResources()
    url = "https://cdn.example.test/a.png?q=keep"
    base = _base(url)
    original = copy.deepcopy(base)
    resources.normalize_dsl(base)
    assert base == original
    assert resources.url(url) == url
    assert uploaded_images == []


def test_nested_dedup_and_pixel_identity(uploaded_images):
    raw = _png()
    base = _base(_uri(raw))
    base["layers"] = [{"id": "group", "type": "null", "children": base["layers"]}]
    original = copy.deepcopy(base)
    resources = ImageResources()
    resources.normalize_dsl(base)
    resources.normalize_dsl(base)
    assert len(uploaded_images) == 1
    assert uploaded_images[0][0] == raw
    for before, after in zip(original["layers"][0]["children"], base["layers"][0]["children"]):
        before["asset"]["url"] = uploaded_images[0][2]
        assert before == after
    assert resources.uploaded_count == 1


@pytest.mark.parametrize("value", [
    "data:text/plain;base64,YWJj", "data:image/png,abc", "data:image/png;base64,***",
    "data:image/png;base64,YWJj", "data:image/png;base64,",
])
def test_invalid_images_fail_without_upload(value, uploaded_images):
    with pytest.raises(ImageResourceError):
        ImageResources().url(value)
    assert uploaded_images == []


def test_mime_pixels_and_bytes_limits(monkeypatch, uploaded_images):
    with pytest.raises(ImageResourceError, match="does not match its declared type"):
        decode_raster_data_uri(_uri().replace("image/png", "image/jpeg"))
    monkeypatch.setattr("kiwibeat.core.image_resources.MAX_IMAGE_PIXELS", 10)
    with pytest.raises(ImageResourceError, match="pixel limit"):
        ImageResources().url(_uri())
    monkeypatch.setattr("kiwibeat.core.image_resources.MAX_IMAGE_BYTES", 10)
    with pytest.raises(ImageResourceError, match="16 MiB"):
        ImageResources().url(_uri())
    assert uploaded_images == []


def test_total_and_count_limits(monkeypatch, uploaded_images):
    monkeypatch.setattr("kiwibeat.core.image_resources.MAX_TOTAL_IMAGE_BYTES", 10)
    with pytest.raises(ImageResourceError, match="MiB of images"):
        ImageResources().url(_uri())
    monkeypatch.setattr("kiwibeat.core.image_resources.MAX_IMAGE_COUNT", 0)
    with pytest.raises(ImageResourceError, match="256 images"):
        ImageResources().url(_uri())
    assert uploaded_images == []


def test_regenerate_normalizes_without_mutating_request(uploaded_images):
    base = _base(_uri())
    before = copy.deepcopy(base)
    inp = AgentInput(base_dsl=base, regenerate=True, edit_instruction="重新生成")
    result = normalize_for_run(inp)
    # Share one uploaded image, but retain both independent layer instances.
    assert len(uploaded_images) == 1
    assert result.layer_urls == [uploaded_images[0][2], uploaded_images[0][2]]
    assert base == before
    assert inp.edit_instruction == "重新生成"


def test_normalization_has_no_cross_request_cache(uploaded_images):
    first, second = ImageResources(), ImageResources()
    assert first.url(_uri()) != second.url(_uri())
    assert len(uploaded_images) == 2


def test_uploader_must_return_real_http_url():
    with pytest.raises(ImageResourceError, match="uploading an image failed"):
        ImageResources(lambda *args: "data:image/png;base64,xxx").url(_uri())


def test_streaming_base_limit_and_cleanup(monkeypatch):
    from types import SimpleNamespace
    from kiwibeat.pipelines.edit_common import fetch_dsl_from_url
    closed = []
    response = SimpleNamespace(
        status_code=200, headers={"content-type": "application/json"},
        raise_for_status=lambda: None, close=lambda: closed.append(True),
        iter_content=lambda **kw: iter([b"x" * 30, b"y" * 30]),
    )
    monkeypatch.setattr("kiwibeat.pipelines.edit_common.requests.get", lambda *args, **kw: response)
    monkeypatch.setattr("kiwibeat.pipelines.edit_common.MAX_BASE_INPUT_BYTES", 40)
    with pytest.raises(EditError, match="exceeds the 96 MiB limit"):
        fetch_dsl_from_url("https://cdn.example.test/base.json")
    assert closed == [True]


@pytest.mark.parametrize("payload", [b"[]", b"{}", b'{"meta":{}}', b"not-json"])
def test_streaming_invalid_base_never_rereads_body(monkeypatch, payload):
    from types import SimpleNamespace
    from kiwibeat.pipelines.edit_common import fetch_dsl_from_url
    response = SimpleNamespace(
        status_code=200, headers={}, raise_for_status=lambda: None, close=lambda: None,
        iter_content=lambda **kw: iter([payload]),
    )
    monkeypatch.setattr("kiwibeat.pipelines.edit_common.requests.get", lambda *args, **kw: response)
    with pytest.raises(EditError):
        fetch_dsl_from_url("https://cdn.example.test/base.json")


def test_upload_failure_does_not_call_llm(tmp_path):
    def fail(*args):
        raise RuntimeError("upstream timeout")
    editor = Editor()
    with pytest.raises(ImageResourceError) as error:
        run(AgentInput(base_dsl=_base(_uri()), target_layers=["can"], edit_instruction="放大"),
            AgentConfig(output_root=tmp_path, validation_retries=3), llm=editor,
            image_resources=ImageResources(fail))
    assert editor.calls == 0
    assert error_category(error.value) == "IMAGE_RESOURCE"
    assert error.value.stage == "image_resources"
    assert list(tmp_path.iterdir()) == []


def test_model_cannot_publish_fabricated_image(tmp_path, uploaded_images):
    with pytest.raises(ValidationError):
        run(AgentInput(base_dsl=_base(_uri()), target_layers=["can"], edit_instruction="放大"),
            AgentConfig(output_root=tmp_path, validation_retries=0), llm=Editor(forge=True))
    assert len(uploaded_images) == 1  # original image only


def test_size_guard_still_rejects_large_animation_description(uploaded_images):
    base = _base(_uri())
    base["layers"][0]["description"]["self"] = "x" * 5000
    with pytest.raises(EditError, match="base DSL too large"):
        prepare_edit_base(base, ImageResources(), 2500)


