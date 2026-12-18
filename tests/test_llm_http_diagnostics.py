import json

import pytest
import requests

from kiwibeat.config import AgentConfig, LLMProviderConfig
from kiwibeat.core.errors import LLMAuthError, LLMNetworkError
from kiwibeat.llm.client import LLMClient
from kiwibeat.llm.http_diagnostics import collect_http_error
from kiwibeat.core.types import PipelineName


class Response:
    def __init__(self, status=403, body=None, headers=None):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        self.headers = headers or {"Content-Type": "application/json"}
        self.closed = False

    def iter_content(self, chunk_size):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    def close(self):
        self.closed = True


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("status", [401, 403, 429, 500])
def test_failed_http_preserves_diagnostics_without_raw_body(monkeypatch, stream, status):
    body = {
        "traceId": "gateway-trace-123", "requestId": None,
        "error": [{"error": {"code": status, "status": "RESOURCE_EXHAUSTED",
            "message": "secret prompt and Bearer actual-secret",
            "details": [{"reason": "RATE_LIMIT_EXCEEDED", "domain": "googleapis.com",
                         "metadata": {"quota_metric": "tokens_per_minute", "quota_limit_value": "1000",
                                      "consumer": "private-project", "authorization": "actual-secret"}}]}}],
    }
    response = Response(status, body, {"Content-Type": "application/json", "X-Request-ID": "gateway-456",
                                       "Retry-After": "30", "Set-Cookie": "secret-cookie"})
    monkeypatch.setattr("kiwibeat.llm.client.requests.post", lambda *a, **kw: response)
    class Session:
        def post(self, *a, **kw):
            return response
    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    client = LLMClient(AgentConfig())
    method = client._post_stream_and_extract_text if stream else client._post_and_extract_text
    error_type = LLMAuthError if status in (401, 403) else LLMNetworkError
    with pytest.raises(error_type) as caught:
        method("https://example.test", {"Authorization": "Bearer actual-secret"}, {},
               provider_name="test", model="model-a")
    diagnostics = client.last_call_meta["http_error"]
    assert diagnostics["headers"] == {"x-request-id": "gateway-456", "retry-after": "30"}
    assert {"code": status, "status": "RESOURCE_EXHAUSTED"} in diagnostics["records"]
    assert {"traceId": "gateway-trace-123"} in diagnostics["records"]
    assert any(r.get("reason") == "RATE_LIMIT_EXCEEDED" for r in diagnostics["records"])
    assert any(r.get("quota_metric") == "tokens_per_minute" for r in diagnostics["records"])
    serialized = json.dumps(client.last_call_meta) + str(caught.value)
    for private in ["actual-secret", "secret prompt", "secret-cookie", "private-project"]:
        assert private not in serialized
    assert response.closed and client.last_call_meta["elapsed_ms"] >= 0


def test_redacts_credentials_echoed_as_machine_fields():
    response = Response(body={"requestId": "my-secret", "error": {"code": "sk-abc123", "status": "DENIED"}},
                        headers={"X-Request-ID": "prefix-my-secret", "Retry-After": "Fri, 09 Oct 2026 12:00:00 GMT"})
    result = collect_http_error(response, secrets=["my-secret"])
    text = json.dumps(result)
    assert "my-secret" not in text and "sk-abc123" not in text
    assert "DENIED" in text and "[REDACTED]" in text
    assert result["headers"]["retry-after"] == "Fri, 09 Oct 2026 12:00:00 GMT"


@pytest.mark.parametrize("body", [b"<html>private gateway page</html>", b"{malformed", b""])
def test_non_json_body_is_not_logged(body):
    result = collect_http_error(Response(body=body))
    assert result["body_format"] == "non_json"
    assert "records" not in result
    assert "private gateway" not in json.dumps(result)


def test_oversized_body_stops_reading():
    response = Response(body=b"x" * 100000)
    result = collect_http_error(response)
    assert result["body_truncated"] is True
    assert result["body_bytes_sampled"] == 16385
    assert "records" not in result


def test_body_read_error_preserves_headers_and_auth_error(monkeypatch):
    response = Response(headers={"X-Request-ID": "req-123"})
    def broken(*a, **kw):
        raise requests.exceptions.ReadTimeout("secret diagnostics")
    response.iter_content = broken
    client = LLMClient(AgentConfig())
    with pytest.raises(LLMAuthError, match="HTTP 403"):
        client._raise_http_error(response, {}, {}, 0)
    assert client.last_call_meta["http_error"]["body_read_failed"] is True
    assert client.last_call_meta["http_error"]["headers"]["x-request-id"] == "req-123"
    assert response.closed


def test_retry_does_not_keep_previous_error_metadata():
    client = LLMClient(AgentConfig())
    client.last_call_meta.update(http_error={"records": [{"code": "OLD"}]}, http_status=503, model="keep")
    client._reset_response_metadata_for_retry()
    assert "http_error" not in client.last_call_meta
    assert client.last_call_meta["model"] == "keep"


class StreamResponse:
    """Minimal successful SSE response carrying one JSON DSL answer."""

    status_code = 200
    headers = {"Content-Type": "text/event-stream"}

    def __init__(self, text='{"meta": {}, "layers": []}', finish_reason="stop"):
        chunk = {"choices": [{"delta": {"content": text}, "finish_reason": finish_reason}]}
        self.lines = [f"data:{json.dumps(chunk)}".encode(), b"data:[DONE]"]

    def iter_lines(self, decode_unicode=False):
        return iter(self.lines)

    def close(self):
        pass


def _stream_client(monkeypatch, responses, **config):
    calls = []
    class Session:
        def post(self, *a, **kw):
            calls.append(kw)
            item = responses[min(len(calls), len(responses)) - 1]
            if isinstance(item, Exception):
                raise item
            return item
    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    provider = LLMProviderConfig(name="test", url="https://example.test", models=["model-test"],
                                 tokens=["actual-secret"], stream=True, initial_network_retries=1)
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model="model-test", **config))
    return client, calls


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", recorded.append)
    return recorded


def _rate_limited(headers=None):
    return Response(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}},
                    {"Content-Type": "application/json", **(headers or {})})


@pytest.mark.parametrize("method", ["generate_text", "generate_dsl"])
def test_non_rate_limit_4xx_is_not_retried(monkeypatch, sleeps, method):
    client, calls = _stream_client(monkeypatch, [Response(403, {"error": {"code": 403}})])
    with pytest.raises(LLMAuthError):
        getattr(client, method)("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS, task="animator")
    assert len(calls) == 1 and sleeps == []
    assert client.last_call_meta["http_error"]["records"] == [{"code": 403}]


def test_generate_text_does_not_retry_rate_limit(monkeypatch, sleeps):
    client, calls = _stream_client(monkeypatch, [_rate_limited(), StreamResponse()])
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_text("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS, task="animator")
    assert len(calls) == 1 and sleeps == []
    assert client.last_call_meta["http_error"]["records"] == [{"code": 429, "status": "RESOURCE_EXHAUSTED"}]
    assert client.last_call_meta["rate_limit_retries"] == 0


def test_generate_dsl_waits_and_retries_rate_limit(monkeypatch, sleeps, caplog):
    monkeypatch.setattr("kiwibeat.llm.client.random.uniform", lambda lo, hi: 1.0)
    client, calls = _stream_client(monkeypatch, [_rate_limited(), StreamResponse()])
    with caplog.at_level("WARNING", logger="kiwibeat.llm.client"):
        dsl = client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert dsl == {"meta": {}, "layers": []}
    assert len(calls) == 2 and sleeps == [5.0]
    meta = client.last_call_meta
    assert meta["call_count"] == 2 and meta["rate_limit_retries"] == 1 and meta["retry_count"] == 0
    assert "http_error" not in meta and meta["http_status"] == 200
    assert any("[LLM retry] 429" in r.getMessage() and "waiting 5.0s" in r.getMessage() for r in caplog.records)


def test_rate_limit_wait_has_bounded_jitter(monkeypatch, sleeps):
    client, _ = _stream_client(monkeypatch, [_rate_limited(), StreamResponse()])
    client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert 4.0 <= sleeps[0] <= 6.0


@pytest.mark.parametrize("retry_after,expected", [("12", 12.0), ("100", 30.0), ("0", 0.0)])
def test_rate_limit_honours_retry_after_with_cap(monkeypatch, sleeps, retry_after, expected):
    monkeypatch.setattr("kiwibeat.llm.client.random.uniform", lambda lo, hi: hi)
    client, calls = _stream_client(monkeypatch, [_rate_limited({"Retry-After": retry_after}), StreamResponse()])
    client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    # Jitter never pushes the wait past llm_rate_limit_max_wait_seconds.
    assert len(calls) == 2 and sleeps == [pytest.approx(min(expected * 1.2, 30.0))]


def test_rate_limit_honours_http_date_retry_after(monkeypatch, sleeps):
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    monkeypatch.setattr("kiwibeat.llm.client.random.uniform", lambda lo, hi: 1.0)
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True)
    client, _ = _stream_client(monkeypatch, [_rate_limited({"Retry-After": when}), StreamResponse()])
    client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert 17.0 <= sleeps[0] <= 20.0


def test_rate_limit_budget_exhausted_preserves_error(monkeypatch, sleeps):
    from kiwibeat.core.error_codes import describe_failure
    monkeypatch.setattr("kiwibeat.llm.client.random.uniform", lambda lo, hi: 1.0)
    client, calls = _stream_client(monkeypatch, [_rate_limited()])
    with pytest.raises(LLMNetworkError, match="HTTP 429") as caught:
        client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert len(calls) == 3 and sleeps == [5.0, 15.0]
    assert describe_failure(caught.value)["error_code"] == "MODEL_RATE_LIMITED"
    meta = client.last_call_meta
    assert meta["http_status"] == 429 and meta["rate_limit_retries"] == 2 and meta["call_count"] == 3
    assert meta["http_error"]["records"] == [{"code": 429, "status": "RESOURCE_EXHAUSTED"}]


def test_rate_limit_retries_respect_call_cap(monkeypatch, sleeps):
    # Network retry (before first data) + one 429 already use the cap of 2.
    client, calls = _stream_client(
        monkeypatch, [LLMNetworkError("SSL EOF"), _rate_limited(), StreamResponse()],
        llm_max_calls_per_request=2,
    )
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert len(calls) == 2 and sleeps == []
    assert client.last_call_meta["call_count"] == 2
    assert client.last_call_meta["retry_count"] == 1
    assert client.last_call_meta["retry_skipped"] == "call_cap"


def test_rate_limit_retry_skipped_past_deadline(monkeypatch, sleeps, deadline_passes_after_first_post):
    deadline, wrap_sessions, _ = deadline_passes_after_first_post
    client, calls = _stream_client(monkeypatch, [_rate_limited(), StreamResponse()])
    wrap_sessions()
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=deadline)
    assert len(calls) == 1 and sleeps == []
    assert client.last_call_meta["retry_skipped"] == "deadline"


def test_rate_limit_retry_skipped_when_wait_would_pass_deadline(monkeypatch, sleeps):
    import time
    monkeypatch.setattr("kiwibeat.llm.client.random.uniform", lambda lo, hi: 1.0)
    client, calls = _stream_client(monkeypatch, [_rate_limited({"Retry-After": "20"}), StreamResponse()])
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("test", "test", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=time.monotonic() + 10)
    assert len(calls) == 1 and sleeps == []
