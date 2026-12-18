"""Request deadline, GENERATION_TIMEOUT, dropped-layer hints and the
missing-layer diagnostic."""
from __future__ import annotations

import copy
import importlib
import json
import logging
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
import requests
import urllib3

from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config
from kiwibeat.deadline import request_budget
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import (
    LLMDeadlineExceeded, LLMNetworkError, LLMSchemaError, UserAssetError, ValidationError,
)
from kiwibeat.llm.client import LLMClient
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.text_only import TextOnlyPipeline
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.core.types import AgentInput, OutputFormat, PipelineName
from kiwibeat.core.validators.user_assets import input_layer_coverage

from .conftest import stub_config

from .test_dropped_layer_retry_feedback import _StubLLM, _no_enrich
from .test_llm_client_resilience import (
    FALLBACK_A, FALLBACK_B, MODEL, _chain_client, _status, _streaming_client,
)
from .test_particle_generation import _model_dsl, _particle_effects
from .test_pipeline_with_layers import _build_dsl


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


URLS = ["http://x/a.png", "http://x/b.png", "http://x/c.png"]


def _deps(tmp_path, llm, *, retries=1, debug=False, **config):
    cfg = stub_config(
        output_root=tmp_path / "agent_output",
        validation_retries=retries,
        **config,
    )
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=debug)


def _fake_pipeline_clock(monkeypatch, module_name="kiwibeat.pipelines.with_layer_urls"):
    module = importlib.import_module(module_name)
    clock = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    return clock


class _ClockLLM(_StubLLM):
    """Stub whose calls move the pipeline clock to ``after[i]``."""

    def __init__(self, responses, clock, after):
        super().__init__(responses)
        self.clock, self.after, self.deadlines = clock, list(after), []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None,
                     deadline_monotonic=None):
        self.deadlines.append(deadline_monotonic)
        try:
            return super().generate_dsl(system_prompt, user_message, mode_hint=mode_hint)
        finally:
            self.clock[0] = self.after.pop(0)


# ---------------------------------------------------------------------------
# A1: hints, identical in code and caller docs
# ---------------------------------------------------------------------------


def test_deadline_error_maps_to_generation_timeout_only():
    exc = LLMDeadlineExceeded("x", budget_seconds=110.0)
    exc.stage = "llm_generate"
    described = describe_failure(exc)
    assert described["error_code"] == "GENERATION_TIMEOUT"
    assert described["error_stage"] == "animation_model" and described["retryable"] is True
    assert described["error_detail"] == {"budget_seconds": 110.0}
    assert not isinstance(exc, (LLMNetworkError, LLMSchemaError))


# ---------------------------------------------------------------------------
# Missing-layer diagnostic (no behaviour change)
# ---------------------------------------------------------------------------

def test_coverage_counts_insufficient_instances_and_unknown_urls():
    urls = ["a", "b", "a", "c", "a"]
    # 'a' used once of three times, 'c' absent; an invented URL does not offset.
    coverage = input_layer_coverage(_build_dsl(["a", "b", "x"]), urls)
    assert coverage == {"expected_count": 5, "missing_count": 3, "missing_indices": [2, 3, 4],
                        "unknown_url_count": 1}
    assert input_layer_coverage(_build_dsl(urls), urls)["missing_count"] == 0
    assert input_layer_coverage({"layers": [None, {"children": "bad"}]}, ["a"])["missing_count"] == 1
    assert input_layer_coverage(None, ["a"])["missing_count"] == 1


def test_masked_drop_is_logged_without_changing_the_error(tmp_path, monkeypatch, caplog):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    # An unknown URL fails validation first (MODEL_ASSET_MISMATCH); two inputs are also missing.
    llm = _StubLLM([_build_dsl([URLS[0], "http://x/invented.png"])])
    with caplog.at_level(logging.INFO), pytest.raises(UserAssetError, match="not among the inputs") as caught:
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), _deps(tmp_path, llm, retries=0))
    assert "未在输入集合" in caught.value.model_feedback
    assert describe_failure(caught.value)["error_code"] == "MODEL_ASSET_MISMATCH"
    (event,) = _events(caplog, "attempt_input_layer_coverage")
    assert (event["missing_count"], event["unknown_url_count"], event["missing_indices"]) == (2, 1, [1, 2])
    assert event["error_type"] == "UserAssetError" and len(llm.calls) == 1


def test_particle_contract_error_masking_a_drop_is_logged(tmp_path, monkeypatch, caplog):
    _no_enrich(WithParticleEffectsPipeline, monkeypatch)
    product = "https://example.com/product.png"
    bad = _model_dsl(product)
    bad["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 0]  # contract error first
    inp = AgentInput(text="金币", layer_urls=[product, "https://example.com/star.png"],
                     canvas_size=(400, 400), output_format=OutputFormat.IR,
                     particle_effects=_particle_effects())
    llm = _StubLLM([bad])
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError):
        WithParticleEffectsPipeline().run(inp, _deps(tmp_path, llm, retries=0))
    (event,) = _events(caplog, "attempt_input_layer_coverage")
    assert event["missing_count"] == 1 and event["missing_indices"] == [1]


# ---------------------------------------------------------------------------
# B2/B6: budget, reserve, timeout_seconds, aliases
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("timeout,budget,reserve", [
    (None, 600, 60), (110, 110, 22), (600, 600, 60), (30, 60, 12), (5000, 600, 60),
])
def test_budget_and_reserve(timeout, budget, reserve):
    cfg = AgentConfig(request_timeout_seconds=timeout)
    got = request_budget(cfg, pipeline_started=100.0)
    assert (got.budget_seconds, round(got.reserve_seconds, 6)) == (budget, reserve)
    assert got.deadline == 100.0 + budget - reserve
    assert got.source == ("config" if timeout is None else "timeout_seconds")
    # min_attempt never needs more than half of the generation window.
    assert got.min_attempt_seconds == min(90, (budget - reserve) / 2)


@pytest.mark.parametrize("started,origin,start", [
    (40.0, "request", 40.0), (150.0, "pipeline", 100.0), (float("nan"), "pipeline", 100.0),
    (True, "pipeline", 100.0), (None, "pipeline", 100.0),
])
def test_budget_origin(started, origin, start):
    got = request_budget(AgentConfig(request_started_monotonic=started), pipeline_started=100.0)
    assert (got.origin, got.started) == (origin, start)


def test_particle_alias_with_timeout_seconds():
    cfg = AgentConfig(particle_retry_budget_seconds=480, particle_postprocess_reserve_seconds=30,
                      request_timeout_seconds=900)
    got = request_budget(cfg, pipeline_started=0.0, particle=True)
    assert (got.budget_seconds, got.reserve_seconds, got.source) == (480, 30, "timeout_seconds")


def test_budget_env(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_REQUEST_BUDGET_SECONDS", "300")
    monkeypatch.setenv("KIWIBEAT_POSTPROCESS_RESERVE_SECONDS", "0")
    monkeypatch.setenv("KIWIBEAT_MIN_ATTEMPT_SECONDS", "45")
    cfg = load_config()
    assert (cfg.request_budget_seconds, cfg.postprocess_reserve_seconds, cfg.min_attempt_seconds) == (300, 0, 45)
    monkeypatch.setenv("KIWIBEAT_REQUEST_BUDGET_SECONDS", "-1")
    monkeypatch.setenv("KIWIBEAT_MIN_ATTEMPT_SECONDS", "nan")
    cfg = load_config()
    assert (cfg.request_budget_seconds, cfg.min_attempt_seconds) == (600, 90)
    assert cfg.particle_retry_budget_seconds is None


# ---------------------------------------------------------------------------
# B3/B4: admission before every model call
# ---------------------------------------------------------------------------

def test_attempt_one_not_started_past_deadline(tmp_path, monkeypatch, caplog):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    llm = _StubLLM([_build_dsl(URLS)])
    deps = _deps(tmp_path, llm, request_started_monotonic=time.monotonic() - 1000)
    with caplog.at_level(logging.INFO), pytest.raises(LLMDeadlineExceeded) as caught:
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), deps)
    assert llm.calls == []
    assert describe_failure(caught.value)["error_code"] == "GENERATION_TIMEOUT"
    (event,) = _events(caplog, "llm_attempt_refused")
    assert event["attempt"] == 1 and event["budget_origin"] == "request"
    assert "enrich_elapsed_ms" in event and event["remaining_seconds"] < 0


@pytest.mark.parametrize("min_attempt,calls", [(200, 0)])  # (100, 1) was marked converter: not ported
def test_min_attempt_seconds_respected(tmp_path, monkeypatch, min_attempt, calls):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    llm = _StubLLM([_build_dsl(URLS)])
    # ~140 s left before the 540 s deadline.
    deps = _deps(tmp_path, llm, retries=0, request_started_monotonic=time.monotonic() - 400,
                 min_attempt_seconds=min_attempt)
    if calls:
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), deps)
    else:
        with pytest.raises(LLMDeadlineExceeded):
            WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), deps)
    assert len(llm.calls) == calls


def test_refused_retry_keeps_previous_error_and_passes_deadline(tmp_path, monkeypatch):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    clock = _fake_pipeline_clock(monkeypatch)
    llm = _ClockLLM([_build_dsl(URLS[:1]), _build_dsl(URLS)], clock, after=[451.0])
    with pytest.raises(UserAssetError) as caught:
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), _deps(tmp_path, llm))
    assert len(llm.calls) == 1 and llm.deadlines == [540.0]
    assert describe_failure(caught.value)["error_code"] == "MODEL_DROPPED_LAYERS"


def test_stream_deadline_ends_loop_without_retry(tmp_path, monkeypatch):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    llm = _StubLLM([LLMDeadlineExceeded("cut"), _build_dsl(URLS)])
    with pytest.raises(LLMDeadlineExceeded):
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=URLS), _deps(tmp_path, llm, retries=2))
    assert len(llm.calls) == 1


def test_text_only_attempt_one_not_started_past_deadline(tmp_path):
    llm = _StubLLM([{"meta": {}, "layers": []}])
    deps = _deps(tmp_path, llm, request_started_monotonic=time.monotonic() - 1000)
    with pytest.raises(LLMDeadlineExceeded):
        TextOnlyPipeline().run(AgentInput(text="t"), deps)
    assert llm.calls == []


# ---------------------------------------------------------------------------
# B5: wall-clock cap in the client
# ---------------------------------------------------------------------------

def _line(text):
    return b"data:" + json.dumps({"choices": [{"delta": {"content": text}}]}).encode()


class _ExpiringStream:
    """SSE stream that keeps emitting; the deadline passes after the first line."""

    status_code = 200
    headers = {"Content-Type": "text/event-stream"}

    def __init__(self, expire, error=None):
        self.expire, self.error, self.closed = expire, error, False

    def iter_lines(self, decode_unicode=False):
        yield _line('{"meta": {"name": "x"}, ')
        if self.error is not None:
            raise self.error
        self.expire()
        yield _line('"layers": [')
        yield _line("]}")

    def close(self):
        self.closed = True


def _direct_client(monkeypatch, respond, *, tokens=("k1", "k2"), **config):
    calls = []

    class Session:
        def post(self, *args, **kwargs):
            calls.append(kwargs)
            return respond()

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    provider = LLMProviderConfig(name="test", url="https://x.test", models=[MODEL],
                                 tokens=list(tokens), stream=True, initial_network_retries=1)
    return LLMClient(AgentConfig(llm_providers=[provider], default_animator_model=MODEL, **config)), calls


def test_stream_crossing_deadline_is_cut_not_truncation(monkeypatch, client_clock):
    deadline, expire = client_clock
    streams = []

    def respond():
        streams.append(_ExpiringStream(expire))
        return streams[-1]

    client, calls = _direct_client(monkeypatch, respond)
    with pytest.raises(LLMDeadlineExceeded) as caught:
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
    # One call: no truncation retry, no token rotation, the response is closed.
    assert len(calls) == 1 and streams[0].closed
    assert caught.value.reason == "stream_deadline"
    assert client.last_call_meta["deadline_exceeded"] == "stream"
    assert describe_failure(caught.value)["error_code"] == "GENERATION_TIMEOUT"


def test_read_timeout_is_clamped_to_remaining_time(monkeypatch, client_clock):
    deadline, _ = client_clock
    client, calls = _streaming_client(monkeypatch, [('{"meta": {}, "layers": []}', "stop")])
    client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
    assert calls[0]["timeout"] == (30.0, 60.0)  # min(max(first_byte 300, idle 180), 60 s left)
    client, calls = _streaming_client(monkeypatch, [('{"meta": {}, "layers": []}', "stop")])
    client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert calls[0]["timeout"] == (30.0, 300.0)  # phase-aware transport timeout


@pytest.mark.parametrize("seconds_left,expected", [(60.0, LLMDeadlineExceeded), (1000.0, LLMNetworkError)])
def test_clamped_read_timeout_firing_is_a_deadline(monkeypatch, client_clock, seconds_left, expected):
    _deadline, expire = client_clock
    timeout = requests.exceptions.ConnectionError(
        urllib3.exceptions.ReadTimeoutError(None, None, "Read timed out."))
    client, calls = _direct_client(monkeypatch, lambda: _ExpiringStream(expire, error=timeout),
                                   tokens=("k1",))
    from kiwibeat.llm import client as module
    with pytest.raises(expected):
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=module.time.monotonic() + seconds_left)
    # A real network error after first data is not retried either way; the
    # deadline variant is never wrapped as "every token ... failed".
    assert len(calls) == 1


def test_no_call_starts_past_deadline(monkeypatch, client_clock):
    deadline, _ = client_clock
    client, calls = _direct_client(monkeypatch, lambda: pytest.fail("must not post"))
    with pytest.raises(LLMDeadlineExceeded):
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS,
                            deadline_monotonic=deadline - 61)
    assert calls == []


def test_deadline_in_fallback_model_neither_switches_nor_sticks(monkeypatch, client_clock):
    deadline, expire = client_clock
    # 60 s left >= min_attempt_seconds 30: the first switch (to FALLBACK_A) is allowed.
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(429)], FALLBACK_A: [lambda: _ExpiringStream(expire)],
        FALLBACK_B: [lambda: pytest.fail("no switch after the deadline")],
    }, min_attempt_seconds=30.0)
    with pytest.raises(LLMDeadlineExceeded):
        client.generate_dsl("S", "U", mode_hint=PipelineName.WITH_LAYER_URLS, deadline_monotonic=deadline)
    assert [call["model"] for call in calls] == [MODEL, FALLBACK_A]
    assert client._sticky_animator_model is None


# ---------------------------------------------------------------------------
# B1/B6: serving
# ---------------------------------------------------------------------------


