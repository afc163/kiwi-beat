"""``kiwibeat convert`` and the ``kiwibeat.bridge`` wrapper.

The tests in the first half replace the Node call; the ones marked
``needs_bridge`` run the real scripts in ``bridge/`` and are skipped when Node
or the npm packages are not installed. All inputs are built here.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from kiwibeat import bridge, cli
from kiwibeat.core.error_codes import CODES
from kiwibeat.core.local_files import path_to_file_url

needs_bridge = pytest.mark.skipif(not bridge.available(), reason="Node or the bridge npm packages are not installed")

STATIC = {
    "rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
    "anchor": {"a": False, "value": [0, 0, 0]}, "opacity": {"a": False, "value": 1},
}


def _dsl(image_url: str) -> dict:
    return {
        "meta": {"name": "Convert test", "duration": 2, "fps": 30, "width": 200, "height": 100, "loop": True},
        "layers": [{
            "id": "picture", "name": "picture", "type": "layer", "width": 20, "height": 10, "time_range": [0, 2],
            "description": {"self": "picture", "composite": "picture"},
            "asset": {"url": image_url, "source": "user", "format": "png", "prompt": ""},
            "position": {"a": True, "animation": [
                {"t": [0, 1], "start": [0, 0, 0], "end": [100, 50, 0], "easing": [0.42, 0, 0.58, 1]}]},
            **STATIC,
        }],
    }


def _image(path: Path) -> Path:
    Image.new("RGBA", (20, 10), (255, 0, 0, 255)).save(path)
    return path


def _write(path: Path, value) -> Path:
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _run(capsys, *argv):
    code = cli.main(["convert", *argv])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


# ------------------------------------------------------------- without Node


def test_convert_is_a_subcommand():
    with pytest.raises(SystemExit) as caught:
        cli.main(["convert", "--help"])
    assert caught.value.code == 0


@pytest.mark.parametrize("content, expected", [(None, "not found"), ("{not json", "cannot read"), ("[1]", "JSON object")])
def test_bad_input_file_is_an_invalid_request(tmp_path, capsys, monkeypatch, content, expected):
    monkeypatch.setattr(bridge, "convert", lambda *a, **kw: pytest.fail("the bridge must not run"))
    path = tmp_path / "dsl.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    code, result = _run(capsys, "--input", str(path), "--out", str(tmp_path / "out"))
    assert code == 1 and result["ok"] is False
    assert result["error_code"] == "INVALID_REQUEST" and expected in result["error_message"]


def test_unknown_format_is_an_invalid_request(tmp_path, capsys):
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"), "--formats", "gif")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"


@pytest.mark.parametrize("kind, code_name", [
    ("node_missing", "CONVERTER_NOT_AVAILABLE"), ("node_version", "CONVERTER_NOT_AVAILABLE"),
    ("bridge_missing", "CONVERTER_NOT_AVAILABLE"), ("packages_missing", "CONVERTER_NOT_AVAILABLE"),
    ("timeout", "CONVERSION_FAILED"), ("internal", "CONVERSION_FAILED"), ("out_dir_refused", "INVALID_REQUEST"),
])
def test_bridge_errors_map_to_codes(tmp_path, capsys, monkeypatch, kind, code_name):
    def fail(*args, **kwargs):
        raise bridge.BridgeError("no bridge today", kind)

    monkeypatch.setattr(bridge, "convert", fail)
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"))
    assert code == 1 and result == {"ok": False, "error_code": code_name, "error_message": "no bridge today"}
    assert code_name in CODES


def test_validation_failure_lists_the_errors(tmp_path, capsys, monkeypatch):
    errors = [{"code": "L001", "path": "layers[0].id", "layer_id": None, "message": "id is missing"}]
    monkeypatch.setattr(bridge, "convert", lambda *a, **kw: {
        "ok": False, "error": "the DSL does not pass design-bridge validation",
        "validation": {"ok": False, "errors": errors, "warnings": []}})
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"))
    assert code == 1 and result["error_code"] == "CONVERSION_FAILED" and result["errors"] == errors


def test_context_images_are_passed_as_the_asset_map(tmp_path, capsys, monkeypatch):
    seen = {}

    def convert(dsl_path, out_dir, **kwargs):
        seen.update(kwargs, dsl_path=dsl_path, out_dir=out_dir)
        return {"ok": True, "files": {"lottie": str(out_dir / "lottie.json")}, "validation": {"warnings": []},
                "diagnostics": {"ge": ["a note"]}, "skipped": {"ge": "why"}, "asset_problems": []}

    monkeypatch.setattr(bridge, "convert", convert)
    ctx = tmp_path / "ctx"
    ctx.mkdir()
    absolute = tmp_path / "elsewhere.png"
    _write(ctx / "context.json", {"version": 1, "layers": [
        {"slot_url": "https://example.com/a.png", "local_image_path": "images/00.png"},
        {"slot_url": "https://example.com/b.png", "local_image_path": str(absolute)},
        {"slot_url": "https://example.com/c.png"}, "junk",
    ]})
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"), "--context", str(ctx), "--formats", "lottie", "--title", "T")
    assert code == 0 and result["ok"] is True
    assert seen["asset_map"] == {"https://example.com/a.png": str((ctx / "images" / "00.png").resolve()),
                                 "https://example.com/b.png": str(absolute)}
    assert seen["formats"] == ["lottie"] and seen["title"] == "T" and seen["preview"] is True
    assert result["skipped"] == {"ge": "why"} and result["notes"] == ["ge: a note"]
    assert "ge" not in result and "preview" not in result


def test_context_next_to_the_input_is_used_when_none_is_given(tmp_path, capsys, monkeypatch):
    """``generate`` leaves <out>/context.json next to <out>/dsl.json: convert finds it."""
    seen = []
    monkeypatch.setattr(bridge, "convert", lambda dsl_path, out_dir, **kw: seen.append(kw["asset_map"]) or {
        "ok": True, "files": {"lottie": str(out_dir / "lottie.json")}, "validation": {"warnings": []}})
    run_dir, other = tmp_path / "run", tmp_path / "other"
    run_dir.mkdir()
    other.mkdir()
    dsl_path = _write(run_dir / "dsl.json", _dsl("https://example.com/a.png"))
    _write(run_dir / "context.json", {"version": 1, "layers": [
        {"slot_url": "https://example.com/a.png", "local_image_path": "image_copies/00.png"}]})
    _write(other / "context.json", {"layers": [{"slot_url": "https://example.com/a.png", "local_image_path": "x.png"}]})

    code, result = _run(capsys, "--input", str(dsl_path), "--out", str(tmp_path / "out"))
    assert code == 0 and seen[-1] == {"https://example.com/a.png": str((run_dir / "image_copies" / "00.png").resolve())}
    assert result["context"] == str((run_dir / "context.json").resolve())
    # An explicit --context wins; it may name the folder or its context.json.
    for given in (other, other / "context.json"):
        code, result = _run(capsys, "--input", str(dsl_path), "--out", str(tmp_path / "out"), "--context", str(given))
        assert code == 0 and seen[-1] == {"https://example.com/a.png": str((other / "x.png").resolve())}
        assert result["context"] == str((other / "context.json").resolve())
    # No context.json next to the input: none.
    lonely = _write(tmp_path / "lonely.json", _dsl("https://example.com/a.png"))
    code, result = _run(capsys, "--input", str(lonely), "--out", str(tmp_path / "out"))
    assert code == 0 and seen[-1] is None and "context" not in result
    # One that cannot be read is skipped with a note, not an error (nobody asked for it).
    (run_dir / "context.json").write_text("{not json", encoding="utf-8")
    code, result = _run(capsys, "--input", str(dsl_path), "--out", str(tmp_path / "out"))
    assert code == 0 and seen[-1] is None and "context" not in result
    assert any("context.json" in note and "not used" in note for note in result["notes"]), result["notes"]


def test_convert_help_mentions_the_automatic_context(capsys):
    with pytest.raises(SystemExit):
        cli.main(["convert", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "context.json next to --input" in text


def test_remote_urls_are_masked_in_what_convert_prints(tmp_path, capsys, monkeypatch):
    raw = "https://user:pw@cdn.example.com/a.png?token=abc123&w=2#top"
    masked = "https://[REDACTED]@cdn.example.com/a.png?token=[REDACTED]&w=[REDACTED]"
    issue = {"code": "W1", "path": "layers[0]", "layer_id": "a", "message": f"image {raw} is remote"}
    for skipped in ({}, {"ge": f"cannot load {raw}"}):
        monkeypatch.setattr(bridge, "convert", lambda *a, **kw: {
            "ok": True, "files": {"lottie": "/x/lottie.json"}, "validation": {"warnings": [issue]},
            # an earlier bridge printed full URLs; this one masks them already: both come out masked
            "asset_problems": [{"url": raw, "message": f"cannot read {raw}"}, {"url": masked, "message": "bad"}],
            "diagnostics": {"ge": [f"{raw} not embedded"]}, "skipped": skipped})
        code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                            "--out", str(tmp_path / "out"))
        text = json.dumps(result)
        assert code == 0 and "abc123" not in text and "user:pw" not in text
        assert result["notes"][:3] == [f"image {masked}: cannot read {masked}", f"image {masked}: bad",
                                       f"ge: {masked} not embedded"]
        assert result["warnings"][0]["message"] == f"image {masked} is remote"
    monkeypatch.setattr(bridge, "convert", lambda *a, **kw: {
        "ok": False, "error": f"no output for {raw}",
        "validation": {"errors": [dict(issue, message=f"bad {raw}")], "warnings": []}})
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"))
    assert code == 1 and "abc123" not in json.dumps(result)
    assert result["error_message"] == f"no output for {masked}" and result["errors"][0]["message"] == f"bad {masked}"


def test_missing_context_file_is_an_invalid_request(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bridge, "convert", lambda *a, **kw: pytest.fail("the bridge must not run"))
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(tmp_path / "out"), "--context", str(tmp_path / "nope"))
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and "context file not found" in result["error_message"]


def test_bridge_dir_and_node_are_found_or_explained(tmp_path, monkeypatch):
    monkeypatch.setenv("KIWIBEAT_BRIDGE_DIR", str(tmp_path))
    with pytest.raises(bridge.BridgeError) as caught:
        bridge.bridge_dir()
    assert caught.value.kind == "bridge_missing" and "KIWIBEAT_BRIDGE_DIR" in str(caught.value)
    assert bridge.available() is False
    (tmp_path / "convert.mjs").write_text("", encoding="utf-8")
    assert bridge.bridge_dir() == tmp_path
    assert bridge.available() is False  # no npm packages there
    monkeypatch.setenv("KIWIBEAT_NODE", str(tmp_path / "no-such-node"))
    with pytest.raises(bridge.BridgeError) as caught:
        bridge.node_binary()
    assert caught.value.kind == "node_missing"


def test_bridge_dir_search_order(tmp_path, monkeypatch):
    """KIWIBEAT_BRIDGE_DIR, then <package>/../bridge, then ./bridge (a non-editable
    install run from the repository root); a folder counts only with convert.mjs."""
    package_side, cwd_side, env_side = tmp_path / "pkg" / "bridge", tmp_path / "repo" / "bridge", tmp_path / "env"
    for folder in (package_side, cwd_side, env_side):
        folder.mkdir(parents=True)
    monkeypatch.setattr(bridge, "_PACKAGE_BRIDGE_DIR", package_side)
    monkeypatch.chdir(tmp_path / "repo")

    with pytest.raises(bridge.BridgeError) as caught:     # none holds convert.mjs
        bridge.bridge_dir()
    message = str(caught.value)
    assert caught.value.kind == "bridge_missing"
    assert "KIWIBEAT_BRIDGE_DIR" in message and str(package_side) in message and str(cwd_side) in message

    (cwd_side / "convert.mjs").write_text("", encoding="utf-8")
    assert bridge.bridge_dir() == cwd_side
    (package_side / "convert.mjs").write_text("", encoding="utf-8")
    assert bridge.bridge_dir() == package_side
    monkeypatch.setenv("KIWIBEAT_BRIDGE_DIR", str(env_side))
    with pytest.raises(bridge.BridgeError) as caught:     # a wrong override is an error, not a fallback
        bridge.bridge_dir()
    assert "KIWIBEAT_BRIDGE_DIR" in str(caught.value) and str(env_side) in str(caught.value)
    (env_side / "convert.mjs").write_text("", encoding="utf-8")
    assert bridge.bridge_dir() == env_side


def test_script_failures_become_bridge_errors(tmp_path, monkeypatch):
    (tmp_path / "convert.mjs").write_text("", encoding="utf-8")
    monkeypatch.setenv("KIWIBEAT_BRIDGE_DIR", str(tmp_path))
    monkeypatch.setattr(bridge, "node_binary", lambda: "node")

    def run_with(stdout, returncode, stderr=""):
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, returncode, stdout, stderr))

    run_with('{"ok": false, "error": "Node 18 is too old", "error_kind": "node_version"}\n', 3)
    with pytest.raises(bridge.BridgeError) as caught:
        bridge.validate_dsl({})
    assert caught.value.kind == "node_version" and "too old" in str(caught.value)

    run_with("", 1, "SyntaxError: something broke\n")
    with pytest.raises(bridge.BridgeError) as caught:
        bridge.validate_dsl({})
    assert caught.value.kind == "internal" and "something broke" in str(caught.value)

    run_with('noise\n{"ok": true, "errors": [], "warnings": []}\n', 0)
    assert bridge.validate_dsl({})["ok"] is True

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="node", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(bridge.BridgeError) as caught:
        bridge.validate_dsl({}, timeout=1)
    assert caught.value.kind == "timeout"


# ---------------------------------------------------------------- real Node


@needs_bridge
def test_real_validate_accepts_and_rejects():
    good = bridge.validate_dsl(_dsl("https://example.com/a.png"))
    assert good["ok"] is True and good["errors"] == []
    bad = _dsl("https://example.com/a.png")
    del bad["meta"]["fps"]
    result = bridge.validate_dsl(bad)
    assert result["ok"] is False and result["errors"] and set(result["errors"][0]) == {"code", "path", "layer_id", "message"}


@needs_bridge
def test_real_convert_writes_lottie_ge_and_preview(tmp_path, capsys):
    image = _image(tmp_path / "red.png")
    dsl_path = _write(tmp_path / "final.json", _dsl(path_to_file_url(image)))
    out = tmp_path / "out"
    code, result = _run(capsys, "--input", str(dsl_path), "--out", str(out))
    assert code == 0 and result["ok"] is True, result
    assert result["skipped"] == {}
    lottie = json.loads(Path(result["lottie"]).read_text(encoding="utf-8"))
    picture = next(asset for asset in lottie["assets"] if asset.get("p"))
    assert picture["u"] == "assets/" and (out / "assets" / picture["p"]).read_bytes() == image.read_bytes()
    ge = json.loads(Path(result["ge"]).read_text(encoding="utf-8"))
    assert [item["url"] for item in ge["images"]] == ["assets/" + picture["p"]]
    html = Path(result["preview"]).read_text(encoding="utf-8")
    assert "<title>Convert test · KiwiBeat preview</title>" in html and "data:image/png;base64," in html
    # The input file is not touched.
    assert json.loads(dsl_path.read_text(encoding="utf-8")) == _dsl(path_to_file_url(image))


@needs_bridge
def test_real_convert_refuses_a_folder_it_did_not_write(tmp_path, capsys):
    out = tmp_path / "site"
    (out / "assets").mkdir(parents=True)
    (out / "index.html").write_text("<h1>mine</h1>", encoding="utf-8")
    (out / "assets" / "logo.png").write_bytes(b"mine")
    code, result = _run(capsys, "--input", str(_write(tmp_path / "d.json", _dsl("https://example.com/a.png"))),
                        "--out", str(out))
    assert code == 1 and result["error_code"] == "INVALID_REQUEST", result
    assert "delete the folder or choose another" in result["error_message"]
    assert (out / "index.html").read_text(encoding="utf-8") == "<h1>mine</h1>"
    assert (out / "assets" / "logo.png").read_bytes() == b"mine"
    assert sorted(p.name for p in out.iterdir()) == ["assets", "index.html"]


@needs_bridge
def test_real_redaction_matches_the_python_rule():
    """bridge/common.mjs redactUrl and kiwibeat.llm.redaction.redact_url agree."""
    from kiwibeat.llm.redaction import redact_url

    urls = ["https://user:pw@cdn.example.com/a/b.png?x=1&sig=abc#frag", "https://cdn.example.com/a.png?token",
            "https://cdn.example.com/a.png?x=&y=1&&z==2", "http://[::1]:8080/a.png?k=v", "https://h.example/p",
            "file:///tmp/a.png", "https://h.example:8443/a%20b.png?q=%2F&r"]
    script = ("import { redactUrl } from %s; process.stdout.write(JSON.stringify(%s.map(redactUrl)));"
              % (json.dumps((bridge.bridge_dir() / "common.mjs").as_uri()), json.dumps(urls)))
    done = subprocess.run([bridge.node_binary(), "--input-type=module", "-e", script], capture_output=True,
                          text=True, check=True)
    assert json.loads(done.stdout) == [redact_url(url) for url in urls]


@needs_bridge
def test_real_convert_reports_design_bridge_errors(tmp_path, capsys):
    bad = _dsl("https://example.com/a.png")
    bad["layers"].append(dict(bad["layers"][0]))  # duplicate id
    code, result = _run(capsys, "--input", str(_write(tmp_path / "bad.json", bad)), "--out", str(tmp_path / "out"))
    assert code == 1 and result["error_code"] == "CONVERSION_FAILED" and result["errors"]
    assert not (tmp_path / "out").exists()
