"""Generic resilience of the OpenAI-compatible client: streaming, network
retries, truncation recovery, 429 backoff, call cap, the animator fallback
chain and the sticky fallback."""
from __future__ import annotations

import json

import pytest

from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.core.errors import LLMAuthError, LLMNetworkError, LLMSchemaError
from kiwibeat.llm.client import LLMClient
from kiwibeat.core.types import PipelineName


MODEL = "model-a"
URL = "https://llm.example/v1/chat/completions"


def test_stream_decodes_utf8_content(monkeypatch):
    chunk = {
        "choices": [
            {"delta": {"content": "图片内容识别正常"}, "finish_reason": "stop"}
        ],
        "usage": {
            "completion_tokens": 5,
            "total_tokens": 20,
            "completion_tokens_details": {"reasoning_tokens": 7},
        },
    }
    lines = [
        f"data:{json.dumps(chunk, ensure_ascii=False)}".encode("utf-8"),
        b"data:[DONE]",
    ]

    class FakeResponse:
        status_code = 200
        headers = {"Content-Type": "text/event-stream; charset=utf-8"}

        def raise_for_status(self):
            return None

        def iter_lines(self, decode_unicode=False):
            assert decode_unicode is False
            return iter(lines)

        def close(self):
            return None

    class FakeSession:
        def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    client = LLMClient(AgentConfig(connect_timeout=1, read_timeout=1))
    client.last_call_meta = {}

    result = client._post_stream_and_extract_text(
        URL,
        {"Authorization": "Bearer secret"},
        {"stream": True},
        provider_name="test",
        model=MODEL,
    )

    assert result == "图片内容识别正常"
    assert client.last_call_meta["finish_reason"] == "stop"
    assert client.last_call_meta["done_received"] is True
    assert client.last_call_meta["undecodable_data_lines"] == 0
    assert client.last_call_meta["first_data_ms"] is not None
    assert client.last_call_meta["first_content_ms"] is not None
    assert client.last_call_meta["usage"] == {
        "completion_tokens": 5,
        "total_tokens": 20,
        "reasoning_tokens": 7,
    }


@pytest.mark.parametrize("status", [401, 403])
def test_auth_failures_remain_auth_errors(monkeypatch, status):
    provider = LLMProviderConfig(
        name="test",
        url=URL,
        models=[MODEL],
        tokens=["expired-key"],
        stream=True,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider]))

    monkeypatch.setattr(
        client,
        "_post_stream_and_extract_text",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            LLMAuthError(f"LLM authentication failed: HTTP {status}")
        ),
    )

    with pytest.raises(LLMAuthError):
        client._generate_raw_text(
            provider,
            MODEL,
            "SYSTEM",
            "USER",
            max_tokens=64,
            image_urls=[],
        )


def test_network_error_retried_once_before_first_sse_data(monkeypatch):
    provider = LLMProviderConfig(
        name="test",
        url=URL,
        models=[MODEL],
        tokens=["direct-key"],
        stream=True,
        initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider]))
    calls = 0

    def fake_post(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise LLMNetworkError("SSL EOF before response")
        return "OK"

    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)

    result = client._generate_raw_text(
        provider,
        MODEL,
        "SYSTEM",
        "USER",
        max_tokens=64,
        image_urls=[],
    )

    assert result == "OK"
    assert calls == 2
    assert client.last_call_meta["provider_attempt"] == 2
    assert client.last_call_meta["retry_count"] == 1


def test_no_network_retry_after_first_sse_data(monkeypatch):
    provider = LLMProviderConfig(
        name="test",
        url=URL,
        models=[MODEL],
        tokens=["direct-key"],
        stream=True,
        initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider]))
    calls = 0

    def fake_post(*args, **kwargs):
        nonlocal calls
        calls += 1
        client.last_call_meta["first_data_ms"] = 12.5
        raise LLMNetworkError("stream closed after output started")

    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)

    with pytest.raises(LLMNetworkError):
        client._generate_raw_text(
            provider,
            MODEL,
            "SYSTEM",
            "USER",
            max_tokens=64,
            image_urls=[],
        )

    assert calls == 1


def test_no_network_retry_on_non_auth_4xx(monkeypatch):
    provider = LLMProviderConfig(
        name="test",
        url=URL,
        models=[MODEL],
        tokens=["direct-key"],
        stream=True,
        initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider]))
    calls = 0

    def fake_post(*args, **kwargs):
        nonlocal calls
        calls += 1
        client.last_call_meta["http_status"] = 400
        raise LLMNetworkError("HTTP 400")

    monkeypatch.setattr(client, "_post_stream_and_extract_text", fake_post)

    with pytest.raises(LLMNetworkError):
        client._generate_raw_text(
            provider,
            MODEL,
            "SYSTEM",
            "USER",
            max_tokens=64,
            image_urls=[],
        )

    assert calls == 1


class _SSEResponse:
    status_code = 200
    headers = {"Content-Type": "text/event-stream"}

    def __init__(self, text, finish_reason):
        delta = {"choices": [{"delta": {"content": text}}]}
        lines = [f"data:{json.dumps(delta)}".encode()]
        if finish_reason is not None:
            stop = {"choices": [{"delta": {}, "finish_reason": finish_reason}]}
            lines += [f"data:{json.dumps(stop)}".encode(), b"data:[DONE]"]
        # finish_reason None: the stream just ends (the cut-stream signature).
        self.lines = lines

    def iter_lines(self, decode_unicode=False):
        return iter(self.lines)

    def close(self):
        return None


_CUT = '{"meta": {"name": "x"}, "layers": [{"id": "a"'
_FULL = '{"meta": {"name": "x"}, "layers": []}'


def _streaming_client(monkeypatch, answers, **config):
    calls = []

    class FakeSession:
        def post(self, *args, **kwargs):
            calls.append(kwargs)
            return _SSEResponse(*answers[min(len(calls), len(answers)) - 1])

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    provider = LLMProviderConfig(
        name="test",
        url=URL,
        models=[MODEL],
        tokens=["direct-key"],
        stream=True,
        initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL, **config))
    return client, calls


def test_cut_stream_is_retried_once(monkeypatch, caplog):
    client, calls = _streaming_client(monkeypatch, [(_CUT, None), (_FULL, "stop")])
    with caplog.at_level("WARNING", logger="kiwibeat.llm.client"):
        dsl = client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert dsl == {"meta": {"name": "x"}, "layers": []}
    assert len(calls) == 2
    assert calls[0]["json"] == calls[1]["json"]   # the same request again
    meta = client.last_call_meta
    assert meta["call_count"] == 2 and meta["truncation_retries"] == 1
    assert meta["finish_reason"] == "stop" and meta["parse_ok"] is True
    assert meta["truncation_retry_from"]["model_output_chars"] == len(_CUT)
    assert any("[LLM retry] truncated stream, retrying once" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("finish_reason", ["length", "max_tokens"])
def test_token_limit_truncation_is_not_retried(monkeypatch, finish_reason):
    client, calls = _streaming_client(monkeypatch, [(_CUT, finish_reason), (_FULL, "stop")])
    with pytest.raises(LLMSchemaError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value.truncated is True
    assert len(calls) == 1
    assert client.last_call_meta["truncation_retries"] == 0


def test_second_cut_stream_raises_truncated(monkeypatch):
    from kiwibeat.core.error_codes import describe_failure

    client, calls = _streaming_client(monkeypatch, [(_CUT, None)])
    with pytest.raises(LLMSchemaError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value.truncated is True
    assert describe_failure(caught.value)["error_code"] == "MODEL_OUTPUT_TRUNCATED"
    assert len(calls) == 2
    assert client.last_call_meta["truncation_retries"] == 1
    assert client.last_call_meta["call_count"] == 2


def test_generate_text_does_not_parse_or_retry_cut_stream(monkeypatch):
    client, calls = _streaming_client(monkeypatch, [(_CUT, None), (_FULL, "stop")])
    assert client.generate_text("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS) == _CUT
    assert len(calls) == 1


def test_truncation_retry_respects_call_cap(monkeypatch):
    client, calls = _streaming_client(
        monkeypatch, [(_CUT, None), (_FULL, "stop")], llm_max_calls_per_request=1,
    )
    with pytest.raises(LLMSchemaError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value.truncated is True
    assert len(calls) == 1
    assert client.last_call_meta["retry_skipped"] == "call_cap"


def test_truncation_retry_skipped_past_deadline(monkeypatch, client_clock):
    deadline, expire = client_clock
    client, calls = _streaming_client(monkeypatch, [(_CUT, None), (_FULL, "stop")])
    parse = client._parse_model_json

    def parse_then_expire(text):
        expire()  # the cut stream was read in time; the retry would start late
        return parse(text)

    monkeypatch.setattr(client, "_parse_model_json", parse_then_expire)
    with pytest.raises(LLMSchemaError) as caught:
        client.generate_dsl(
            "SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
            deadline_monotonic=deadline,
        )
    assert caught.value.truncated is True
    assert len(calls) == 1
    assert client.last_call_meta["retry_skipped"] == "deadline"


def test_truncation_retry_can_be_disabled(monkeypatch):
    client, calls = _streaming_client(
        monkeypatch, [(_CUT, None), (_FULL, "stop")], llm_truncation_retries=0,
    )
    with pytest.raises(LLMSchemaError):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert len(calls) == 1


def test_total_calls_never_exceed_cap(monkeypatch):
    # Network retry + 2x 429 fill an overall cap of 4; the cut stream on the
    # fourth call is not retried.
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", lambda seconds: None)
    responses = []

    class RateLimited:
        status_code = 429
        headers = {"Content-Type": "application/json"}

        def iter_content(self, chunk_size):
            yield b'{"error": {"code": 429}}'

        def close(self):
            return None

    class FakeSession:
        def post(self, *args, **kwargs):
            responses.append(kwargs)
            n = len(responses)
            if n == 1:
                raise ConnectionError("SSL EOF before response")
            if n in (2, 3):
                return RateLimited()
            return _SSEResponse(*([_CUT, None] if n == 4 else [_FULL, "stop"]))

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    provider = LLMProviderConfig(
        name="test", url=URL,
        models=[MODEL], tokens=["direct-key"], stream=True, initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL,
                                   llm_max_calls_per_request=4))
    with pytest.raises(LLMSchemaError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value.truncated is True
    assert len(responses) == 4
    meta = client.last_call_meta
    assert meta["call_count"] == 4 and meta["retry_count"] == 1
    assert meta["rate_limit_retries"] == 2 and meta["truncation_retries"] == 0
    assert meta["retry_skipped"] == "call_cap"


def test_rate_limit_config_env_overrides(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_RATE_LIMIT_RETRIES", "1")
    monkeypatch.setenv("KIWIBEAT_LLM_RATE_LIMIT_BACKOFF_SECONDS", "2, 8")
    monkeypatch.setenv("KIWIBEAT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS", "12")
    monkeypatch.setenv("KIWIBEAT_LLM_TRUNCATION_RETRIES", "0")
    monkeypatch.setenv("KIWIBEAT_LLM_MAX_CALLS_PER_REQUEST", "3")
    cfg = load_config()
    assert cfg.llm_rate_limit_retries == 1
    assert cfg.llm_rate_limit_backoff_seconds == (2.0, 8.0)
    assert cfg.llm_rate_limit_max_wait_seconds == 12.0
    assert cfg.llm_truncation_retries == 0
    assert cfg.llm_max_calls_per_request == 3

    monkeypatch.setenv("KIWIBEAT_LLM_RATE_LIMIT_BACKOFF_SECONDS", "5,abc")
    assert load_config().llm_rate_limit_backoff_seconds == (5.0, 15.0)
    for key in ("KIWIBEAT_LLM_RATE_LIMIT_RETRIES", "KIWIBEAT_LLM_RATE_LIMIT_BACKOFF_SECONDS",
                "KIWIBEAT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS", "KIWIBEAT_LLM_TRUNCATION_RETRIES",
                "KIWIBEAT_LLM_MAX_CALLS_PER_REQUEST"):
        monkeypatch.delenv(key)
    cfg = load_config()
    assert (cfg.llm_rate_limit_retries, cfg.llm_rate_limit_backoff_seconds,
            cfg.llm_rate_limit_max_wait_seconds, cfg.llm_truncation_retries,
            cfg.llm_max_calls_per_request) == (2, (5.0, 15.0), 30.0, 1, 8)


class _RateLimited:
    status_code = 429
    headers = {"Content-Type": "application/json"}

    def iter_content(self, chunk_size):
        yield b'{"error": {"code": 429}}'

    def close(self):
        return None


def test_call_cap_does_not_block_token_rotation(monkeypatch):
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", lambda seconds: None)
    auth = []

    class FakeSession:
        def post(self, *args, **kwargs):
            auth.append(kwargs["headers"]["Authorization"])
            return _RateLimited()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    provider = LLMProviderConfig(
        name="test", url=URL,
        models=[MODEL], tokens=["k1", "k2", "k3"], stream=True, initial_network_retries=1,
    )
    # Cap 3 is reached by token k1's two 429 retries; k2 and k3 are still tried.
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL,
                                   llm_max_calls_per_request=3))
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert auth == ["Bearer k1"] * 3 + ["Bearer k2", "Bearer k3"]
    assert client.last_call_meta["call_count"] == 5
    assert client.last_call_meta["rate_limit_retries"] == 2


def test_call_cap_does_not_block_fallback_model(monkeypatch):
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", lambda seconds: None)
    models = []

    class FakeSession:
        def post(self, *args, **kwargs):
            models.append(kwargs["json"]["model"])
            if kwargs["json"]["model"] == MODEL:
                return _RateLimited()
            return _SSEResponse(_FULL, "stop")

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    provider = LLMProviderConfig(
        name="test", url=URL,
        models=[MODEL, "model-fallback"], tokens=["k1"], stream=True, initial_network_retries=1,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL,
                                   fallback_animator_model="model-fallback",
                                   llm_max_calls_per_request=1))
    dsl = client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert dsl == {"meta": {"name": "x"}, "layers": []}
    # A model with a next fallback switches on its first 429 (no same-model
    # retry); the overall cap of 1 is full, but switching is not capped.
    assert models == [MODEL, "model-fallback"]
    assert client.last_call_meta["fallback_from"]["model"] == MODEL
    assert client.last_call_meta["fallback_from"]["http_status"] == 429
    assert client.last_call_meta["final_model"] == "model-fallback"
    assert client.last_call_meta["call_count"] == 2


def test_deadline_blocks_token_rotation(monkeypatch, deadline_passes_after_first_post):
    deadline, wrap_sessions, _ = deadline_passes_after_first_post
    auth = []

    class FakeSession:
        def post(self, *args, **kwargs):
            auth.append(kwargs["headers"]["Authorization"])
            return _RateLimited()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    wrap_sessions()
    provider = LLMProviderConfig(
        name="test", url=URL,
        models=[MODEL], tokens=["k1", "k2"], stream=True,
    )
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL))
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=deadline)
    assert auth == ["Bearer k1"]
    assert client.last_call_meta["retry_skipped"] == "deadline"


# ---------------------------------------------------------------------------
# Animator fallback chain
# ---------------------------------------------------------------------------

FALLBACK_A = "model-b"
FALLBACK_B = "model-c"
DIRECT_URL = URL


class _HTTPStatus(_RateLimited):
    def __init__(self, status):
        self.status_code = status

    def iter_content(self, chunk_size):
        yield json.dumps({"error": {"code": self.status_code}}).encode()


def _status(code):
    return lambda: _HTTPStatus(code)


def _ok():
    return _SSEResponse(_FULL, "stop")


def _direct_provider(models=(MODEL, FALLBACK_A, FALLBACK_B)):
    return LLMProviderConfig(
        name="test", url=DIRECT_URL, models=list(models), tokens=["direct-key"],
        stream=True, content_blocks=True, initial_network_retries=1,
    )


def _chain_client(monkeypatch, script, *, providers=None, fallbacks=(FALLBACK_A, FALLBACK_B), **config):
    """``script`` maps model -> response factories served in order (the last repeats)."""
    calls, waits, served = [], [], {}

    class FakeSession:
        def post(self, url, *args, **kwargs):
            payload = kwargs["json"]
            calls.append({"url": url, "model": payload["model"], "payload": payload})
            answers = script[payload["model"]]
            index = served.get(payload["model"], 0)
            served[payload["model"]] = index + 1
            return answers[min(index, len(answers) - 1)]()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", waits.append)
    client = LLMClient(AgentConfig(
        llm_providers=list(providers or [_direct_provider()]),
        default_animator_model=MODEL,
        fallback_animator_models=tuple(fallbacks),
        fallback_animator_model=fallbacks[0] if fallbacks else "",
        **config,
    ))
    return client, calls, waits


def _models(calls):
    return [call["model"] for call in calls]


def _spy_raw_errors(monkeypatch, client):
    raised = {}
    original = client._generate_raw_text

    def spy(provider, model, *args, **kwargs):
        try:
            return original(provider, model, *args, **kwargs)
        except Exception as exc:
            raised[model] = exc
            raise

    monkeypatch.setattr(client, "_generate_raw_text", spy)
    return raised


def test_animator_chain_tries_models_in_order_with_per_model_allowances(monkeypatch):
    client, calls, waits = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [_status(503)], FALLBACK_B: [_ok],
    })
    dsl = client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert dsl == {"meta": {"name": "x"}, "layers": []}
    # 429 with a next model: switch at once. 503 before first data: the model's
    # own network retry, then switch.
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A, FALLBACK_B]
    assert waits == []
    meta = client.last_call_meta
    assert meta["final_model"] == FALLBACK_B and meta["model"] == FALLBACK_B
    assert meta["fallback_from"]["model"] == MODEL
    assert [(hop["model"], hop["http_status"], hop["error_type"]) for hop in meta["fallback_chain"]] == [
        (MODEL, 429, "LLMNetworkError"), (FALLBACK_A, 503, "LLMNetworkError"),
    ]
    assert all("elapsed_ms" in hop for hop in meta["fallback_chain"])
    assert meta["call_count"] == 4 and meta["rate_limit_retries"] == 0


def test_animator_chain_last_model_keeps_rate_limit_retries(monkeypatch):
    client, calls, waits = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [_status(429)], FALLBACK_B: [_status(429)],
    })
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_B, FALLBACK_B, FALLBACK_B]
    assert len(waits) == 2
    assert client.last_call_meta["rate_limit_retries"] == 2
    assert client.last_call_meta["call_count"] == 5


def test_animator_chain_skips_primary_and_duplicates(monkeypatch):
    client, calls, _ = _chain_client(
        monkeypatch,
        {MODEL: [_status(429)], FALLBACK_A: [_status(429)], FALLBACK_B: [_ok]},
        fallbacks=(MODEL, FALLBACK_A, FALLBACK_A, FALLBACK_B, MODEL),
    )
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_B]


def test_truncation_retry_still_runs_after_fallback(monkeypatch):
    cut = lambda: _SSEResponse(_CUT, None)  # noqa: E731
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [cut, _ok], FALLBACK_B: [_ok],
    })
    dsl = client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert dsl == {"meta": {"name": "x"}, "layers": []}
    # The truncation retry starts from the sticky fallback, not the primary.
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A]
    meta = client.last_call_meta
    assert meta["truncation_retries"] == 1 and meta["call_count"] == 3
    assert meta["sticky_model"] == FALLBACK_A and meta["final_model"] == FALLBACK_A


def test_animator_chain_skips_unlisted_and_unready_models(monkeypatch, caplog):
    unready = LLMProviderConfig(name="no-key", url=DIRECT_URL, models=[FALLBACK_B], tokens=[])
    client, calls, waits = _chain_client(
        monkeypatch,
        {MODEL: [_status(429)], FALLBACK_A: [_status(429)]},
        providers=[_direct_provider((MODEL, FALLBACK_A)), unready],
        fallbacks=(FALLBACK_A, "unlisted-model", FALLBACK_B),
    )
    with caplog.at_level("WARNING", logger="kiwibeat.llm.client"):
        with pytest.raises(LLMNetworkError, match="429"):
            client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    # The unlisted model and FALLBACK_B (listed only by a provider without a key) are
    # skipped; FALLBACK_A is then the last routable model and keeps its 429 retries.
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A, FALLBACK_A]
    assert {call["url"] for call in calls} == {DIRECT_URL}
    assert len(waits) == 2
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "skipping unlisted-model" in messages and f"skipping {FALLBACK_B}" in messages


def test_animator_chain_rotation_blocked_past_deadline(monkeypatch, deadline_passes_after_first_post):
    deadline, wrap_sessions, _ = deadline_passes_after_first_post
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [_status(429)], FALLBACK_A: [_ok]})
    wrap_sessions()
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=deadline)
    assert _models(calls) == [MODEL]
    assert client.last_call_meta["retry_skipped"] == "deadline"
    assert client.last_call_meta["raised_from_model"] == MODEL


def test_animator_chain_total_failure_raises_primary_rate_limit(monkeypatch):
    from kiwibeat.core.error_codes import describe_failure

    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [_status(400)], FALLBACK_B: [_status(404)],
    })
    raised = _spy_raw_errors(monkeypatch, client)
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_B]
    assert caught.value is raised[MODEL]
    assert describe_failure(caught.value)["error_code"] == "MODEL_RATE_LIMITED"
    meta = client.last_call_meta
    assert meta["raised_from_model"] == MODEL
    assert [(hop["model"], hop["http_status"]) for hop in meta["fallback_chain"]] == [
        (MODEL, 429), (FALLBACK_A, 400), (FALLBACK_B, 404),
    ]
    assert "final_model" not in meta


def test_animator_chain_total_failure_keeps_primary_auth_error(monkeypatch):
    from kiwibeat.core.error_codes import describe_failure

    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(401)], FALLBACK_A: [_status(429)], FALLBACK_B: [_status(503)],
    })
    raised = _spy_raw_errors(monkeypatch, client)
    with pytest.raises(LLMAuthError) as caught:
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value is raised[MODEL]
    assert describe_failure(caught.value)["error_code"] == "MODEL_GATEWAY_AUTH"
    assert client.last_call_meta["raised_from_model"] == MODEL


def test_directly_constructed_config_has_no_animator_fallback(monkeypatch):
    cfg = AgentConfig()
    assert cfg.fallback_animator_model == "" and cfg.fallback_animator_models == ()
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", lambda seconds: None)
    calls = []

    class FakeSession:
        def post(self, *args, **kwargs):
            calls.append(kwargs["json"]["model"])
            return _RateLimited()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", lambda: FakeSession())
    client = LLMClient(AgentConfig(llm_providers=[_direct_provider()], default_animator_model=MODEL))
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert calls == [MODEL] * 3
    assert "fallback_chain" not in client.last_call_meta


def test_sticky_fallback_carries_across_calls_in_one_request(monkeypatch):
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [_ok], FALLBACK_B: [_ok],
    })
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert "sticky_model" not in client.last_call_meta
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A]
    assert client.last_call_meta["sticky_model"] == FALLBACK_A
    assert "fallback_from" not in client.last_call_meta

    # A sticky model that fails moves forward, never back to the primary.
    client2, calls2, _ = _chain_client(monkeypatch, {
        MODEL: [_ok], FALLBACK_A: [_status(503)], FALLBACK_B: [_ok],
    })
    client2._sticky_animator_model = FALLBACK_A
    client2.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls2) == [FALLBACK_A, FALLBACK_A, FALLBACK_B]
    assert client2._sticky_animator_model == FALLBACK_B


def test_sticky_fallback_survives_schema_error_on_its_output(monkeypatch):
    bad = lambda: _SSEResponse("not json at all", "stop")  # noqa: E731
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [bad, _ok], FALLBACK_B: [_ok],
    })
    with pytest.raises(LLMSchemaError):
        client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert client._sticky_animator_model == FALLBACK_A
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A]


def test_explicit_model_name_is_primary_and_ignores_sticky(monkeypatch):
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_ok], FALLBACK_A: [_status(429)], FALLBACK_B: [_ok],
    })
    client._sticky_animator_model = FALLBACK_B
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
                        model_name=MODEL)
    client.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
                        model_name=FALLBACK_A)
    # Explicit FALLBACK_A: the chain still applies with FALLBACK_A as primary (self skipped).
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_B]
    assert "sticky_model" not in client.last_call_meta
    # Explicit calls neither use nor move the sticky model.
    assert client._sticky_animator_model == FALLBACK_B


def test_general_task_ignores_animator_chain_and_sticky(monkeypatch):
    client, calls, _ = _chain_client(
        monkeypatch, {MODEL: [_status(429)], FALLBACK_A: [_ok], FALLBACK_B: [_ok]},
        default_general_model=MODEL,
    )
    client._sticky_animator_model = FALLBACK_A
    with pytest.raises(LLMNetworkError, match="429"):
        client.generate_text("SYSTEM", "USER", mode_hint=PipelineName.WITH_LAYER_URLS,
                             task="general")
    assert _models(calls) == [MODEL]
    assert "fallback_chain" not in client.last_call_meta


def test_orchestrator_resets_sticky_model_per_run(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from kiwibeat.orchestrator import run
    from kiwibeat.pipelines.text_only import TextOnlyPipeline
    from kiwibeat.core.types import AgentInput

    class Done(Exception):
        pass

    def fake_pipeline(self, inp, deps):
        deps.llm.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.TEXT_ONLY)
        deps.llm.generate_dsl("SYSTEM", "USER", mode_hint=PipelineName.TEXT_ONLY)
        raise Done()

    monkeypatch.setattr(TextOnlyPipeline, "run", fake_pipeline)
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [_status(429)], FALLBACK_A: [_ok]})
    cfg = AgentConfig(output_root=tmp_path)
    for _ in range(2):
        with pytest.raises(Done):
            run(AgentInput(text="弹跳的球"), cfg, llm=client)
    # Each run starts at the primary; within a run the fallback is sticky.
    assert _models(calls) == [MODEL, FALLBACK_A, FALLBACK_A] * 2

    # Injected mock clients without reset_request_state still work.
    def mock_pipeline(self, inp, deps):
        raise Done()

    monkeypatch.setattr(TextOnlyPipeline, "run", mock_pipeline)
    with pytest.raises(Done):
        run(AgentInput(text="弹跳的球"), cfg, llm=SimpleNamespace())
