"""file:// support: local_files helpers, the readers, the request URL check and the local image store."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import sys

import pytest
from PIL import Image

from kiwibeat import orchestrator
from kiwibeat.config import AgentConfig
from kiwibeat.core import image_resources as image_resources_module
from kiwibeat.core import local_files
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import EditError, RouterError
from kiwibeat.core.image_meta import fetch_image_size
from kiwibeat.core.image_resources import ImageResources
from kiwibeat.core.local_files import (
    file_url_to_path,
    is_file_url,
    path_to_file_url,
    read_local_file,
    sniff_image,
)
from kiwibeat.core.request_urls import check_request_urls
from kiwibeat.core.types import AgentInput, LayerSplitResult
from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.edit_common import fetch_dsl_from_url
from kiwibeat.storage import LocalImageStore

from .conftest import stub_config
from .test_pipeline_text_only import _StubLLM, _valid_dsl


def _png(size=(4, 3), color=(255, 0, 0, 255)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _png_file(tmp_path, name="layer.png", size=(4, 3)):
    path = tmp_path / name
    path.write_bytes(_png(size))
    return path


# --- local_files ---------------------------------------------------------------------

def test_file_url_round_trip_with_odd_names(tmp_path):
    path = _png_file(tmp_path, "a b#c%d?.png")
    url = path_to_file_url(path)
    assert url.startswith("file:///") and "#" not in url[8:] and " " not in url
    assert file_url_to_path(url) == path.resolve()
    assert is_file_url(url) and is_file_url("FILE:///x") and not is_file_url("https://x/a.png")
    assert file_url_to_path("file://localhost" + url[len("file://"):]) == path.resolve()


@pytest.mark.parametrize("url, needle", [
    ("file://server/share/a.png", "host"),
    ("file:///tmp/a.png?x=1", "query"),
    ("file:///tmp/a.png#frag", "query or fragment"),
    ("file:relative/a.png", "absolute"),
    ("file:///tmp/a%00b.png", "NUL"),
    ("https://example.com/a.png", "not a file"),
])
def test_bad_file_urls_are_rejected(url, needle):
    with pytest.raises(ValueError, match=needle):
        file_url_to_path(url)


def test_read_local_file_limits(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"x" * 10)
    assert read_local_file(path, 10) == b"x" * 10
    with pytest.raises(ValueError, match="larger than 9 bytes"):
        read_local_file(path, 9)
    with pytest.raises(ValueError, match="not a regular file"):
        read_local_file(tmp_path, 100)
    with pytest.raises(FileNotFoundError):
        read_local_file(tmp_path / "missing", 100)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_fifo_is_rejected_without_blocking(tmp_path):
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="not a regular file"):
        read_local_file(fifo, 100)


def test_growing_file_is_capped(monkeypatch, tmp_path):
    path = tmp_path / "grows.bin"
    path.write_bytes(b"y" * 50)
    real_fstat = os.fstat

    class Small:
        def __init__(self, st):
            self.st_mode, self.st_size = st.st_mode, 5   # the size seen before it grew

    monkeypatch.setattr(local_files.os, "fstat", lambda fd: Small(real_fstat(fd)))
    with pytest.raises(ValueError, match="larger than 10 bytes"):
        read_local_file(path, 10)


def test_sniff_image():
    assert sniff_image(_png()) == "image/png"
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, format="JPEG")
    assert sniff_image(buffer.getvalue()) == "image/jpeg"
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, format="BMP")
    with pytest.raises(ValueError, match="unsupported image format"):
        sniff_image(buffer.getvalue())
    with pytest.raises(ValueError):
        sniff_image(b"{\"meta\": {}}")


# --- readers ---------------------------------------------------------------------------

def test_read_image_size_reads_file_urls_like_http(tmp_path):
    path = _png_file(tmp_path, size=(7, 5))
    size = wlu._read_image_size(path_to_file_url(path))
    assert tuple(size) == (7, 5) and size.alpha_bbox == [0, 0, 7, 5] and size.content == path.read_bytes()
    with pytest.raises(ValueError, match="not allowed"):
        wlu._read_image_size(path_to_file_url(path), allow_file_urls=False)


def test_measure_layer_forwards_allow_file_urls_only_when_off(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(wlu, "_read_image_size", lambda url, **kw: seen.append(kw) or wlu._ImageSize((1, 1)))
    deps = type("Deps", (), {"config": AgentConfig(output_root=tmp_path, allow_file_urls=False), "llm": None})()
    monkeypatch.setattr(wlu, "_summarize_layer", lambda *a, **k: None)
    wlu._enrich_one_layer(deps, 0, LayerSplitResult(url="file:///x.png"), detailed=False)
    deps.config = AgentConfig(output_root=tmp_path)
    wlu._enrich_one_layer(deps, 0, LayerSplitResult(url="file:///x.png"), detailed=False)
    assert seen == [{"allow_file_urls": False}, {}]


def test_fetch_image_size_file_urls(tmp_path):
    path = _png_file(tmp_path, size=(9, 4))
    assert fetch_image_size(path_to_file_url(path)) == (9, 4)
    with pytest.raises(ValueError, match="not allowed"):
        fetch_image_size(path_to_file_url(path), allow_file_urls=False)


def _dsl_file(tmp_path, data, name="base.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path_to_file_url(path)


def test_fetch_dsl_from_file_url(tmp_path, caplog):
    url = _dsl_file(tmp_path, {"meta": {"name": "x"}, "layers": []})
    with caplog.at_level(logging.INFO, logger="kiwibeat.pipelines.edit_common"):
        assert fetch_dsl_from_url(url) == {"meta": {"name": "x"}, "layers": []}
    resolved = [json.loads(r.getMessage()) for r in caplog.records if '"base_resolved"' in r.getMessage()]
    assert resolved and "http_status" not in resolved[0] and resolved[0]["source"] == "url"


@pytest.mark.parametrize("content, match", [
    ("{not json", "did not return valid JSON"),
    ("[1, 2]", "did not return a JSON object"),
    ({"v": "5", "fr": 30, "layers": []}, "no 'meta' field"),
    ({"meta": {}, "elements": []}, "no 'layers' field"),
])
def test_fetch_dsl_from_file_url_format_rejections(tmp_path, content, match):
    url = _dsl_file(tmp_path, content)
    with pytest.raises(EditError, match=match):   # never an AttributeError on a missing response
        fetch_dsl_from_url(url)


def test_fetch_dsl_from_file_url_refused_or_missing(tmp_path):
    url = _dsl_file(tmp_path, {"meta": {}, "layers": []})
    with pytest.raises(EditError, match="not allowed"):
        fetch_dsl_from_url(url, allow_file_urls=False)
    with pytest.raises(EditError, match="reading base_dsl file failed"):
        fetch_dsl_from_url(path_to_file_url(tmp_path / "missing.json"))


# --- request URL check -------------------------------------------------------------------

@pytest.mark.parametrize("fields", [
    {"layer_urls": ["layers/a.png"]},
    {"layer_urls": [""]},
    {"layer_urls": ["ftp://host/a.png"]},
    {"layer_urls": ["C:/images/a.png"]},
    {"ref_image_url": "a.png"},
    {"replacement_assets": {"L1": "a.png"}},
    {"base_dsl": "base.json"},
    {"base_dsl": "data:application/json;base64,e30="},
])
def test_url_check_rejects_paths_and_unknown_schemes(fields):
    with pytest.raises(RouterError):
        check_request_urls(AgentInput(text="t", **fields), allow_file_urls=True)


def test_url_check_accepts_urls_and_absent_values(tmp_path):
    path = _png_file(tmp_path)
    check_request_urls(AgentInput(
        text="t",
        layer_urls=["https://assets.example.com/a.png", "HTTP://assets.example.com/b.png",
                    "data:image/png;base64,AAAA", path_to_file_url(path)],
        ref_image_url="",
        replacement_assets={"L1": path_to_file_url(path)},
        base_dsl="   ",
    ), allow_file_urls=True)


def test_url_check_file_references(tmp_path):
    good = path_to_file_url(_png_file(tmp_path))
    text = tmp_path / "notes.txt"
    text.write_text("hello")
    for fields, needle in [
        ({"layer_urls": [good]}, "not allowed"),
    ]:
        with pytest.raises(RouterError, match=needle):
            check_request_urls(AgentInput(text="t", **fields), allow_file_urls=False)
    for fields, needle in [
        ({"layer_urls": [path_to_file_url(tmp_path / "missing.png")]}, "cannot read"),
        ({"layer_urls": [path_to_file_url(text)]}, "not a usable image"),
        ({"layer_urls": [path_to_file_url(tmp_path)]}, "not a regular file"),
        ({"layer_urls": ["file://host/a.png"]}, "host"),
    ]:
        with pytest.raises(RouterError, match=needle):
            check_request_urls(AgentInput(text="t", **fields), allow_file_urls=True)
    # A base DSL file is not an image: only its form, kind and size are checked.
    check_request_urls(AgentInput(text="t", base_dsl=path_to_file_url(text)), allow_file_urls=True)


def _refusing_llm():
    return _StubLLM([])


@pytest.mark.parametrize("fields", [
    {"layer_urls": ["a.png"]},                                   # bare path
    {"layer_urls": ["@NOTES@"]},                                  # non-image local file
    {"layer_urls": ["@PNG@"], "allow_off": True},                 # file URLs off
    {"base_dsl": "@BASE@", "edit_instruction": "e", "allow_off": True},
    {"base_dsl": "@INLINE@", "edit_instruction": "redo", "regenerate": True, "allow_off": True},
])
def test_run_rejects_bad_urls_before_any_model_call(tmp_path, fields):
    png = path_to_file_url(_png_file(tmp_path))
    notes = tmp_path / "notes.txt"
    notes.write_text("not an image")
    base = _dsl_file(tmp_path, {"meta": {"name": "b"}, "layers": []})
    inline = {"meta": {"name": "b", "width": 100, "height": 100, "duration": 1, "fps": 30},
              "layers": [{"id": "L1", "type": "layer", "asset": {"source": "user", "url": png}}]}
    fields = dict(fields)
    allow = not fields.pop("allow_off", False)
    for key, value in list(fields.items()):
        if value == "@NOTES@" or value == ["@NOTES@"]:
            fields[key] = [path_to_file_url(notes)]
        elif value == ["@PNG@"]:
            fields[key] = [png]
        elif value == "@BASE@":
            fields[key] = base
        elif value == "@INLINE@":
            fields[key] = inline
    llm = _refusing_llm()
    cfg = stub_config(output_root=tmp_path / "out", allow_file_urls=allow)
    # A file:// asset inside an inline base is refused when the base is read
    # (EditError) since the review fix; everything else by the URL check (RouterError).
    with pytest.raises((RouterError, EditError)) as caught:
        orchestrator.run(AgentInput(text="t", **fields), cfg, llm=llm)
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"
    assert llm.calls == []


# --- local image store -----------------------------------------------------------------------

def test_local_store_is_content_addressed_and_idempotent(tmp_path):
    store = LocalImageStore(tmp_path / "assets")
    raw = _png()
    first = store(raw, "image_1.png")
    second = store(raw, "image_2.PNG")
    assert first == second and first.startswith("file://")
    path = file_url_to_path(first)
    assert path.parent == (tmp_path / "assets").resolve()
    assert len(path.stem) == 32 and path.suffix == ".png" and path.read_bytes() == raw
    assert sorted(p.name for p in path.parent.iterdir()) == [path.name]   # no temp files left


@pytest.mark.parametrize("filename, suffix", [
    ("../../escape.png", ".png"), ("UPPER.JPEG", ".jpeg"), ("no_extension", ".png"),
    ("evil.exe", ".png"), ("", ".png"), ("x.webp", ".webp"),
])
def test_local_store_file_names(tmp_path, filename, suffix):
    url = LocalImageStore(tmp_path / "s")(_png(), filename)
    path = file_url_to_path(url)
    assert path.parent == (tmp_path / "s").resolve() and path.suffix == suffix


def test_local_store_relative_root(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    url = LocalImageStore("rel/assets")(_png(), "a.png")
    assert file_url_to_path(url).parent == (tmp_path / "rel" / "assets").resolve()
    check_request_urls(AgentInput(text="t", layer_urls=[url]), allow_file_urls=True)


def test_image_resources_accept_file_urls_but_not_data_urls(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    data_uri = "data:image/png;base64," + base64.b64encode(_png()).decode()
    url = ImageResources(fallback_uploader=LocalImageStore(tmp_path)).url(data_uri)
    assert url.startswith("file://")
    from kiwibeat.core.errors import ImageResourceError
    for bad in ("data:image/png;base64,AAAA", "ftp://x/a.png", "file://host/a.png", "relative.png"):
        with pytest.raises(ImageResourceError):
            ImageResources(uploader=lambda raw, name, bad=bad: bad).url(data_uri)


def test_uploader_order(monkeypatch, tmp_path):
    data_uri = "data:image/png;base64," + base64.b64encode(_png()).decode()
    fallback = LocalImageStore(tmp_path)
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", lambda raw, name: "https://cdn.example.com/d.png")
    assert ImageResources(fallback_uploader=fallback).url(data_uri) == "https://cdn.example.com/d.png"
    assert ImageResources(lambda raw, name: "https://cdn.example.com/i.png",
                          fallback_uploader=fallback).url(data_uri) == "https://cdn.example.com/i.png"


def test_data_layer_url_becomes_a_local_asset_through_run(monkeypatch, tmp_path):
    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    data_uri = "data:image/png;base64," + base64.b64encode(_png((10, 10))).decode()
    monkeypatch.setattr(wlu.WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=u) for u in inp.layer_urls])

    from .test_pipeline_with_layers import _build_dsl

    llm = _StubLLM([_build_dsl([data_uri])])
    cfg = stub_config(output_root=tmp_path / "out", motion_check=False)
    out = orchestrator.run(AgentInput(text="move it", layer_urls=[data_uri]), cfg, llm=llm)
    url = out.dsl["layers"][0]["asset"]["url"]
    assert url.startswith("file://")
    stored = file_url_to_path(url)
    assert stored.parent == (tmp_path / "out" / "assets").resolve() and stored.is_file()
