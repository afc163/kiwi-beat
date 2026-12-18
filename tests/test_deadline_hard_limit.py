"""End-to-end hard limit of the request deadline: stream/JSON watchdog, inner
retry floor, bounded layer enrichment (download + vision call), bounded
artifact upload and the conversion log. No test sleeps longer than ~0.5 s."""
from __future__ import annotations

import json
import logging
import socket
import threading
import time

import pytest
import requests

import kiwibeat.deadline as deadline_module
from kiwibeat.config import AgentConfig, LLMProviderConfig
from kiwibeat.deadline import clamp_timeout
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import LLMDeadlineExceeded, LLMNetworkError
from kiwibeat.llm.client import LLMClient
from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, PipelineName

from .test_dropped_layer_retry_feedback import _StubLLM
from .test_llm_client_resilience import FALLBACK_A, MODEL, _chain_client, _ok, _status
from .test_pipeline_with_layers import _build_dsl
from .test_request_deadline import _deps, _direct_client, _line


def _events(caplog, name):  # the JSON log events named ``name``
    out = []
    for rec in caplog.records:
        try:
            payload = json.loads(rec.getMessage())
        except ValueError:
            continue
        if isinstance(payload, dict) and payload.get("event") == name:
            out.append(payload)
    return out


DONE = b"data:[DONE]"
FULL = '{"meta": {"name": "x"}, "layers": []}'


class _TimerSpy:
    """Records every watchdog timer the code starts."""

    def __init__(self, monkeypatch):
        self.timers = []
        real = threading.Timer
        spy = self

        class Timer(real):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                spy.timers.append(self)

        monkeypatch.setattr(deadline_module.threading, "Timer", Timer)


class _StalledStream:
    """SSE response: one data line, then blocks until ``close()``; afterwards
    raises like a reset connection (``quiet``: ends like EOF instead)."""

    status_code = 200
    headers = {"Content-Type": "text/event-stream"}

    def __init__(self, *, quiet=False):
        self.quiet, self.closed = quiet, threading.Event()

    def iter_lines(self, decode_unicode=False):
        yield _line('{"meta": {"name": "x"}, ')
        assert self.closed.wait(5), "watchdog never closed the response"
        if not self.quiet:
            raise requests.exceptions.ChunkedEncodingError("Response ended prematurely")

    def close(self):
        self.closed.set()


class _StalledJSON:
    """Non-SSE body whose read blocks until ``close()`` (``partial``: then
    returns a cut JSON body instead of raising)."""

    status_code = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, *, partial=False):
        self.partial, self.closed = partial, threading.Event()

    def _read(self):
        assert self.closed.wait(5), "watchdog never closed the response"
        if self.partial:
            return '{"choices": [{"message": {"content": "{\\"meta\\"'
        raise requests.exceptions.ConnectionError("connection aborted")

    text = property(_read)
    content = property(lambda self: self._read().encode())

    def close(self):
        self.closed.set()


# ---------------------------------------------------------------------------
# 1. Watchdog
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("quiet", [False, True])
def test_stream_stalled_before_deadline_is_cut_at_deadline(monkeypatch, quiet):
    stream = _StalledStream(quiet=quiet)
    client, calls = _direct_client(monkeypatch, lambda: stream)
    started = time.monotonic()
    with pytest.raises(LLMDeadlineExceeded) as caught:
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=started + 0.3)
    elapsed = time.monotonic() - started
    assert 0.25 <= elapsed < 1.5
    assert caught.value.reason == "stream_deadline"
    assert client.last_call_meta["deadline_exceeded"] == "watchdog"
    assert len(calls) == 1  # never partial text, never a retry
    assert describe_failure(caught.value)["error_code"] == "GENERATION_TIMEOUT"


def test_normal_completion_cancels_pending_watchdog(monkeypatch):
    spy = _TimerSpy(monkeypatch)

    class Complete(_StalledStream):
        def iter_lines(self, decode_unicode=False):
            yield _line(FULL)
            yield b"data:" + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}).encode()
            yield DONE

    stream = Complete()
    client, _ = _direct_client(monkeypatch, lambda: stream)
    dsl = client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                              deadline_monotonic=time.monotonic() + 30)
    assert dsl == json.loads(FULL)
    (timer,) = spy.timers
    assert timer.finished.is_set() and timer.daemon  # cancelled, not fired
    assert "deadline_exceeded" not in client.last_call_meta


def test_watchdog_firing_after_complete_stream_is_ignored(monkeypatch):
    class LateFire(_StalledStream):
        def iter_lines(self, decode_unicode=False):
            yield _line(FULL)
            yield DONE
            time.sleep(0.3)  # the timer fires here, after [DONE]

    client, _ = _direct_client(monkeypatch, LateFire)
    dsl = client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                              deadline_monotonic=time.monotonic() + 0.1)
    assert dsl == json.loads(FULL)


@pytest.mark.parametrize("partial", [False, True])
def test_json_fallback_body_is_cut_at_deadline(monkeypatch, partial):
    client, _ = _direct_client(monkeypatch, lambda: _StalledJSON(partial=partial))
    started = time.monotonic()
    with pytest.raises(LLMDeadlineExceeded) as caught:
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=started + 0.3)
    assert time.monotonic() - started < 1.5
    assert caught.value.reason == "stream_deadline"


def test_non_stream_body_is_read_under_watchdog(monkeypatch):
    seen = []

    class Session:  # the non-stream transport posts through the pooled session
        def post(self, *args, **kwargs):
            seen.append(kwargs)
            return _StalledJSON()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    provider = LLMProviderConfig(name="json", url="https://x.test", models=[MODEL], tokens=["k"], stream=False)
    client = LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL))
    started = time.monotonic()
    with pytest.raises(LLMDeadlineExceeded):
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=started + 0.3)
    assert time.monotonic() - started < 1.5
    assert seen[0]["stream"] is True


# ---------------------------------------------------------------------------
# 2. Inner retries / switches need min_attempt_seconds
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("min_attempt,expected_models", [(90.0, [MODEL]), (30.0, [MODEL, FALLBACK_A])])
def test_model_switch_needs_min_attempt_seconds(monkeypatch, client_clock, min_attempt, expected_models):
    deadline, _ = client_clock  # 60 s left
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [_status(429)], FALLBACK_A: [_ok]},
                                     min_attempt_seconds=min_attempt)
    if len(expected_models) == 1:
        with pytest.raises(LLMNetworkError):
            client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
        assert client.last_call_meta["retry_skipped"] == "deadline"
    else:
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
    assert [call["model"] for call in calls] == expected_models


@pytest.mark.parametrize("min_attempt,expected_calls", [(90.0, 1), (30.0, 2)])
def test_rate_limit_retry_needs_min_attempt_seconds(monkeypatch, client_clock, min_attempt, expected_calls):
    deadline, _ = client_clock  # 60 s left
    client, calls, waits = _chain_client(
        monkeypatch, {MODEL: [_status(429), _ok]}, fallbacks=(),
        min_attempt_seconds=min_attempt, llm_rate_limit_retries=1,
    )
    if expected_calls == 1:
        with pytest.raises(LLMNetworkError):
            client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
        assert client.last_call_meta["retry_skipped"] == "deadline" and waits == []
    else:
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
    assert len(calls) == expected_calls


def test_min_call_seconds_uses_the_admission_rule():
    cfg = AgentConfig(min_attempt_seconds=90.0, request_budget_seconds=600, postprocess_reserve_seconds=60)
    assert deadline_module.min_call_seconds(cfg) == 90.0
    # Capped at half the generation window, exactly like request_budget().
    small = AgentConfig(min_attempt_seconds=90.0, request_timeout_seconds=100)
    assert deadline_module.min_call_seconds(small) == deadline_module.request_budget(
        small, pipeline_started=0.0).min_attempt_seconds == 40.0


def test_no_deadline_keeps_retries_unblocked(monkeypatch):
    client, calls, _ = _chain_client(monkeypatch, {MODEL: [_status(429)], FALLBACK_A: [_ok]},
                                     min_attempt_seconds=10_000.0)
    client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert [call["model"] for call in calls] == [MODEL, FALLBACK_A]


# ---------------------------------------------------------------------------
# 3. Layer enrichment bounded by the budget
# ---------------------------------------------------------------------------

def _tight_deps(tmp_path, llm, *, workers, started=None):
    # Budget 2 s, no reserve: min_attempt capped to 1 s, enrichment must end
    # 1 s after the start.
    return _deps(tmp_path, llm, request_budget_seconds=2.0, postprocess_reserve_seconds=0.0,
                 min_attempt_seconds=1.5, layer_enrich_workers=workers,
                 request_started_monotonic=started)


def test_hung_enrichment_worker_times_out_without_waiting(tmp_path, monkeypatch, caplog):
    release = threading.Event()

    def read_size(url, **kwargs):
        if url.endswith("b.png"):
            release.wait(10)  # hung, ignores its deadline
        return (10, 10)

    monkeypatch.setattr(wlu, "_read_image_size", read_size)
    monkeypatch.setattr(wlu, "_summarize_layer_image", lambda *a, **k: "")
    llm = _StubLLM([_build_dsl(["http://x/a.png", "http://x/b.png"])])
    started = time.monotonic()
    try:
        with caplog.at_level(logging.INFO), pytest.raises(LLMDeadlineExceeded) as caught:
            WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=["http://x/a.png", "http://x/b.png"]),
                                        _tight_deps(tmp_path, llm, workers=2))
        elapsed = time.monotonic() - started
    finally:
        release.set()
    assert 0.9 <= elapsed < 1.8
    assert caught.value.reason == "admission" and llm.calls == []
    described = describe_failure(caught.value)
    assert described["error_code"] == "GENERATION_TIMEOUT"
    assert described["error_stage"] == "layer_understanding"
    (event,) = _events(caplog, "layer_enrichment_timeout")
    assert (event["done_count"], event["total_count"], event["workers"]) == (1, 2, 2)
    assert event["enrich_elapsed_ms"] >= 900


def test_sequential_enrichment_checks_admission_per_layer(tmp_path, monkeypatch, caplog):
    reads = []
    monkeypatch.setattr(wlu, "_read_image_size", lambda url, **kw: reads.append(url) or (10, 10))
    monkeypatch.setattr(wlu, "_summarize_layer_image", lambda *a, **k: "")
    llm = _StubLLM([])
    # 1.5 s of the 2 s budget already used: 0.5 s left < 1 s min_attempt.
    deps = _tight_deps(tmp_path, llm, workers=1, started=time.monotonic() - 1.5)
    with caplog.at_level(logging.INFO), pytest.raises(LLMDeadlineExceeded):
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=["http://x/a.png"]), deps)
    assert reads == [] and llm.calls == []
    (event,) = _events(caplog, "layer_enrichment_timeout")
    assert (event["done_count"], event["total_count"], event["workers"]) == (0, 1, 1)


def test_enrichment_workers_get_the_enrichment_deadline(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(wlu, "_read_image_size", lambda url, **kw: seen.append(kw) or (10, 10))
    monkeypatch.setattr(wlu, "_summarize_layer_image", lambda *a, **kw: seen.append(kw) or "")
    _no_llm = _StubLLM([_build_dsl(["http://x/a.png"])])
    deps = _deps(tmp_path, _no_llm, layer_enrich_workers=2)
    pipeline = WithLayerUrlsPipeline()
    try:
        pipeline.run(AgentInput(text="t", layer_urls=["http://x/a.png"]), deps)
    except Exception:
        pass  # conversion is not under test here
    budget = pipeline._request_budget
    assert seen[0]["deadline_monotonic"] == seen[1]["deadline_monotonic"] == budget.enrichment_deadline


# --- (a) the layer download and the vision call end by their deadline ----------

@pytest.fixture
def stalled_server(monkeypatch):
    """Local HTTP server: headers + 5 of 1000 body bytes, then silence."""
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "127.0.0.1,localhost")
    release = threading.Event()
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: 1000\r\n\r\n\x89PNG\r")
        release.wait(10)
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}/layer.png"
    release.set()
    server.close()


def test_slow_image_download_ends_at_deadline(stalled_server):
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="past the request deadline"):
        wlu._read_image_size(stalled_server, deadline_monotonic=started + 0.4)
    assert time.monotonic() - started < 1.5


def test_slow_vision_call_ends_at_deadline(monkeypatch):
    stream = _StalledStream()

    class Session:
        def post(self, *args, **kwargs):
            return stream

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    provider = LLMProviderConfig(name="test", url="https://x.test", models=[MODEL],
                                 tokens=["k"], stream=True)
    cfg = AgentConfig(llm_providers=[provider], default_general_model=MODEL, default_animator_model=MODEL)
    llm = LLMClient(cfg)
    monkeypatch.setattr(llm, "_image_url_to_data_uri", lambda url, **kw: "data:image/png;base64,AAAA")
    deps = PipelineDeps(llm=llm, prompts=None, config=cfg, run_id="t")
    monkeypatch.setattr(wlu, "_read_image_size", lambda url, **kw: (10, 10))
    started = time.monotonic()
    result = wlu._enrich_one_layer(deps, 0, LayerSplitResult(url="http://x/a.png"), detailed=True,
                                   deadline_monotonic=started + 0.3)
    assert time.monotonic() - started < 1.5
    assert any("summary failed: LLMDeadlineExceeded" in line for line in result.logs)
    assert "summary" not in result.extra


def test_vision_call_image_download_ends_at_deadline(stalled_server):
    client = LLMClient(AgentConfig())
    started = time.monotonic()
    with pytest.raises(LLMDeadlineExceeded):
        client._image_url_to_data_uri(stalled_server, deadline_monotonic=started + 0.4)
    assert time.monotonic() - started < 1.5
    assert client.last_call_meta["deadline_exceeded"] == "image_download"


def test_clamp_timeout():
    assert clamp_timeout((10, 60), None, now=0) == (10, 60)
    assert clamp_timeout((10, 60), 100.0, now=95.0) == (5.0, 5.0)
    assert clamp_timeout(30, 100.0, now=99.0, floor=5.0) == 5.0
    with pytest.raises(LLMDeadlineExceeded):
        clamp_timeout((10, 60), 100.0, now=100.0)


# ---------------------------------------------------------------------------
# (b) artifact upload bounded; (c) conversion logged
# ---------------------------------------------------------------------------


