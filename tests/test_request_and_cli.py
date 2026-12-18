"""parse_request (request files) and ``kiwibeat generate`` end to end against a local stub server."""
from __future__ import annotations

import base64
import copy
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

from kiwibeat import cli
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import RouterError
from kiwibeat.core.local_files import file_url_to_path, path_to_file_url
from kiwibeat.core.particle_contract import ParticleSourceUnsupportedError
from kiwibeat.core.types import OutputFormat
from kiwibeat.request import REQUEST_KEYS, parse_request
from kiwibeat.storage import LocalImageStore

from .test_pipeline_text_only import _valid_dsl
from .test_pipeline_with_layers import _build_dsl

API_KEY = "sk-cli-test-secret-0123456789"


def _png(size=(8, 6)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, (10, 200, 30, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


def _parse(data, tmp_path, store=None):
    return parse_request(data, base_dir=tmp_path, asset_store=store or LocalImageStore(tmp_path / "assets"))


# --- parse_request ---------------------------------------------------------------------

def test_paths_become_file_urls_relative_to_the_request_folder(tmp_path):
    (tmp_path / "my layers").mkdir()
    inp = _parse({
        "text": "t",
        "layer_urls": ["my layers/a #1.png", "https://assets.example.com/b.png", "file:///abs/c.png"],
        "replacement_assets": {"L1": "repl.png"},
        "base_dsl": "base dir/dsl.json",
    }, tmp_path)
    assert file_url_to_path(inp.layer_urls[0]) == (tmp_path / "my layers" / "a #1.png").resolve()
    assert inp.layer_urls[1:] == ["https://assets.example.com/b.png", "file:///abs/c.png"]
    assert file_url_to_path(inp.replacement_assets["L1"]) == (tmp_path / "repl.png").resolve()
    assert file_url_to_path(inp.base_dsl) == (tmp_path / "base dir" / "dsl.json").resolve()
    inp = _parse({"text": "t", "ref_image_url": "C:/images/ref.png"}, tmp_path)
    assert inp.ref_image_url.startswith("file://")   # a drive letter is not a URL scheme


def test_data_images_go_to_the_asset_store(tmp_path):
    data_uri = "data:image/png;base64," + base64.b64encode(_png()).decode()
    inp = _parse({"text": "t", "layer_urls": [data_uri], "ref_image_url": None,
                  "replacement_assets": {"L1": data_uri}}, tmp_path)
    stored = file_url_to_path(inp.layer_urls[0])
    assert stored.parent == (tmp_path / "assets").resolve() and stored.read_bytes() == _png()
    assert inp.replacement_assets["L1"] == inp.layer_urls[0]
    with pytest.raises(RouterError, match="layer_urls\\[0\\]"):
        _parse({"text": "t", "layer_urls": ["data:image/png;base64,AAAA"]}, tmp_path)


def test_inline_base_dsl_and_defaults(tmp_path):
    inp = _parse({"edit_instruction": "faster", "base_dsl": {"meta": {}, "layers": []}}, tmp_path)
    assert inp.base_dsl == {"meta": {}, "layers": []} and inp.text == ""
    assert inp.output_format == OutputFormat.IR and inp.output_format_explicit is False
    assert inp.preserve_layer_order is True and inp.canvas_size_explicit is False
    assert _parse({"text": "t", "base_dsl": "  "}, tmp_path).base_dsl is None


def test_unknown_keys_are_listed(tmp_path):
    for key in ("splitter_impl", "decomposition_mode", "num_layers", "timeout_seconds", "model_name", "x"):
        with pytest.raises(RouterError, match=key):
            _parse({"text": "t", key: 1}, tmp_path)
    assert "validation_retries" not in REQUEST_KEYS and "alpha_bleed" not in REQUEST_KEYS


@pytest.mark.parametrize("data, needle", [
    ({"layer_urls": "a.png"}, "layer_urls must be an array"),
    ({"target_layers": "L1"}, "target_layers must be an array"),
    ({"layer_urls": [1]}, "layer_urls\\[0\\] must be a string"),
    ({"replacement_assets": ["a.png"]}, "replacement_assets must be an object"),
    ({"replacement_assets": {"L1": ""}}, "non-empty"),
    ({"canvas_size": "400x400"}, "canvas_size"),
    ({"canvas_size": [400, -1]}, "canvas_size"),
    ({"canvas_size": [400.5, 300]}, "canvas_size"),
    ({"layer_positions": [[1, 2, 3]]}, "layer_positions\\[0\\]"),
    ({"layer_positions": {"a": 1}}, "layer_positions must be an array"),
    ({"duration_hint": "2"}, "duration_hint must be a number"),
    ({"fps_hint": 29.5}, "fps_hint must be an integer"),
    ({"debug": "true"}, "debug"),
    ({"text": 5}, "text must be a string"),
    ({"base_dsl": 5}, "base_dsl must be an object or a string"),
    ({"meta_overrides": {"width": 3}}, "meta_overrides"),
    ({"output_formats": ["png"]}, "unsupported output format"),
    ({"output_formats": 3}, "output_formats must be"),
    ({"layer_rotations": "10"}, "layer_rotations"),
    ({"duration_hint": 0}, "duration_hint must be positive"),
    ({"duration_hint": -1.5}, "duration_hint must be positive"),
    ({"fps_hint": -1}, "fps_hint must be positive"),
    ({"fps_hint": 0}, "fps_hint must be positive"),
    ({"output_formats": " , "}, "names no format"),
])
def test_strict_types(tmp_path, data, needle):
    with pytest.raises(RouterError, match=needle) as caught:
        _parse({"text": "t", **data}, tmp_path)
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"


@pytest.mark.parametrize("raw, internal, explicit", [
    (None, OutputFormat.IR, False), ("dsl", OutputFormat.IR, True), ("ir, lottie", OutputFormat.LOTTIE, True),
    (["DSL", "ge"], OutputFormat.GE, True), ([], OutputFormat.IR, False),
])
def test_output_formats(tmp_path, raw, internal, explicit):
    data = {"text": "t"} if raw is None else {"text": "t", "output_formats": raw}
    inp = _parse(data, tmp_path)
    assert (inp.output_format, inp.output_format_explicit) == (internal, explicit)


def test_particle_requests_accept_only_ir(tmp_path, monkeypatch):
    monkeypatch.setattr("kiwibeat.request.normalize_particle_effects", lambda raw: [{"stub": True}] if raw else [])
    assert _parse({"text": "t", "particle_effects": [{}]}, tmp_path).output_format == OutputFormat.IR
    assert _parse({"text": "t", "particle_effects": [{}], "output_formats": ["dsl"]}, tmp_path).particle_effects
    with pytest.raises(RouterError, match="particle_effects"):
        _parse({"text": "t", "particle_effects": [{}], "output_formats": ["lottie"]}, tmp_path)


def test_particle_source_unsupported_passes_through(tmp_path, monkeypatch):
    def unsupported(raw):
        raise ParticleSourceUnsupportedError("unsupported GE value type")

    monkeypatch.setattr("kiwibeat.request.normalize_particle_effects", unsupported)
    with pytest.raises(ParticleSourceUnsupportedError) as caught:
        _parse({"text": "t", "particle_effects": [{}]}, tmp_path)
    assert describe_failure(caught.value)["error_code"] == "PARTICLE_SOURCE_UNSUPPORTED"


# --- stub OpenAI-compatible server --------------------------------------------------------

def _moving(dsl):
    dsl = copy.deepcopy(dsl)
    dsl["layers"][0]["position"] = {"a": True, "animation": [
        {"t": [0, 1], "start": [50, 50, 0], "end": [70, 50, 0], "easing": [0.4, 0, 0.6, 1]}]}
    return dsl


class _StubServer:
    """Answers chat completions as SSE: layer-summary calls (they carry an
    image) get a sentence, every other call the next canned DSL."""

    def __init__(self, status=200):
        self.status = status
        self.dsls = []
        self.requests = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stub.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                if stub.status != 200:
                    payload = json.dumps({"error": {"code": stub.status, "message": "denied"}}).encode()
                    self.send_response(stub.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                user = body["messages"][-1]["content"]
                has_image = isinstance(user, list) and any(b.get("type") == "image_url" for b in user)
                text = "绿色方块；无文字" if has_image else json.dumps(stub.dsls.pop(0), ensure_ascii=False)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("X-Request-ID", "stub-req-1")
                self.end_headers()
                for start in range(0, len(text), 200):
                    chunk = {"choices": [{"delta": {"content": text[start:start + 200]}}]}
                    self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                done = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
                self.wfile.write(f"data: {json.dumps(done)}\n\ndata: [DONE]\n\n".encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def model_env(monkeypatch):
    def configure(server):
        for name in ("NO_PROXY", "no_proxy"):   # the stub is local: never through a proxy
            monkeypatch.setenv(name, "127.0.0.1,localhost")
        monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", server.base_url)
        monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", API_KEY)
        monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    return configure


def _generate(capsys, request_path, out_dir, *extra):
    code = cli.main(["generate", "--request", str(request_path), "--out", str(out_dir), "-v", *extra])
    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert len(lines) == 1, captured.out
    result = json.loads(lines[0])
    assert json.loads((Path(out_dir) / "result.json").read_text(encoding="utf-8")) == result
    for text in (captured.out, captured.err, (Path(out_dir) / "result.json").read_text(encoding="utf-8")):
        assert API_KEY not in text
    return code, result, captured


def _write_request(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_generate_text_only_with_layers_and_edit(tmp_path, capsys, model_env):
    with _StubServer() as server:
        model_env(server)

        # 1. text only
        server.dsls.append(_moving(_valid_dsl()))
        request = _write_request(tmp_path / "text.json", {"text": "a bouncing square"})
        code, result, captured = _generate(capsys, request, tmp_path / "out1")
        assert code == 0 and result["ok"] is True, result
        assert set(result) == {"ok", "dsl", "pipeline", "run_id", "warnings", "bridge", "context"}
        assert result["pipeline"] == "text_only"
        dsl_path = Path(result["dsl"])
        assert dsl_path == (tmp_path / "out1" / "dsl.json").resolve()
        assert json.loads(dsl_path.read_text(encoding="utf-8"))["layers"][0]["id"] == "L1"
        assert server.requests[-1]["auth"] == f"Bearer {API_KEY}"
        assert server.requests[-1]["path"] == "/v1/chat/completions"
        assert "max_tokens" not in server.requests[-1]["body"]
        assert "agent_request_succeeded" in captured.err   # -v logs to stderr

        # 2. with layers: local PNG files next to the request
        layers = tmp_path / "layers"
        layers.mkdir()
        for name in ("bg.png", "logo.png"):
            (layers / name).write_bytes(_png())
        urls = [path_to_file_url(layers / name) for name in ("bg.png", "logo.png")]
        layered = _moving(_build_dsl(urls))
        layered["layers"][1]["position"] = {"a": False, "value": [150, 150, 0]}   # side by side
        server.dsls.append(layered)
        request = _write_request(tmp_path / "layers.json", {
            "text": "slide the logo in", "layer_urls": ["layers/bg.png", "layers/logo.png"],
            "canvas_size": [200, 200],
        })
        code, result, _ = _generate(capsys, request, tmp_path / "out2")
        assert code == 0 and result["pipeline"] == "with_layer_urls", result
        dsl = json.loads(Path(result["dsl"]).read_text(encoding="utf-8"))
        assert sorted(layer["asset"]["url"] for layer in dsl["layers"]) == sorted(urls)
        summaries = [r for r in server.requests if isinstance(r["body"]["messages"][-1]["content"], list)]
        assert len(summaries) == 2   # one vision summary per layer, the PNG inlined as base64
        image = summaries[0]["body"]["messages"][-1]["content"][1]["image_url"]["url"]
        assert image.startswith("data:image/png;base64,")

        # 3. edit the text-only result (base_dsl as a path)
        edited = _moving(_valid_dsl())
        edited["meta"]["name"] = "edited"
        server.dsls.append(edited)
        request = _write_request(tmp_path / "edit.json", {
            "edit_instruction": "make it slower", "base_dsl": "out1/dsl.json",
        })
        code, result, _ = _generate(capsys, request, tmp_path / "out3")
        assert code == 0 and result["pipeline"] == "edit_dsl", result
        assert json.loads(Path(result["dsl"]).read_text(encoding="utf-8"))["meta"]["name"] == "edited"
    assert server.dsls == []
    assert len(server.requests) == 5   # 1 + (2 layer summaries + 1) + 1: no retries


def test_generate_auth_failure(tmp_path, capsys, model_env):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "dsl.json").write_text("{}", encoding="utf-8")   # stale result of an earlier run
    with _StubServer(status=401) as server:
        model_env(server)
        request = _write_request(tmp_path / "r.json", {"text": "t"})
        code, result, _ = _generate(capsys, request, out_dir)
    assert code == 1 and result["ok"] is False
    assert set(result) == {"ok", "error_code", "error_stage", "retryable", "error_message"}
    assert (result["error_code"], result["retryable"]) == ("MODEL_GATEWAY_AUTH", False)
    assert not (out_dir / "dsl.json").exists()


@pytest.mark.parametrize("content", [None, "{not json"])
def test_generate_bad_request_file(tmp_path, capsys, content):
    request = tmp_path / "r.json"
    if content is not None:
        request.write_text(content, encoding="utf-8")
    code, result, _ = _generate(capsys, request, tmp_path / "out")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and result["error_stage"] == "request"
    assert not (tmp_path / "out" / "dsl.json").exists()


def test_generate_without_a_model_endpoint(tmp_path, capsys):
    request = _write_request(tmp_path / "r.json", {"text": "t"})
    code, result, _ = _generate(capsys, request, tmp_path / "out")
    assert code == 1 and result["error_code"] == "MODEL_NOT_CONFIGURED"


def test_generate_rejects_lottie_without_a_converter(tmp_path, capsys, model_env):
    with _StubServer() as server:
        model_env(server)
        request = _write_request(tmp_path / "r.json", {"text": "t", "output_formats": ["lottie"]})
        code, result, _ = _generate(capsys, request, tmp_path / "out")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and "converter" in result["error_message"]
    assert "`kiwibeat convert`" in result["error_message"] and "later release" not in result["error_message"]
    assert server.requests == []


def test_usage_errors_exit_2(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["generate", "--request", "r.json"])
    assert caught.value.code == 2
    with pytest.raises(SystemExit) as caught:
        cli.main([])
    assert caught.value.code == 2
    capsys.readouterr()


def test_help_lists_generate(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--help"])
    assert caught.value.code == 0 and "generate" in capsys.readouterr().out


def test_module_entry_point_is_guarded():
    import importlib

    importlib.import_module("kiwibeat.__main__")   # importing must not run the CLI


# --- review fixes: file URLs off, redaction ----------------------------------------------

def test_cli_with_file_urls_off_keeps_data_images_and_refuses_paths(tmp_path, capsys, model_env, monkeypatch):
    from kiwibeat.core import image_resources as image_resources_module

    monkeypatch.setattr(image_resources_module, "DEFAULT_UPLOADER", None)
    data_uri = "data:image/png;base64," + base64.b64encode(_png()).decode()
    with _StubServer() as server:
        model_env(server)
        monkeypatch.setenv("KIWIBEAT_ALLOW_FILE_URLS", "0")
        server.dsls.append(_moving(_build_dsl([data_uri])))
        request = _write_request(tmp_path / "data.json", {"text": "t", "layer_urls": [data_uri]})
        code, result, _ = _generate(capsys, request, tmp_path / "out1")
        # data: kept as it is; with no uploader, publishing it fails (no local store, no file:// path)
        assert code == 1 and result["error_code"] == "IMAGE_RESOURCE_FAILED", result
        assert not (tmp_path / "out1" / "assets").exists() and server.dsls == []

        (tmp_path / "a.png").write_bytes(_png())
        request = _write_request(tmp_path / "path.json", {"text": "t", "layer_urls": ["a.png"]})
        requests_before = len(server.requests)
        code, result, _ = _generate(capsys, request, tmp_path / "out2")
        assert code == 1 and result["error_code"] == "INVALID_REQUEST"
        assert "not allowed" in result["error_message"] and len(server.requests) == requests_before


def test_cli_ordinary_headers_never_change_the_output(tmp_path, capsys, model_env, monkeypatch):
    out_dir = tmp_path / "kiwibeat_out"
    with _StubServer() as server:
        model_env(server)
        monkeypatch.setenv("KIWIBEAT_LLM_HEADERS", json.dumps({"X-Title": "kiwibeat", "X-Env": "text_only"}))
        server.dsls.append(_moving(_valid_dsl()))
        request = _write_request(tmp_path / "r.json", {"text": "t"})
        code, result, _ = _generate(capsys, request, out_dir)
    assert code == 0, result
    assert result["dsl"] == str((out_dir / "dsl.json").resolve()) and result["pipeline"] == "text_only"
    assert "[REDACTED]" not in json.dumps(result)
    assert server.requests[0]["body"]["model"] == "model-a"


BARE_KEY = "sk-bare-header-key-0123"


def test_cli_redacts_the_bare_key_of_a_bearer_header(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_HEADERS", json.dumps({"Authorization": f"Bearer {BARE_KEY}"}))
    # stderr: the request text is logged at INFO (-v); no endpoint is configured
    request = _write_request(tmp_path / "r1.json", {"text": f"mention {BARE_KEY} here"})
    code, result, captured = _generate(capsys, request, tmp_path / "o1")
    assert code == 1 and result["error_code"] == "MODEL_NOT_CONFIGURED"
    assert BARE_KEY not in captured.err and "[REDACTED]" in captured.err
    # stdout and result.json: an unknown request key is echoed in the error message
    request = _write_request(tmp_path / "r2.json", {"text": "t", BARE_KEY: 1})
    code, result, captured = _generate(capsys, request, tmp_path / "o2")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"
    assert "[REDACTED]" in result["error_message"]
    for text in (captured.out, (tmp_path / "o2" / "result.json").read_text(encoding="utf-8")):
        assert BARE_KEY not in text


def test_cli_secret_values(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "Bearer sk-env-key-0123, k2")
    monkeypatch.setenv("KIWIBEAT_LLM_HEADERS", json.dumps({
        "X-Title": "kiwibeat-title", "Cookie": "sid=cookie-value-0123", "x-api-key": "header-key-0123"}))
    monkeypatch.setenv("KIWIBEAT_LLM_EXTRA_BODY", json.dumps({"api_key": "body-key-0123", "model_hint": "plain-value"}))
    monkeypatch.setenv("KIWIBEAT_VISION_EXTRA_BODY", json.dumps({"token": "vision-token-0123"}))
    secrets = set(cli._secret_values())
    assert {"sk-env-key-0123", "Bearer sk-env-key-0123", "cookie-value-0123", "header-key-0123",
            "body-key-0123", "vision-token-0123"} <= secrets
    assert not secrets & {"kiwibeat-title", "plain-value", "k2"}   # ordinary or under 8 chars

