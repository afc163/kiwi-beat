"""Fixes for five review findings in the model client, the request file reader
and the local image limits:

1. a base URL with a query string, and query values / userinfo kept out of
   logs, metadata and error messages;
2. unknown URL schemes are not local paths, and ``allow_file_urls=False``
   refuses local references before any file-system access;
3. short configured values are never treated as secrets;
4. one byte cap for local images, larger ones downscaled before inlining;
5. an empty or filtered answer is not a key failure.
"""
from __future__ import annotations

import base64
import io
import json
import time
from pathlib import Path

import pytest
import requests
from PIL import Image

from kiwibeat import cli
from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import LLMNetworkError, LLMSchemaError, RouterError
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.core.request_urls import check_request_urls
from kiwibeat.core.types import AgentInput, PipelineName
from kiwibeat.llm.client import LLMClient
from kiwibeat.llm.http_diagnostics import collect_http_error
from kiwibeat.llm import redaction
from kiwibeat.llm.redaction import body_secrets, header_secrets, key_secrets
from kiwibeat.request import parse_request
from kiwibeat.storage import LocalImageStore

MODE = PipelineName.WITH_LAYER_URLS
MODEL = "model-a"
FALLBACK = "model-b"
URL = "https://gw.example.com/v1/chat/completions"
QUERY_SECRET = "query-secret-123"
USERINFO_SECRET = "userinfo-pass-123"
# A public api-version query parameter, as Azure-style endpoints take it.
API_VERSION = "api-version=2024-10-21".split("=", 1)[1]
QUERY_URL =f"https://user-name:{USERINFO_SECRET}@gw.example.com/v1/chat/completions?key={QUERY_SECRET}&api-version=2024-10-21"
SHOWN_QUERY_URL = "https://[REDACTED]@gw.example.com/v1/chat/completions?key=[REDACTED]&api-version=[REDACTED]"
DSL_TEXT = '{"meta": {}, "layers": []}'


# --- stubs ----------------------------------------------------------------------------

class _JSONResponse:
    """A complete non-streaming answer."""

    status_code = 200

    def __init__(self, payload, headers=None):
        self.headers = {"Content-Type": "application/json", **(headers or {})}
        self.text = json.dumps(payload)
        self.content = self.text.encode()
        self.closed = False

    def close(self):
        self.closed = True


class _SSEResponse:
    status_code = 200

    def __init__(self, chunks, headers=None):
        self.headers = {"Content-Type": "text/event-stream", **(headers or {})}
        self.lines = [f"data:{json.dumps(chunk)}".encode() for chunk in chunks] + [b"data:[DONE]"]
        self.closed = False

    def iter_lines(self, decode_unicode=False):
        return iter(self.lines)

    def close(self):
        self.closed = True


class _ErrorResponse:
    def __init__(self, status, body, headers=None):
        self.status_code = status
        self.content = json.dumps(body).encode()
        self.headers = {"Content-Type": "application/json", **(headers or {})}

    def iter_content(self, chunk_size):
        yield self.content

    def close(self):
        pass


def _answer(kind, stream):
    """``ok`` / ``empty`` / ``filtered`` answer as an SSE or a JSON response
    (``empty`` without streaming: an empty body)."""
    content = {"ok": DSL_TEXT, "empty": "", "filtered": "partial"}[kind]
    finish = "content_filter" if kind == "filtered" else "stop"
    if stream:
        return _SSEResponse([{"choices": [{"delta": {"content": content}, "finish_reason": finish}]}])
    response = _JSONResponse({"choices": [{"message": {"content": content}, "finish_reason": finish}]})
    if kind == "empty":
        response.text, response.content = "", b""
    return response


def _session(monkeypatch, responses):
    """Stub the pooled session (and plain ``requests.post``); each item of
    ``responses`` is a response, an exception to raise or a factory."""
    calls = []

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        item = responses[min(len(calls), len(responses)) - 1]
        item = item() if callable(item) else item
        if isinstance(item, BaseException):
            raise item
        return item

    class Session:
        def post(self, url, **kwargs):
            return post(url, **kwargs)

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    monkeypatch.setattr("kiwibeat.llm.client.requests.post", post)
    return calls


def _client(*, stream=True, url=URL, tokens=("test-key-0001",), **provider_fields):
    provider_fields.setdefault("models", [MODEL])
    provider_fields.setdefault("initial_network_retries", 0)
    provider = LLMProviderConfig(name="test", url=url, tokens=list(tokens), stream=stream, **provider_fields)
    config = {"default_animator_model": MODEL}
    if FALLBACK in provider.models:
        config["fallback_animator_models"] = (FALLBACK,)
    return LLMClient(AgentConfig(llm_providers=[provider], **config))


def _png(size=(8, 6)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, (10, 200, 30, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


# --- 1. base URL with a query string ------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("https://res.example.com/openai/deployments/dep-1/chat/completions?api-version=2024-10-21",
     "https://res.example.com/openai/deployments/dep-1/chat/completions?api-version=2024-10-21"),
    ("https://gw.example.com/v1?key=abc", "https://gw.example.com/v1/chat/completions?key=abc"),
    ("https://gw.example.com/v1/?key=abc#frag", "https://gw.example.com/v1/chat/completions?key=abc#frag"),
    ("https://gw.example.com/v1/", "https://gw.example.com/v1/chat/completions"),
    ("https://gw.example.com/v1/chat/completions/", "https://gw.example.com/v1/chat/completions"),
    ("https://gw.example.com", "https://gw.example.com/chat/completions"),
])
def test_only_the_path_decides_where_chat_completions_goes(monkeypatch, raw, expected):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", raw)
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "test-key-0001")
    monkeypatch.setenv("KIWIBEAT_MODEL", MODEL)
    assert load_config().llm_providers[0].url == expected


@pytest.mark.parametrize("url, shown", [
    (URL, URL),
    (QUERY_URL, SHOWN_QUERY_URL),
    ("https://gw.example.com:8443/v1/chat/completions?flag&key=#frag",
     "https://gw.example.com:8443/v1/chat/completions?[REDACTED]&key="),
    ("http://[::1/v1?key=abc", "http://[REDACTED URL]"),
])
def test_redact_url_keeps_scheme_host_path_and_parameter_names(url, shown):
    assert redaction.redact_url(url) == shown


def test_url_secrets_are_credential_like_query_values_and_userinfo():
    url = ("https://user-name:userinfo-pass-123@gw.example.com/v1?api-key=api-key-value-1"
           "&API_KEY=api-key-value-2&access_token=token-value-123&sig=signature-value-1"
           "&key=a%2Bencoded-key&api-version=2024-10-21&key2=short")
    secrets = set(redaction.url_secrets(url))
    assert {"user-name", USERINFO_SECRET, "api-key-value-1", "api-key-value-2", "token-value-123",
            "signature-value-1", "a%2Bencoded-key", "a+encoded-key"} <= secrets
    assert not secrets & {API_VERSION, "short"}


@pytest.mark.parametrize("stream", [True, False])
def test_endpoint_metadata_hides_query_values_and_userinfo(monkeypatch, stream):
    calls = _session(monkeypatch, [_answer("ok", stream)])
    client = LLMClient(AgentConfig())
    method = client._post_stream_and_extract_text if stream else client._post_and_extract_text
    assert method(QUERY_URL, {}, {}, provider_name="test", model=MODEL) == DSL_TEXT
    assert client.last_call_meta["endpoint"] == SHOWN_QUERY_URL
    assert calls[0]["url"] == QUERY_URL   # the configured URL is what is called


@pytest.mark.parametrize("stream", [True, False])
def test_transport_errors_hide_query_values(monkeypatch, stream):
    error = requests.exceptions.ConnectionError(
        "HTTPSConnectionPool(host='gw.example.com', port=443): Max retries exceeded with url: "
        f"/v1/chat/completions?key={QUERY_SECRET}&api-version=2024-10-21 (Caused by timeout)")
    _session(monkeypatch, [error])
    client = _client(stream=stream, url=QUERY_URL)
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_dsl("S", "U", mode_hint=MODE)
    text = str(caught.value) + json.dumps(client.last_call_meta, default=str)
    for private in (QUERY_SECRET, USERINFO_SECRET, API_VERSION):
        assert private not in text
    assert "key=[REDACTED]&api-version=[REDACTED]" in str(caught.value)


@pytest.mark.parametrize("stream", [True, False])
def test_query_credentials_are_redacted_from_error_bodies(monkeypatch, stream):
    response = _ErrorResponse(503, {"error": {"code": QUERY_SECRET, "status": "UNAVAILABLE"}},
                              {"X-Request-ID": f"rid-{QUERY_SECRET}"})
    _session(monkeypatch, [response])
    client = _client(stream=stream, url=f"{URL}?key={QUERY_SECRET}")
    with pytest.raises(LLMNetworkError):
        client.generate_dsl("S", "U", mode_hint=MODE)
    meta = client.last_call_meta
    assert QUERY_SECRET not in json.dumps(meta, default=str)
    assert {"code": "[REDACTED]", "status": "UNAVAILABLE"} in meta["http_error"]["records"]
    assert "trace_id" not in meta


def test_cli_secret_values_include_query_credentials(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", f"https://gw.example.com/v1?key={QUERY_SECRET}")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://other.example.com/v1?token=other-token-123")
    assert {QUERY_SECRET, "other-token-123"} <= set(cli._secret_values())


# --- 2. unknown schemes and allow_file_urls in parse_request ------------------------------

@pytest.mark.parametrize("value, scheme", [
    ("s3://bucket/a.png", "s3"),
    ("oss://my-bucket/a.png", "oss"),
    ("javascript:alert(1)", "javascript"),
    ("httpx://example.com/a.png", "httpx"),
    ("ftp://example.com/a.png", "ftp"),
])
def test_unknown_schemes_are_left_for_the_url_check(tmp_path, value, scheme):
    inp = parse_request({"text": "t", "layer_urls": [value], "ref_image_url": value,
                         "replacement_assets": {"L1": value}, "base_dsl": value},
                        base_dir=tmp_path, asset_store=None)
    assert inp.layer_urls == [value] and inp.ref_image_url == value
    assert inp.replacement_assets == {"L1": value} and inp.base_dsl == value
    with pytest.raises(RouterError, match=f"unsupported URL scheme '{scheme}'") as caught:
        check_request_urls(inp, allow_file_urls=True)
    assert "cannot read local file" not in str(caught.value)


@pytest.mark.parametrize("value", ["C:/images/ref.png", "C:\\images\\ref.png", "d:/ref.png", "ref.png"])
def test_paths_and_drive_letters_still_become_file_urls(tmp_path, value):
    inp = parse_request({"text": "t", "ref_image_url": value}, base_dir=tmp_path, asset_store=None)
    assert inp.ref_image_url.startswith("file://")


def test_url_check_reads_a_drive_letter_as_a_path():
    with pytest.raises(RouterError, match="give a local file as a file:// URL"):
        check_request_urls(AgentInput(text="t", layer_urls=["C:/images/a.png"]), allow_file_urls=True)


@pytest.mark.parametrize("field, value", [
    ("layer_urls", ["a.png"]),
    ("layer_urls", ["../../secret.png"]),
    ("layer_urls", ["file:///abs/c.png"]),
    ("ref_image_url", "C:/images/ref.png"),
    ("replacement_assets", {"L1": "repl.png"}),
    ("base_dsl", "base.json"),
    ("base_dsl", "FILE:///abs/base.json"),
])
def test_local_references_are_refused_before_any_file_access_when_off(monkeypatch, tmp_path, field, value):
    def touched(*args, **kwargs):
        pytest.fail("the file system was touched")

    monkeypatch.setattr(Path, "resolve", touched)
    monkeypatch.setattr("kiwibeat.request.path_to_file_url", touched)
    with pytest.raises(RouterError, match="not allowed") as caught:
        parse_request({"text": "t", field: value}, base_dir=tmp_path, asset_store=None, allow_file_urls=False)
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"


def test_urls_and_data_images_pass_when_file_urls_are_off(tmp_path):
    data_uri = "data:image/png;base64," + base64.b64encode(_png()).decode()
    inp = parse_request({"text": "t", "layer_urls": ["https://assets.example.com/a.png", data_uri]},
                        base_dir=tmp_path, asset_store=LocalImageStore(tmp_path / "assets"),
                        allow_file_urls=False)
    assert inp.layer_urls == ["https://assets.example.com/a.png", data_uri]
    assert not (tmp_path / "assets").exists()


def test_cli_passes_allow_file_urls_to_parse_request(monkeypatch, tmp_path, capsys):
    seen = {}
    real = cli.parse_request

    def spy(data, **kwargs):
        seen.update(kwargs)
        return real(data, **kwargs)

    monkeypatch.setattr(cli, "parse_request", spy)
    monkeypatch.setattr("kiwibeat.request.path_to_file_url",
                        lambda *a, **k: pytest.fail("the file system was touched"))
    monkeypatch.setenv("KIWIBEAT_ALLOW_FILE_URLS", "0")
    request = tmp_path / "r.json"
    request.write_text(json.dumps({"text": "t", "layer_urls": ["a.png"]}), encoding="utf-8")
    code = cli.main(["generate", "--request", str(request), "--out", str(tmp_path / "out")])
    result = json.loads(capsys.readouterr().out)
    assert code == 1 and result["error_code"] == "INVALID_REQUEST", result
    assert "not allowed" in result["error_message"]
    assert seen["allow_file_urls"] is False


# --- 3. short values are never secrets --------------------------------------------------------

def test_short_values_are_never_secrets():
    assert set(header_secrets({"Cookie": "v=1; uid=42"})) == {"v=1; uid=42"}
    assert set(header_secrets({"Cookie": "sid=cookie-value-0123; v=1"})) == {
        "sid=cookie-value-0123; v=1", "cookie-value-0123"}
    assert set(key_secrets(["k2", "Bearer k3", "test-key-0123"])) == {"Bearer k3", "test-key-0123"}
    assert set(body_secrets({"token": "t1", "api_key": "body-key-0123"})) == {"body-key-0123"}
    response = _ErrorResponse(503, {"error": {"code": "ERR-1042", "status": "UNAVAILABLE"}},
                              {"X-Request-ID": "req-abc-123"})
    result = collect_http_error(response, secrets=["1", "42"])
    assert result["records"] == [{"code": "ERR-1042", "status": "UNAVAILABLE"}]
    assert result["headers"]["x-request-id"] == "req-abc-123"


@pytest.mark.parametrize("stream", [True, False])
def test_short_cookie_values_keep_the_request_id_and_the_digits(monkeypatch, stream):
    response = _ErrorResponse(503, {"error": {"code": "ERR-1042", "status": "UNAVAILABLE"}},
                              {"X-Request-ID": "req-abc-123"})
    _session(monkeypatch, [response])
    client = _client(stream=stream, extra_headers={"Cookie": "v=1; uid=42"})
    with pytest.raises(LLMNetworkError):
        client.generate_dsl("S", "U", mode_hint=MODE)
    meta = client.last_call_meta
    assert meta["trace_id"] == "req-abc-123"
    assert meta["http_error"]["headers"]["x-request-id"] == "req-abc-123"
    assert {"code": "ERR-1042", "status": "UNAVAILABLE"} in meta["http_error"]["records"]


# --- 4. local image limits ----------------------------------------------------------------------

INLINE_CAP = 16 * 1024 * 1024


def _padded_image(path, *, mode, fmt, size=(3000, 1000), pad_to=INLINE_CAP + 1024, corrupt=False):
    """An image file just over the inline cap (trailing padding); ``corrupt``
    breaks the PNG pixel data while the header stays readable."""
    buffer = io.BytesIO()
    color = (10, 200, 30, 128) if mode == "RGBA" else (10, 200, 30)
    Image.new(mode, size, color).save(buffer, format=fmt)
    data = bytearray(buffer.getvalue())
    if corrupt:
        start = data.index(b"IDAT") + 4
        data[start:start + 64] = b"\xff" * 64
    path.write_bytes(bytes(data) + b"\0" * (pad_to - len(data)))
    return path_to_file_url(path)


def test_ref_image_pre_check_uses_the_layer_image_cap(tmp_path):
    url = _padded_image(tmp_path / "ref.png", mode="RGB", fmt="PNG")
    check_request_urls(AgentInput(text="t", ref_image_url=url, layer_urls=[url]), allow_file_urls=True)


@pytest.mark.parametrize("mode, fmt, mime", [("RGBA", "PNG", "image/png"), ("RGB", "JPEG", "image/jpeg"),
                                             ("RGB", "PNG", "image/jpeg")])
def test_local_image_over_the_inline_cap_is_downscaled(tmp_path, mode, fmt, mime):
    url = _padded_image(tmp_path / f"big.{fmt.lower()}", mode=mode, fmt=fmt)
    uri = LLMClient(AgentConfig())._image_url_to_data_uri(url)
    assert uri.startswith(f"data:{mime};base64,")
    raw = base64.b64decode(uri.split(",", 1)[1])
    assert len(raw) <= INLINE_CAP
    with Image.open(io.BytesIO(raw)) as image:
        assert image.size == (2048, 683)
        assert ("A" in image.getbands()) is (mode == "RGBA")


def test_large_local_image_reaches_the_vision_model(monkeypatch, tmp_path):
    url = _padded_image(tmp_path / "layer.png", mode="RGBA", fmt="PNG")
    sent = []
    client = _client()
    monkeypatch.setattr(client, "_post_stream_and_extract_text",
                        lambda url_, headers, payload, **kw: sent.append(payload) or "a green square")
    assert client.generate_text("S", "U", mode_hint=MODE, task="general", image_url=url) == "a green square"
    image = sent[0]["messages"][1]["content"][1]["image_url"]["url"]
    assert image.startswith("data:image/png;base64,")


def test_large_local_image_that_cannot_be_decoded_keeps_the_existing_error(tmp_path):
    url = _padded_image(tmp_path / "broken.png", mode="RGB", fmt="PNG", corrupt=True)
    with pytest.raises(LLMNetworkError, match="reading local image failed"):
        LLMClient(AgentConfig())._image_url_to_data_uri(url)


def test_small_local_image_is_inlined_unchanged(tmp_path):
    path = tmp_path / "small.png"
    path.write_bytes(_png())
    uri = LLMClient(AgentConfig())._image_url_to_data_uri(path_to_file_url(path))
    assert uri == "data:image/png;base64," + base64.b64encode(_png()).decode()


# --- 5. empty or filtered answers are not key failures -------------------------------------

@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("kind, error", [("empty", LLMSchemaError), ("filtered", ValueError)])
def test_answer_problems_propagate_without_rotation_or_fallback(monkeypatch, stream, kind, error):
    calls = _session(monkeypatch, [lambda: _answer(kind, stream)])
    client = _client(stream=stream, tokens=("test-key-0001", "test-key-0002"), models=[MODEL, FALLBACK])
    with pytest.raises(error) as caught:
        client.generate_dsl("S", "U", mode_hint=MODE)
    assert not isinstance(caught.value, LLMNetworkError)
    assert len(calls) == 1   # no second key, no fallback model
    assert calls[0]["headers"]["Authorization"] == "Bearer test-key-0001"
    assert calls[0]["json"]["model"] == MODEL
    code = describe_failure(caught.value)["error_code"]
    assert code != "MODEL_GATEWAY_UNAVAILABLE"
    if error is LLMSchemaError:
        assert code == "MODEL_OUTPUT_INVALID"


@pytest.mark.parametrize("stream", [True, False])
def test_keys_still_rotate_on_network_failures(monkeypatch, stream):
    calls = _session(monkeypatch, [_ErrorResponse(503, {"error": {"code": 503}}), _answer("ok", stream)])
    client = _client(stream=stream, tokens=("test-key-0001", "test-key-0002"))
    assert client.generate_dsl("S", "U", mode_hint=MODE) == {"meta": {}, "layers": []}
    assert [c["headers"]["Authorization"] for c in calls] == ["Bearer test-key-0001", "Bearer test-key-0002"]


def test_non_stream_call_uses_the_pooled_session_and_closes_the_response(monkeypatch):
    response = _answer("ok", stream=False)
    calls = _session(monkeypatch, [response])
    monkeypatch.setattr("kiwibeat.llm.client.requests.post",
                        lambda *a, **k: pytest.fail("not the pooled session"))
    client = LLMClient(AgentConfig())
    text = client._post_and_extract_text(URL, {}, {}, provider_name="test", model=MODEL,
                                         deadline_monotonic=time.monotonic() + 60)
    assert text == DSL_TEXT
    assert calls[0]["stream"] is True and response.closed


# --- follow-ups found while fixing Bug 5 ------------------------------------------

def test_empty_chat_envelope_is_an_empty_answer_not_the_answer():
    from kiwibeat.llm.parsing import find_model_text

    envelope = {"id": "x", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""},
                                        "finish_reason": "stop"}]}
    assert find_model_text(json.dumps(envelope)) == ""
    # A reasoning field is not the answer either.
    envelope["choices"][0]["message"]["reasoning_content"] = "thinking about a long plan"
    assert find_model_text(json.dumps(envelope)) == ""
    # A model answer that is itself JSON (no chat envelope) is returned unchanged.
    answer = json.dumps({"meta": {"name": "demo"}, "layers": []})
    assert find_model_text(answer) == answer
    assert find_model_text(json.dumps({"choices": [{"message": {"content": answer}}]})) == answer


def test_content_filter_has_its_own_error_code():
    from kiwibeat.core.error_codes import describe_failure
    from kiwibeat.llm.parsing import raise_if_content_filter

    with pytest.raises(ValueError) as caught:
        raise_if_content_filter({"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]})
    assert type(caught.value) is ValueError  # the class name is public behaviour
    described = describe_failure(caught.value)
    assert described["error_code"] == "MODEL_CONTENT_FILTERED"
    assert described["retryable"] is False
    assert describe_failure(ValueError("something else"))["error_code"] == "INTERNAL_ERROR"
