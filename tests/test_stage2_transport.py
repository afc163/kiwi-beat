"""Stage 2 transport gates, entirely offline; real timers use sub-second limits."""
import json
import logging
import threading
import time
from types import SimpleNamespace

import pytest
import requests

from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.deadline import ResponseWatchdog
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import LLMDeadlineExceeded, LLMNetworkError, LLMSchemaError
from kiwibeat.llm.client import LLMClient
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.core.types import AgentInput, PipelineName

from .test_llm_client_resilience import MODEL, _chain_client, _ok, _status, _SSEResponse, _CUT
from .test_request_deadline import _direct_client, _line

MODE = PipelineName.WITH_LAYER_URLS
FULL = '{"meta":{"name":"x"},"layers":[]}'


class Stream:
    status_code = 200
    headers = {"Content-Type": "text/event-stream"}

    def __init__(self, *, data=False, error=None, advance=None):
        self.data, self.error, self.advance = data, error, advance
        self.closed = threading.Event()

    def iter_lines(self, decode_unicode=False):
        if self.data:
            yield _line('{"discarded":')
        if self.advance:
            self.advance()
        if self.error:
            raise self.error
        while not self.closed.wait(0.005):
            yield b": heartbeat"

    def close(self):
        self.closed.set()


def generate(client, **kwargs):
    return client.generate_dsl("S", "U", mode_hint=MODE, **kwargs)


def test_config_stage2_env(monkeypatch):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    for name, value in {"KIWIBEAT_READ_TIMEOUT": "125", "KIWIBEAT_FIRST_BYTE_TIMEOUT": "310",
                        "KIWIBEAT_STREAM_IDLE_TIMEOUT": "190", "KIWIBEAT_STREAM_BREAK_RETRY": "1",
                        "KIWIBEAT_LAYER_COUNT_HINT": "1"}.items():
        monkeypatch.setenv(name, value)
    cfg = load_config()
    assert (cfg.read_timeout, cfg.first_byte_timeout_seconds, cfg.stream_idle_timeout_seconds) == (125, 310, 190)
    assert cfg.stream_break_retry and cfg.layer_count_hint
    assert not AgentConfig().stream_break_retry and AgentConfig().layer_count_hint


@pytest.mark.parametrize("data,reason", [(False, "first_byte_timeout"), (True, "stream_idle_timeout")])
def test_heartbeat_does_not_advance_phase(monkeypatch, data, reason):
    stream = Stream(data=data)
    client, calls = _direct_client(monkeypatch, lambda: stream, first_byte_timeout_seconds=0.06,
                                   stream_idle_timeout_seconds=0.035)
    started = time.monotonic()
    with pytest.raises(LLMNetworkError) as caught:
        generate(client)
    assert time.monotonic() - started < 0.8
    assert client.last_call_meta["timeout_reason"] == reason
    assert client.last_call_meta["http_attempts"][0]["timeout_reason"] == reason
    assert len(calls) == 1 and stream.closed.is_set()  # two tokens, no rotation
    assert describe_failure(caught.value)["error_code"] == "MODEL_GATEWAY_UNAVAILABLE"


def test_watchdog_deadline_wins_and_normal_stop_cancels():
    response = Stream()
    now = time.monotonic()
    dog = ResponseWatchdog(response, now + 0.025, now=now, first_byte_timeout=0.025, idle_timeout=0.025)
    assert response.closed.wait(0.3)
    assert dog.stop() and dog.reason == "deadline"
    response = Stream()
    dog = ResponseWatchdog(response, None, now=time.monotonic(), first_byte_timeout=0.025, idle_timeout=0.025)
    dog.data_received()
    assert not dog.stop()
    assert not response.closed.wait(0.05) and dog.reason is None


def test_deadline_during_idle_is_not_gateway_error(monkeypatch):
    stream = Stream(data=True)
    client, calls = _direct_client(monkeypatch, lambda: stream, stream_idle_timeout_seconds=0.2)
    with pytest.raises(LLMDeadlineExceeded):
        generate(client, deadline_monotonic=time.monotonic() + 0.04)
    assert client.last_call_meta["timeout_reason"] == "deadline" and len(calls) == 1


def test_headers_wait_is_bounded_and_late_response_closed(monkeypatch):
    release = threading.Event()
    stream = Stream()

    def post():
        assert release.wait(0.5)
        return stream

    client, calls = _direct_client(monkeypatch, post, first_byte_timeout_seconds=0.035,
                                   stream_idle_timeout_seconds=0.3)
    started = time.monotonic()
    try:
        with pytest.raises(LLMNetworkError):
            generate(client)
        assert time.monotonic() - started < 0.3
        assert client.last_call_meta["timeout_reason"] == "first_byte_timeout"
        assert len(calls) == 1 and calls[0]["timeout"][1] == 0.3
    finally:
        release.set()
    assert stream.closed.wait(0.3)


@pytest.mark.parametrize("exception,expected_calls", [(requests.ReadTimeout("late"), 1),
                                                       (requests.ConnectionError("connect"), 2),
                                                       (requests.ConnectTimeout("connect"), 2)])
def test_post_read_timeout_does_not_retry_but_connection_does(monkeypatch, exception, expected_calls):
    attempts = []

    def post():
        attempts.append(1)
        if len(attempts) == 1:
            raise exception
        return _ok()

    client, calls = _direct_client(monkeypatch, post)
    if expected_calls == 1:
        with pytest.raises(LLMNetworkError):
            generate(client)
        assert client.last_call_meta["timeout_reason"] == "first_byte_timeout"
    else:
        assert generate(client)["layers"] == []
    assert len(calls) == expected_calls


@pytest.mark.parametrize("usage,expected", [
    ({"completion_tokens": 10, "completion_tokens_details": {"reasoning_tokens": 7}}, 7),
    ({"candidatesTokenCount": 10, "thoughtsTokenCount": 9}, 9)])
def test_usage_keeps_last_nonempty_chunk(usage, expected):
    client = LLMClient(AgentConfig())
    client._record_response_envelope({"usage": {"completion_tokens": 2}})
    client._record_response_envelope({"usageMetadata": usage})
    for empty in ({}, {"usage": None}, {"usage": {}}, {"choices": [{"finish_reason": "stop"}]}):
        client._record_response_envelope(empty)
    assert client.last_call_meta["usage"]["reasoning_tokens"] == expected
    assert client.last_call_meta["reasoning_tokens"] == expected
    assert client.last_call_meta["finish_reason"] == "stop"


def _recovery_client(monkeypatch, responses, *, enabled=True, elapsed=100, remaining=400, **config):
    clock = [1000.0]
    monkeypatch.setattr("kiwibeat.llm.client.time", SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda _: None))

    def broken():
        return Stream(data=True, error=requests.exceptions.ChunkedEncodingError("cut"),
                      advance=lambda: clock.__setitem__(0, clock[0] + elapsed))

    factories = {"broken": broken, "ok": _ok, "cut": lambda: _SSEResponse(_CUT, None), "429": _status(429)}
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [factories[x] for x in responses]}, fallbacks=(),
                                      stream_break_retry=enabled, **config)
    return client, calls, clock[0] + elapsed + remaining


@pytest.mark.parametrize("enabled,elapsed,remaining,reason", [
    (False, 100, 400, "disabled"), (True, 100, 239, "insufficient_time"),
    (True, 280, 300, "insufficient_time"), (True, 100, 240, "allowed"), (True, 280, 310, "allowed")])
def test_break_recovery_budget_and_no_concatenation(monkeypatch, enabled, elapsed, remaining, reason, caplog):
    client, calls, deadline = _recovery_client(monkeypatch, ["broken", "ok"], enabled=enabled,
                                               elapsed=elapsed, remaining=remaining)
    with caplog.at_level(logging.INFO):
        if reason == "allowed":
            assert generate(client, deadline_monotonic=deadline) == {"meta": {"name": "x"}, "layers": []}
        else:
            with pytest.raises(LLMNetworkError):
                generate(client, deadline_monotonic=deadline)
    assert len(calls) == (2 if reason == "allowed" else 1)
    assert client.last_call_meta["stream_break_retry"][0]["reason"] == reason
    assert client.last_call_meta["http_attempts"][0]["stream_break"]["elapsed_ms"] == elapsed * 1000
    assert '"event":"stream_break_retry"' in caplog.text


@pytest.mark.parametrize("responses,error", [(["broken", "cut", "ok"], LLMSchemaError),
                                               (["cut", "broken", "ok"], LLMNetworkError),
                                               (["broken", "broken", "ok"], LLMNetworkError)])
def test_break_and_truncation_share_one_recovery(monkeypatch, responses, error):
    client, calls, deadline = _recovery_client(monkeypatch, responses, remaining=900)
    with pytest.raises(error):
        generate(client, deadline_monotonic=deadline)
    assert len(calls) == 2
    assert client.last_call_meta["stream_break_retries"] + client.last_call_meta["truncation_retries"] == 1


def test_recovery_obeys_total_call_cap(monkeypatch):
    client, calls, deadline = _recovery_client(monkeypatch, ["broken", "ok"], llm_max_calls_per_request=1)
    with pytest.raises(LLMNetworkError):
        generate(client, deadline_monotonic=deadline)
    assert len(calls) == 1 and client.last_call_meta["stream_break_retry"][0]["reason"] == "call_cap"


def test_429_allowance_is_separate_and_history_includes_every_http_attempt(monkeypatch):
    client, calls, deadline = _recovery_client(monkeypatch, ["429", "broken", "ok"])
    generate(client, deadline_monotonic=deadline)
    assert len(calls) == 3
    assert client.last_call_meta["rate_limit_retries"] == 1
    assert client.last_call_meta["stream_break_retries"] == 1
    assert [a["http_status"] for a in client.last_call_meta["http_attempts"]] == [429, 200, 200]


def test_sse_dumps_debug_only_and_separate_per_http_attempt(monkeypatch, tmp_path):
    client, calls, deadline = _recovery_client(monkeypatch, ["broken", "ok"])
    deps = PipelineDeps(llm=client, prompts=None, config=AgentConfig(output_root=tmp_path))
    run = deps.configure_sse_debug(AgentInput(text="x", debug=True), None)
    generate(client, deadline_monotonic=deadline)
    assert [p.name for p in sorted(run.glob("sse*"))] == ["sse_attempt_1.txt", "sse_attempt_2.txt"]
    assert 'discarded' in (run / "sse_attempt_1.txt").read_text()
    assert '[DONE]' in (run / "sse_attempt_2.txt").read_text()
    assert not any("data:" in str(v) for v in client.last_call_meta.values())
    client.reset_request_state()
    generate(client)
    assert len(list(run.glob("sse*"))) == 2


@pytest.mark.parametrize("value", ["nan", "inf", "-1", "0"])
def test_invalid_phase_timeout_env_uses_defaults(monkeypatch, value):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    for name in ("KIWIBEAT_READ_TIMEOUT", "KIWIBEAT_FIRST_BYTE_TIMEOUT", "KIWIBEAT_STREAM_IDLE_TIMEOUT"):
        monkeypatch.setenv(name, value)
    cfg = load_config()
    assert (cfg.read_timeout, cfg.first_byte_timeout_seconds, cfg.stream_idle_timeout_seconds) == (180, 300, 180)


def test_idle_abort_after_finish_reason_is_still_a_network_failure(monkeypatch):
    class FinishedButStalled(Stream):
        def iter_lines(self, decode_unicode=False):
            yield _line(FULL)
            yield b'data:{"choices":[{"finish_reason":"stop"}]}'
            assert self.closed.wait(0.4)

    client, calls = _direct_client(monkeypatch, FinishedButStalled, stream_idle_timeout_seconds=0.035)
    with pytest.raises(LLMNetworkError):
        generate(client)
    assert len(calls) == 1 and client.last_call_meta["timeout_reason"] == "stream_idle_timeout"


def test_first_byte_timeout_can_switch_model_without_rotating_token(monkeypatch):
    def late():
        raise requests.ReadTimeout("no headers")

    from .test_llm_client_resilience import FALLBACK_A
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [late], FALLBACK_A: [_ok]}, fallbacks=(FALLBACK_A,))
    generate(client)
    assert [c["model"] for c in calls] == [MODEL, FALLBACK_A]
    assert client.last_call_meta["http_attempts"][0]["timeout_reason"] == "first_byte_timeout"
    assert client.last_call_meta["final_model"] == FALLBACK_A


def test_json_post_read_timeout_does_not_rotate_tokens(monkeypatch):
    calls = []

    class Session:
        def post(self, *a, **kw):
            calls.append(kw)
            raise requests.ReadTimeout("headers")

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    provider = LLMProviderConfig(name="json", url="https://offline.test", models=[MODEL], tokens=["fake1", "fake2"],
                                 initial_network_retries=1, stream=False)
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL))
    with pytest.raises(LLMNetworkError):
        generate(client)
    assert len(calls) == 1 and client.last_call_meta["timeout_reason"] == "first_byte_timeout"
