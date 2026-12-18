"""allow_file_urls=False: base-DSL file:// references are refused, and embedded
images are never written to the local store."""
from __future__ import annotations

import base64
import io
import json

import pytest
from PIL import Image

from kiwibeat import orchestrator
from kiwibeat.core import image_resources as image_resources_module
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import EditError, ImageResourceError
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.core.request_urls import file_references_in_dsl
from kiwibeat.core.types import AgentInput, LayerSplitResult
from kiwibeat.pipelines import edit_common
from kiwibeat.pipelines.edit_common import resolve_base
from kiwibeat.request import parse_request

from .conftest import stub_config
from .test_pipeline_edit import _StubLLM, _base, _svg_layer, _user_layer
from .test_pipeline_with_layers import _StubLLM as _LayersLLM, _build_dsl


def _png_bytes():
    buffer = io.BytesIO()
    Image.new("RGBA", (6, 4), (200, 10, 10, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def _png_url(tmp_path):
    path = tmp_path / "secret.png"
    path.write_bytes(_png_bytes())
    return path_to_file_url(path)


def _data_uri():
    return "data:image/png;base64," + base64.b64encode(_png_bytes()).decode()


# --- the references ---------------------------------------------------------------

def test_file_references_in_dsl_cover_every_depth_and_svg_text():
    dsl = {"layers": [
        {"id": "a", "asset": {"url": "https://assets.example.com/a.png"}},
        {"id": "g", "type": "null", "children": [
            {"id": "b", "asset": {"url": "FILE:///srv/b.png"}},
            {"id": "c", "type": "null", "children": [
                {"id": "d", "asset": {"source": "llm_svg", "url": "",
                                      "svg": "<svg><image href='file:///srv/x.png'/></svg>"}},
                {"id": "e", "asset": {"svg": "<svg><rect style=\"fill:url( 'file:/x')\"/></svg>"}},
                {"id": "f", "asset": {"svg": "<svg><text>file: notes</text></svg>"}},
            ]},
        ]},
        {"id": "p", "type": "particle", "particle": {"texture": "anything"}},
    ]}
    assert file_references_in_dsl(dsl) == [
        "layers[1].children[0].asset.url",
        "layers[1].children[1].children[0].asset.svg",
        "layers[1].children[1].children[1].asset.svg",
    ]
    assert file_references_in_dsl({"layers": "x"}) == [] and file_references_in_dsl(None) == []


@pytest.mark.parametrize("source", ["inline", "url", "parent_run_id"])
def test_resolve_base_refuses_file_references_from_every_source(monkeypatch, tmp_path, source):
    base = _base([_svg_layer("S1"), _user_layer("U1", _png_url(tmp_path))])
    fields = {}
    if source == "inline":
        fields["base_dsl"] = base
    elif source == "url":
        monkeypatch.setattr(edit_common, "fetch_dsl_from_url", lambda url, **kw: json.loads(json.dumps(base)))
        fields["base_dsl"] = "https://assets.example.com/base.json"
    else:
        run_dir = tmp_path / "out" / "run_1"
        run_dir.mkdir(parents=True)
        (run_dir / "dsl.json").write_text(json.dumps(base), encoding="utf-8")
        fields["parent_run_id"] = "run_1"
    inp = AgentInput(edit_instruction="e", **fields)
    with pytest.raises(EditError, match="layers\\[1\\].asset.url") as caught:
        resolve_base(inp, stub_config(output_root=tmp_path / "out", allow_file_urls=False))
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"
    assert resolve_base(inp, stub_config(output_root=tmp_path / "out"))["layers"][1]["asset"]["url"].startswith(
        "file://")


@pytest.mark.parametrize("kind", ["edit_dsl", "edit_layers", "edit_layers_code_only"])
def test_edit_pipelines_refuse_a_base_with_file_assets_when_off(tmp_path, kind):
    base = _base([_svg_layer("S1"), _user_layer("U1", _png_url(tmp_path))])
    fields = {
        "edit_dsl": {"edit_instruction": "make it slower"},
        "edit_layers": {"edit_instruction": "make it slower", "target_layers": ["S1"]},
        "edit_layers_code_only": {"meta_overrides": {"duration": 3.0}},
    }[kind]
    inp = AgentInput(base_dsl=base, **fields)

    llm = _StubLLM([base])
    with pytest.raises(EditError) as caught:
        orchestrator.run(inp, stub_config(output_root=tmp_path / "off", allow_file_urls=False), llm=llm)
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"
    assert "allow_file_urls" in str(caught.value) and llm.calls == []

    llm = _StubLLM([base])
    out = orchestrator.run(inp, stub_config(output_root=tmp_path / "on"), llm=llm)
    urls = [layer.get("asset", {}).get("url") for layer in out.dsl["layers"]]
    assert any(isinstance(url, str) and url.startswith("file://") for url in urls)
    assert out.pipeline.value == kind.replace("_code_only", "")


def test_regenerate_refuses_an_inline_base_with_file_assets_when_off(tmp_path):
    base = _base([_user_layer("U1", _png_url(tmp_path))])
    inp = AgentInput(text="t", base_dsl=base, edit_instruction="redo", regenerate=True)
    with pytest.raises(EditError) as caught:
        orchestrator.run(inp, stub_config(output_root=tmp_path, allow_file_urls=False), llm=_StubLLM([]))
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"


# --- no local store when file URLs are off -----------------------------------------------

def test_embedded_image_is_not_stored_locally_when_off(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls.WithLayerUrlsPipeline._enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=u) for u in inp.layer_urls])
    data_uri = _data_uri()
    cfg = stub_config(output_root=tmp_path / "out", allow_file_urls=False, motion_check=False)
    with pytest.raises(ImageResourceError) as caught:
        orchestrator.run(AgentInput(text="t", layer_urls=[data_uri]), cfg, llm=_LayersLLM([_build_dsl([data_uri])]))
    assert describe_failure(caught.value)["error_code"] == "IMAGE_RESOURCE_FAILED"
    assert not (tmp_path / "out" / "assets").exists()


def test_regenerate_with_an_embedded_base_image_is_an_upload_failure_when_off(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    base = _base([_user_layer("U1", _data_uri())])
    inp = AgentInput(text="t", base_dsl=base, edit_instruction="redo", regenerate=True)
    llm = _StubLLM([])
    with pytest.raises(ImageResourceError) as caught:
        orchestrator.run(inp, stub_config(output_root=tmp_path, allow_file_urls=False), llm=llm)
    # Not a bogus INVALID_REQUEST for a file:// URL the service made itself.
    assert describe_failure(caught.value)["error_code"] == "IMAGE_RESOURCE_FAILED"
    assert not (tmp_path / "assets").exists() and llm.calls == []


def test_embedded_image_is_stored_locally_when_on(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    base = _base([_user_layer("U1", _data_uri())])
    inp = AgentInput(text="t", base_dsl=base, edit_instruction="redo", regenerate=True)
    llm = _LayersLLM([RuntimeError("stop after setup")])
    with pytest.raises(RuntimeError, match="stop after setup"):
        orchestrator.run(inp, stub_config(output_root=tmp_path), llm=llm)
    assert len(list((tmp_path / "assets").glob("*.png"))) == 1


def test_parse_request_without_a_store_keeps_data_images(tmp_path):
    data_uri = _data_uri()
    inp = parse_request({"text": "t", "layer_urls": [data_uri, "a.png"], "replacement_assets": {"L1": data_uri}},
                        base_dir=tmp_path, asset_store=None)
    assert inp.layer_urls[0] == data_uri and inp.replacement_assets["L1"] == data_uri
    assert inp.layer_urls[1].startswith("file://")   # paths still become file:// URLs
