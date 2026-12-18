"""``kiwibeat generate``: design-bridge validation of the final DSL (as ``check``
runs it) and the context it leaves for ``kiwibeat convert`` (local copies of
the remote images the DSL uses).

The model is scripted (``orchestrator.run`` gets a stub client); remote images
come from a loopback HTTP server; design-bridge is replaced except where a
test says otherwise. All inputs are built here.
"""
from __future__ import annotations

import copy
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kiwibeat import bridge, cli
from kiwibeat import context as ctxfile

from .test_cmd_prepare import (
    TEXT_SPEC, ScriptedModel, draw_images, layers_answer, prepare, text_answer, text_request, write_json,
)

REAL_AVAILABLE = bridge.available
BRIDGE_ERROR = {"code": "E_TIME", "path": "layers[1].time_range", "layer_id": "title", "message": "bad range"}


@pytest.fixture(autouse=True)
def no_bridge(monkeypatch):
    """No Node unless a test asks for it."""
    monkeypatch.setattr(bridge, "available", lambda: False)


@pytest.fixture
def scripted(monkeypatch):
    """``generate`` with a scripted model: ``scripted(answer, ...)`` returns the model."""
    real = cli.run

    def install(*answers):
        model = ScriptedModel(*answers)
        monkeypatch.setattr(cli, "run", lambda inp, cfg, **kw: real(inp, cfg, llm=model, **kw))
        return model
    return install


class ImageServer:
    """Serves the PNGs of a folder on 127.0.0.1. A path containing ``once`` is
    served the first time only (then 404): the pipeline reads it, the copy fails."""

    def __init__(self, folder: Path):
        self.hits = {}
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                server.hits[path] = server.hits.get(path, 0) + 1
                file = folder / path.lstrip("/").replace("once-", "")
                if not file.is_file() or ("once" in path and server.hits[path] > 1):
                    self.send_response(404)
                    self.end_headers()
                    return
                body = file.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def url(self, name: str, query: str = "") -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/{name}" + (f"?{query}" if query else "")

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def images(tmp_path, monkeypatch):
    for name in ("NO_PROXY", "no_proxy"):   # loopback: never through a proxy
        monkeypatch.setenv(name, "127.0.0.1,localhost")
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    draw_images(tmp_path / "art")
    with ImageServer(tmp_path / "art") as server:
        yield server


def remote_request(tmp_path: Path, urls) -> Path:
    return write_json(tmp_path / "remote.json", {
        "text": "slide the title in and spin the sun", "layer_urls": list(urls),
        "layer_positions": [[0, 0, 300, 400], None, None], "layer_rotations": [0, 0, 15],
        "text_layers": [TEXT_SPEC], "canvas_size": [300, 400], "duration_hint": 2,
    })


def generate(capsys, request: Path, out: Path, *extra):
    code = cli.main(["generate", "--request", str(request), "--out", str(out), *extra])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    result = json.loads(lines[0])
    assert json.loads((out / "result.json").read_text(encoding="utf-8")) == result
    return code, result


# --- design-bridge ---------------------------------------------------------------------

def test_generate_reports_that_the_bridge_was_not_run(tmp_path, capsys, scripted):
    scripted(text_answer())
    code, result = generate(capsys, text_request(tmp_path), tmp_path / "out")
    assert code == 0, result
    assert set(result) == {"ok", "dsl", "pipeline", "run_id", "warnings", "bridge", "context"}
    assert result["bridge"]["checked"] is False and "not available" in result["bridge"]["reason"]


def test_generate_fails_on_design_bridge_errors_as_check_does(tmp_path, capsys, monkeypatch, scripted):
    seen = []
    monkeypatch.setattr(bridge, "available", lambda: True)
    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: seen.append(copy.deepcopy(dsl)) or {
        "ok": False, "warnings": [], "errors": [BRIDGE_ERROR]})
    out = tmp_path / "out"
    out.mkdir()
    (out / "dsl.json").write_text("{}", encoding="utf-8")       # an earlier run's result
    scripted(text_answer())
    code, result = generate(capsys, text_request(tmp_path), out)
    assert code == 1 and result["ok"] is False
    assert set(result) == {"ok", "error_code", "error_stage", "retryable", "error_message", "bridge"}
    assert (result["error_code"], result["error_stage"], result["retryable"]) == (
        "MODEL_RESULT_INVALID", "result_validation", True)
    assert "design-bridge rejected the DSL" in result["error_message"] and "E_TIME" in result["error_message"]
    assert result["bridge"] == {"checked": True, "warnings": [], "errors": [BRIDGE_ERROR]}
    assert not (out / "dsl.json").exists() and not (out / "context.json").exists()
    assert seen[0]["meta"]["name"] == "bounce"        # the final DSL

    # check reports the same answer with the same code, stage, message and bridge object.
    ctx = tmp_path / "ctx"
    assert prepare(capsys, text_request(tmp_path), ctx)[0] == 0
    raw = write_json(tmp_path / "raw.json", text_answer())
    code = cli.main(["check", "--context", str(ctx), "--input", str(raw), "--output", str(tmp_path / "f.json")])
    checked = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1
    for key in ("error_code", "error_stage", "retryable", "error_message", "bridge"):
        assert checked[key] == result[key], key


def test_generate_reports_bridge_warnings_failures_and_no_bridge(tmp_path, capsys, monkeypatch, scripted):
    warning = {"code": "W_FONT", "path": "layers[0]", "layer_id": "square", "message": "font fallback"}
    monkeypatch.setattr(bridge, "available", lambda: True)
    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: {"ok": True, "errors": [], "warnings": [warning]})
    scripted(text_answer())
    code, result = generate(capsys, text_request(tmp_path), tmp_path / "o1")
    assert code == 0 and result["bridge"] == {"checked": True, "warnings": [warning]}
    assert warning not in result["warnings"]      # design-bridge's own, as in check

    def broken(dsl, **kw):
        raise bridge.BridgeError("node exploded", "internal")

    monkeypatch.setattr(bridge, "validate_dsl", broken)
    scripted(text_answer())
    code, result = generate(capsys, text_request(tmp_path), tmp_path / "o2")
    assert code == 0 and result["bridge"]["checked"] is False and "node exploded" in result["bridge"]["reason"]
    assert Path(result["dsl"]).is_file()

    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: pytest.fail("bridge called"))
    scripted(text_answer())
    code, result = generate(capsys, text_request(tmp_path), tmp_path / "o3", "--no-bridge")
    assert code == 0 and result["bridge"] == {"checked": False, "reason": "skipped (--no-bridge)"}


# --- the context for convert ----------------------------------------------------------

def test_generate_leaves_local_copies_of_remote_images_for_convert(tmp_path, capsys, monkeypatch, scripted, images):
    urls = [images.url("bg.png", "sig=bg-secret-0123"), images.url("title.png"), images.url("sun.png")]
    scripted(layers_answer(urls))
    out = tmp_path / "out"
    code, result = generate(capsys, remote_request(tmp_path, urls), out)
    assert code == 0 and result["pipeline"] == "with_layer_urls", result
    assert result["context"] == str((out / "context.json").resolve())
    assert not [w for w in result["warnings"] if w["code"] == "preview_images_not_saved"]
    context = json.loads((out / "context.json").read_text(encoding="utf-8"))
    assert context["written_by"] == "generate" and context["pipeline"] == "with_layer_urls"
    assert [row["slot_url"] for row in context["layers"]] == urls
    assert [row["local_image_path"] for row in context["layers"]] == [
        "image_copies/00.png", "image_copies/01.png", "image_copies/02.png"]
    for row, name in zip(context["layers"], ("bg", "title", "sun")):
        assert (out / row["local_image_path"]).read_bytes() == (tmp_path / "art" / f"{name}.png").read_bytes()
    assert context["layers"][2]["layer_ids"] == ["sun"]

    # convert finds the context next to dsl.json and embeds the copies.
    seen = {}
    monkeypatch.setattr(bridge, "convert", lambda dsl_path, out_dir, **kw: seen.update(kw) or {
        "ok": True, "files": {"ge": str(out_dir / "ge.json")}, "validation": {"warnings": []}})
    assert cli.main(["convert", "--input", result["dsl"], "--out", str(tmp_path / "preview")]) == 0
    converted = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert converted["context"] == result["context"]
    assert seen["asset_map"] == {row["slot_url"]: str((out / row["local_image_path"]).resolve())
                                 for row in context["layers"]}

    # check and enrich do not take it for a prepare context.
    raw = write_json(tmp_path / "raw.json", layers_answer(urls))
    code = cli.main(["check", "--context", str(out), "--input", str(raw), "--output", str(tmp_path / "f.json")])
    refused = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and refused["error_code"] == "INVALID_REQUEST"
    assert "kiwibeat generate" in refused["error_message"] and "kiwibeat prepare" in refused["error_message"]


def test_a_copy_that_cannot_be_saved_is_a_warning(tmp_path, capsys, scripted, images):
    urls = [images.url("bg.png"), images.url("once-title.png", "token=secret-0123"), images.url("sun.png")]
    scripted(layers_answer(urls))
    out = tmp_path / "out"
    code, result = generate(capsys, remote_request(tmp_path, urls), out)
    assert code == 0, result
    [warning] = [w for w in result["warnings"] if w["code"] == "preview_images_not_saved"]
    assert warning["stage"] == "write_context" and warning["count"] == 1
    shown = images.url("once-title.png", "token=[REDACTED]")
    assert warning["images"] == [{"url": shown, "layer_ids": ["title"], "reason": warning["images"][0]["reason"]}]
    assert "404" in warning["images"][0]["reason"] and shown in warning["message"]
    assert "secret-0123" not in json.dumps(result)
    context = json.loads((out / "context.json").read_text(encoding="utf-8"))
    title = context["layers"][1]
    assert title["local_image_path"] is None and "404" in title["error"]
    assert [row["local_image_path"] for row in context["layers"]][::2] == ["image_copies/00.png", "image_copies/02.png"]


def test_text_only_context_and_a_failed_run_leaves_no_stale_context(tmp_path, capsys, scripted):
    scripted(text_answer())
    out = tmp_path / "out"
    code, result = generate(capsys, text_request(tmp_path), out)
    assert code == 0 and json.loads((out / "context.json").read_text(encoding="utf-8"))["layers"] == []
    (out / "image_copies").mkdir()
    (out / "image_copies" / "00.png").write_bytes(b"old")
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    code, result = generate(capsys, tmp_path / "missing.json", out)
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"
    assert sorted(p.name for p in out.iterdir()) == ["notes.txt", "result.json"]


def test_a_context_generate_did_not_write_is_kept(tmp_path, capsys, scripted, images):
    """generate into a prepare folder: prepare's context.json (which convert can use too) stays."""
    urls = [images.url("bg.png"), images.url("title.png"), images.url("sun.png")]
    out = tmp_path / "ctx"
    assert prepare(capsys, remote_request(tmp_path, urls), out)[0] == 0
    before = (out / "context.json").read_bytes()
    scripted(layers_answer(urls))
    code, result = generate(capsys, remote_request(tmp_path, urls), out)
    assert code == 0 and result["context"] is None
    [warning] = [w for w in result["warnings"] if w["code"] == "preview_images_not_saved"]
    assert warning["count"] == 3 and "not written by kiwibeat generate" in warning["images"][0]["reason"]
    assert (out / "context.json").read_bytes() == before and not (out / "image_copies").exists()


def test_the_context_writer_on_any_dsl(tmp_path, monkeypatch):
    """Every http(s) image in the tree, once per URL (data: and file: images are convert's own job);
    no time left in the request budget: nothing downloaded, every image reported."""
    def layer(layer_id, url, children=()):
        return {"id": layer_id, "type": "layer", "asset": {"source": "user", "url": url}, "children": list(children)}

    dsl = {"meta": {}, "layers": [
        layer("a", "https://cdn.example.com/a.png"),
        {"id": "g", "type": "null", "children": [layer("b", "HTTPS://cdn.example.com/b.png"),
                                                 layer("a2", "https://cdn.example.com/a.png")]},
        layer("c", "file:///tmp/c.png"), layer("d", "data:image/png;base64,AAAA"),
        {"id": "s", "type": "layer", "asset": {"source": "llm_svg", "url": "", "svg": "<svg/>"}},
    ]}
    assert ctxfile.remote_image_urls(dsl) == {"https://cdn.example.com/a.png": ["a", "a2"],
                                              "HTTPS://cdn.example.com/b.png": ["b"]}
    monkeypatch.setattr(ctxfile, "_download", lambda url, deadline: pytest.fail("downloaded past the deadline"))
    path, problems = ctxfile.write_generate_context(tmp_path, dsl, run_id="r", pipeline="edit_dsl",
                                                    deadline=time.monotonic() - 1)
    assert path == tmp_path / "context.json"
    assert [p["url"] for p in problems] == ["https://cdn.example.com/a.png", "HTTPS://cdn.example.com/b.png"]
    assert all("no time left" in p["reason"] for p in problems)
    rows = json.loads(path.read_text(encoding="utf-8"))["layers"]
    assert [row["local_image_path"] for row in rows] == [None, None]


@pytest.mark.skipif(not REAL_AVAILABLE(), reason="Node or the bridge npm packages are not installed")
def test_real_chain_generate_then_convert_embeds_the_remote_images(tmp_path, capsys, monkeypatch, scripted, images):
    monkeypatch.setattr(bridge, "available", REAL_AVAILABLE)
    urls = [images.url("bg.png"), images.url("title.png"), images.url("sun.png")]
    scripted(layers_answer(urls))
    code, result = generate(capsys, remote_request(tmp_path, urls), tmp_path / "out")
    assert code == 0 and result["bridge"]["checked"] is True, result
    code = cli.main(["convert", "--input", result["dsl"], "--out", str(tmp_path / "preview")])
    converted = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and converted["context"] == result["context"], converted
    html = Path(converted["preview"]).read_text(encoding="utf-8")
    data = json.loads(html.split('id="kiwibeat-data">', 1)[1].split("</script>", 1)[0])
    embedded = [item["url"] for item in data["ge"]["images"]]
    assert embedded and all(url.startswith("data:image/png;base64,") for url in embedded)
    assert json.loads(Path(converted["ge"]).read_text(encoding="utf-8"))["images"][0]["url"] in urls
