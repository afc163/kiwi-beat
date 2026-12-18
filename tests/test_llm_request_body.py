"""The generic client's request: body fields, extra bodies, images, keys,
request ids and secret redaction. No body field depends on a model name."""
from __future__ import annotations

import base64
import io
import json

import pytest
from PIL import Image

from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.core.errors import LLMAuthError, LLMNetworkError
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.core.types import PipelineName
from kiwibeat.llm.client import LLMClient

URL = "https://llm.example/v1/chat/completions"
MODE = PipelineName.WITH_LAYER_URLS


def _provider(**fields):
    fields.setdefault("models", ["model-a", "model-v", "model-w"])
    fields.setdefault("tokens", ["test-key-1"])
    return LLMProviderConfig(name="test", url=URL, **fields)


def _capture(monkeypatch, client, answer="OK"):
    """Stub both transports; return the list of (url, headers, payload)."""
    sent = []

    def fake_post(url, headers, payload, *, provider_name, model, **kwargs):
        sent.append((url, dict(headers), json.loads(json.dumps(payload))))
        return answer

    monkeypatch.setattr(client, "_post_and_extract_text", fake_post)
    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)
    return sent


def _client(provider=None, **config):
    config.setdefault("default_animator_model", "model-a")
    return LLMClient(AgentConfig(llm_providers=[provider or _provider()], **config))


def _png_bytes(size=(3, 2)):
    buffer = io.BytesIO()
    Image.new("RGBA", size, (0, 128, 255, 255)).save(buffer, format="PNG")
    return buffer.getvalue()


# --- token limit ----------------------------------------------------------------

def test_no_token_limit_by_default_even_for_the_summary_call(monkeypatch):
    client = _client()
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    client.generate_text("S", "U", mode_hint=MODE, task="general", max_tokens=1024)
    for _, _, payload in sent:
        assert "max_tokens" not in payload and "max_completion_tokens" not in payload
    assert client.last_call_meta["max_tokens"] is None


@pytest.mark.parametrize("field", ["max_tokens", "max_completion_tokens"])
def test_configured_token_limit_field(monkeypatch, field):
    client = _client(_provider(token_limit_field=field), max_tokens=4096)
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    client.generate_text("S", "U", mode_hint=MODE, task="general", max_tokens=1024)
    assert [payload[field] for _, _, payload in sent] == [4096, 1024]
    other = {"max_tokens", "max_completion_tokens"} - {field}
    assert not any(other & set(payload) for _, _, payload in sent)


def test_max_tokens_env_alone_sends_max_tokens(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "test-key-1")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    monkeypatch.setenv("KIWIBEAT_MAX_TOKENS", "8000")
    client = LLMClient(load_config())
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert sent[0][2]["max_tokens"] == 8000 and "max_completion_tokens" not in sent[0][2]


# --- extra body, streaming options, message shape ---------------------------------

def test_extra_body_is_merged_last_and_overrides_built_fields(monkeypatch):
    client = _client(_provider(extra_body={"reasoning_effort": "low", "stream": False, "temperature": 0.2}))
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    payload = sent[0][2]
    assert payload["reasoning_effort"] == "low" and payload["temperature"] == 0.2
    assert payload["stream"] is False   # an extra_body key overrides a built field
    assert list(payload)[:3] == ["model", "stream", "messages"]


@pytest.mark.parametrize("vision_extra, expected_general", [
    (None, {"reasoning_effort": "high"}),   # None: the general call uses extra_body too
    ({}, {}),                               # {}: send nothing extra
    ({"reasoning_effort": "none"}, {"reasoning_effort": "none"}),
])
def test_vision_extra_body_only_for_general_calls(monkeypatch, vision_extra, expected_general):
    client = _client(_provider(extra_body={"reasoning_effort": "high"}, vision_extra_body=vision_extra))
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    client.generate_text("S", "U", mode_hint=MODE, task="general")
    animator, general = sent[0][2], sent[1][2]
    assert animator["reasoning_effort"] == "high"
    assert {k: general[k] for k in ("reasoning_effort",) if k in general} == expected_general


@pytest.mark.parametrize("stream, stream_usage, expected", [
    (True, True, {"include_usage": True}), (True, False, None), (False, True, None), (False, False, None),
])
def test_stream_options_only_when_streaming_with_usage(monkeypatch, stream, stream_usage, expected):
    client = _client(_provider(stream=stream, stream_usage=stream_usage))
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert sent[0][2].get("stream_options") == expected
    assert sent[0][2]["stream"] is stream


def test_plain_strings_or_content_blocks(monkeypatch):
    client = _client(_provider(content_blocks=False))
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert sent[0][2]["messages"] == [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]
    client = _client(_provider(content_blocks=True))
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert sent[0][2]["messages"] == [
        {"role": "system", "content": [{"type": "text", "text": "S"}]},
        {"role": "user", "content": [{"type": "text", "text": "U"}]},
    ]


def test_identical_bodies_whatever_the_model_name(monkeypatch):
    names = ["gpt-x", "gemini-x", "qwen-x", "o3"]
    client = _client(_provider(models=names, extra_body={"temperature": 0}), default_animator_model="gpt-x")
    sent = _capture(monkeypatch, client)
    for name in names:
        client.generate_text("S", "U", mode_hint=MODE, task="animator", model_name=name)
    bodies = [{k: v for k, v in payload.items() if k != "model"} for _, _, payload in sent]
    assert all(body == bodies[0] for body in bodies)
    assert [payload["model"] for _, _, payload in sent] == names
    assert all(headers == sent[0][1] for _, headers, _ in sent)


# --- general-task models ------------------------------------------------------------

def test_general_task_uses_the_vision_model_then_its_fallback(monkeypatch):
    client = _client(default_general_model="model-v", fallback_general_model="model-w")
    models = []

    def fake_post(url, headers, payload, *, provider_name, model, **kwargs):
        models.append(model)
        if model == "model-v":
            client.last_call_meta["http_status"] = 503
            raise LLMNetworkError("HTTP 503")
        return "OK"

    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)
    assert client.generate_text("S", "U", mode_hint=MODE, task="general") == "OK"
    assert models[0] == "model-v" and models[-1] == "model-w"
    assert client.last_call_meta["fallback_from"]["model"] == "model-v"


def test_general_task_without_a_vision_model_uses_the_animator_model(monkeypatch):
    client = _client()
    sent = _capture(monkeypatch, client)
    client.generate_text("S", "U", mode_hint=MODE, task="general")
    assert sent[0][2]["model"] == "model-a" and client.last_call_meta["task"] == "general"


# --- keys ---------------------------------------------------------------------------

class _Status:
    def __init__(self, status):
        self.status_code = status
        self.headers = {"Content-Type": "application/json"}

    def iter_content(self, chunk_size):
        yield json.dumps({"error": {"code": self.status_code}}).encode()

    def close(self):
        pass


class _OK:
    status_code = 200
    headers = {"Content-Type": "text/event-stream", "X-Request-ID": "req-1"}

    def iter_lines(self, decode_unicode=False):
        chunk = {"choices": [{"delta": {"content": '{"meta": {}, "layers": []}'}, "finish_reason": "stop"}]}
        return iter([f"data:{json.dumps(chunk)}".encode(), b"data:[DONE]"])

    def close(self):
        pass


def _session(monkeypatch, respond):
    seen = []

    class Session:
        def post(self, url, **kwargs):
            seen.append(kwargs)
            return respond(kwargs)

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    return seen


def test_key_rotation_after_401(monkeypatch):
    seen = _session(monkeypatch, lambda kw: _Status(401) if kw["headers"]["Authorization"] == "Bearer k1"
                    else _OK())
    client = _client(_provider(tokens=["k1", "k2"]))
    assert client.generate_dsl("S", "U", mode_hint=MODE) == {"meta": {}, "layers": []}
    assert [kw["headers"]["Authorization"] for kw in seen] == ["Bearer k1", "Bearer k2"]


@pytest.mark.parametrize("statuses", [(401, 401), (401, 403), (403, 403)])
def test_all_keys_refused_is_an_auth_error_with_its_status(monkeypatch, statuses):
    remaining = list(statuses)
    _session(monkeypatch, lambda kw: _Status(remaining.pop(0)))
    client = _client(_provider(tokens=["k1", "k2"]))
    with pytest.raises(LLMAuthError) as caught:
        client.generate_dsl("S", "U", mode_hint=MODE)
    assert caught.value.http_status == statuses[-1]


# --- request id -----------------------------------------------------------------------

@pytest.mark.parametrize("headers, expected", [
    ({"X-Request-ID": "req-123"}, "req-123"),
    ({"x-request-id": "  req-abc  "}, "req-abc"),
    ({"X-Request-Id": "a" * 129}, None),           # longer than 128 characters
    ({"X-Request-Id": "bad\x01value"}, None),       # not printable ASCII
    ({"X-Request-Id": "trace-k1-secret-key-1"}, None),   # carries a provider token
    ({"Other": "x"}, None),
])
def test_request_id_header(monkeypatch, headers, expected):
    class Response(_OK):
        pass

    Response.headers = {"Content-Type": "text/event-stream", **headers}
    _session(monkeypatch, lambda kw: Response())
    client = _client(_provider(tokens=["k1-secret-key-1"]))
    client.generate_dsl("S", "U", mode_hint=MODE)
    assert client.last_call_meta.get("trace_id") == expected


def test_request_id_header_name_is_configurable(monkeypatch):
    class Response(_OK):
        headers = {"Content-Type": "text/event-stream", "X-Request-ID": "ignored", "TRACE-ID": "t-9"}

    _session(monkeypatch, lambda kw: Response())
    client = _client(_provider(request_id_header="trace-id"))
    client.generate_dsl("S", "U", mode_hint=MODE)
    assert client.last_call_meta["trace_id"] == "t-9"


# --- redaction --------------------------------------------------------------------------

def test_key_in_custom_headers_is_redacted_in_diagnostics(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "bearer-key-123")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    monkeypatch.setenv("KIWIBEAT_LLM_HEADERS", '{"api-key": "header-key-456", "X-Custom-Token": "custom-789"}')

    class Echo(_Status):
        def __init__(self):
            super().__init__(429)
            self.headers = {"Content-Type": "application/json", "X-Request-ID": "header-key-456",
                            "Retry-After": "1"}

        def iter_content(self, chunk_size):
            yield json.dumps({"error": {"code": "bearer-key-123", "status": "custom-789",
                                        "requestId": "header-key-456"}}).encode()

    seen = _session(monkeypatch, lambda kw: Echo())
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", lambda seconds: None)
    client = LLMClient(load_config())
    with pytest.raises(LLMNetworkError):
        client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert seen[0]["headers"]["api-key"] == "header-key-456"
    text = json.dumps(client.last_call_meta)
    for secret in ("bearer-key-123", "header-key-456", "custom-789"):
        assert secret not in text
    assert "[REDACTED]" in text


def test_bearer_prefix_is_stripped_case_insensitively():
    client = _client()
    secrets = client._secret_values({"AUTHORIZATION": "bearer abc-secret", "Cookie": "a=cookie-b1; c=d2"},
                                    {"token": "token-t1"})
    assert {"bearer abc-secret", "abc-secret", "cookie-b1", "token-t1"} <= set(secrets)
    assert "d2" not in secrets   # shorter than 8 characters: never a secret


# --- images ---------------------------------------------------------------------------------

def _image_payload(sent):
    content = sent[0][2]["messages"][1]["content"]
    return [block["image_url"]["url"] for block in content if block.get("type") == "image_url"]


def test_inline_mode_downloads_http_images(monkeypatch):
    client = _client(_provider(image_mode="inline"))
    sent = _capture(monkeypatch, client)
    monkeypatch.setattr(client, "_image_url_to_data_uri", lambda url, **kw: "data:image/png;base64,AAAA")
    client.generate_text("S", "U", mode_hint=MODE, task="general", image_url="https://img.example/a.png")
    assert _image_payload(sent) == ["data:image/png;base64,AAAA"]


def test_url_mode_sends_http_images_as_they_are(monkeypatch, tmp_path):
    client = _client(_provider(image_mode="url"))
    sent = _capture(monkeypatch, client)
    path = tmp_path / "layer.png"
    path.write_bytes(_png_bytes())
    data_url = "data:image/gif;base64,R0lGOD"
    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("no download in url mode"))
    client.generate_text("S", "U", mode_hint=MODE, task="general",
                         image_urls=["https://img.example/a.png", data_url, path_to_file_url(path)])
    urls = _image_payload(sent)
    assert urls[:2] == ["https://img.example/a.png", data_url]
    # file:// is always inlined, with the sniffed MIME type
    assert urls[2] == "data:image/png;base64," + base64.b64encode(_png_bytes()).decode()


def test_file_image_is_inlined_with_the_sniffed_mime(monkeypatch, tmp_path):
    path = tmp_path / "photo.png"   # the name lies: the bytes are JPEG
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2), (1, 2, 3)).save(buffer, format="JPEG")
    path.write_bytes(buffer.getvalue())
    client = _client()
    assert client._image_url_to_data_uri(path_to_file_url(path)).startswith("data:image/jpeg;base64,")


def test_file_image_refused_when_file_urls_are_off(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(_png_bytes())
    client = _client(allow_file_urls=False)
    with pytest.raises(LLMNetworkError, match="not allowed"):
        client._image_url_to_data_uri(path_to_file_url(path))


def test_file_image_that_is_not_an_image(tmp_path):
    path = tmp_path / "a.png"
    path.write_text("not an image")
    with pytest.raises(LLMNetworkError, match="reading local image failed"):
        _client()._image_url_to_data_uri(path_to_file_url(path))
