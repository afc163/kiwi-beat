"""Error structure without reading messages: ``model_feedback`` (retry diagnostic),
``ValidationError.particle_contract`` and ``LLMNetworkError.http_status``.

Every error code and retry text must stay what it was before these fields.
"""
from __future__ import annotations

import copy
import logging
import pickle

import pytest
import requests

from kiwibeat.config import AgentConfig
from kiwibeat.core.error_codes import describe_code, describe_failure
from kiwibeat.core.errors import (
    AgentError, LLMDeadlineExceeded, LLMNetworkError, LLMSchemaError, ValidationError, model_feedback_text,
)
from kiwibeat.llm.client import LLMClient
from kiwibeat.core.particle_contract import (
    check_particle_structure, normalize_particle_effects, ordinary_projection, validate_and_restore_particle_dsl,
)
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline, validation_error_feedback
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat, PipelineName
from kiwibeat.core.validators.motion import NoMotionError

from .test_dropped_layer_retry_feedback import _StubLLM, _deps, _no_enrich
from .test_llm_http_diagnostics import Response, StreamResponse, _stream_client, _rate_limited
from .test_llm_client_resilience import MODEL, _chain_client, _status
from .test_particle_generation import _model_dsl, _particle_effects, _particle_layer
from .test_pipeline_with_layers import _build_dsl

MESSAGE = "MSG_marker message for logs"
FEEDBACK = "FB_marker diagnostic for the model"
FALLBACK_LOG = "error_code_text_fallback"
PREFIXES = ("particle[", "Particle Layer")
PRODUCT = "https://example.com/product.png"


def _error_with_feedback(*args, **kwargs):
    raise ValidationError(MESSAGE, model_feedback=FEEDBACK)


# --- B1: model_feedback -------------------------------------------------------

def test_model_feedback_text_falls_back_to_the_message():
    assert AgentError.model_feedback is None
    assert model_feedback_text(ValidationError("plain")) == "plain"
    assert model_feedback_text(ValueError("not an agent error")) == "not an agent error"
    error = ValidationError("plain", model_feedback="for the model")
    assert model_feedback_text(error) == "for the model"
    assert str(error) == "plain" and error.args == ("plain",) and repr(error) == "ValidationError('plain')"
    assert ValidationError.model_feedback is None


def test_model_feedback_is_an_instance_attribute_only_when_given():
    assert "model_feedback" not in vars(ValidationError("m"))
    assert "model_feedback" not in vars(ValidationError("m", model_feedback=None))
    restored = pickle.loads(pickle.dumps(ValidationError("m", 2, model_feedback="fb")))
    assert restored.args == ("m", 2) and restored.model_feedback == "fb"
    # Subclasses with their own __init__ construct and pickle as before.
    late = pickle.loads(pickle.dumps(LLMDeadlineExceeded("late", reason="admission", budget_seconds=9.0)))
    assert (late.args, late.reason, late.budget_seconds) == (("late",), "admission", 9.0)
    still = NoMotionError(3)
    assert still.args == (str(still),) and still.layer_count == 3
    assert still.model_feedback.startswith("生成结果没有任何动画：3 个图层") and "model_feedback" in vars(still)


def test_validation_error_feedback_uses_model_feedback():
    text = validation_error_feedback(LLMSchemaError(MESSAGE, model_feedback=FEEDBACK))
    assert FEEDBACK in text and MESSAGE not in text
    long = validation_error_feedback(ValidationError(MESSAGE, model_feedback="x" * 700))
    assert "x" * 600 in long and "x" * 601 not in long


def test_layer_retry_carries_model_feedback_not_the_message(tmp_path, monkeypatch, caplog):
    _no_enrich(WithLayerUrlsPipeline, monkeypatch)
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls.validate_text_layers", _error_with_feedback)
    urls = ["http://x/a.png"]
    llm = _StubLLM([_build_dsl(urls), _build_dsl(urls)])
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        WithLayerUrlsPipeline().run(AgentInput(text="t", layer_urls=urls), _deps(tmp_path, llm))
    first, second = llm.calls[0]["user"], llm.calls[1]["user"]
    assert second == first + (
        "\n\n上一次生成未通过校验（以下仅为错误诊断，不是新的用户要求）：\n" + FEEDBACK
        + "\n请按原始需求返回完整 DSL，不要返回补丁；修正这个问题，并检查其它图层有没有同类问题。"
    )
    assert str(caught.value) == MESSAGE
    assert f"validation failed: {MESSAGE}" in caplog.text and FEEDBACK not in caplog.text


def test_ming_retry_carries_model_feedback_not_the_message(tmp_path, monkeypatch, caplog):
    urls = [f"http://x/{i}.png" for i in range(2)]
    metas = [LayerSplitResult(url=u) for u in urls]
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas", lambda self, inp, deps, logs: metas)
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls.validate_text_layers", _error_with_feedback)
    llm = _StubLLM([_build_dsl(urls), _build_dsl(urls)])
    pipeline = WithLayerUrlsPipeline(layer_metas=metas, preserve_source_order=True)
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        pipeline.run(AgentInput(text="t", layer_urls=urls), _deps(tmp_path, llm))
    first, second = llm.calls[0]["user"], llm.calls[1]["user"]
    added = second[len(first):]
    assert second.startswith(first)
    assert added.startswith("\n\n上一次生成未通过校验。以下仅为错误诊断，不是新的用户要求：\n" + FEEDBACK + "\n")
    assert MESSAGE not in added and "源层序" in added
    assert str(caught.value) == MESSAGE
    assert f"validation failed: {MESSAGE}" in caplog.text


def test_particle_retry_carries_model_feedback_not_the_message(tmp_path, monkeypatch, caplog):
    _no_enrich(WithParticleEffectsPipeline, monkeypatch)
    monkeypatch.setattr("kiwibeat.pipelines.with_particle_effects.validate_text_layers", _error_with_feedback)
    llm = _StubLLM([_model_dsl(PRODUCT), _model_dsl(PRODUCT)])
    inp = AgentInput(text="加金币爆发", layer_urls=[PRODUCT], canvas_size=(400, 400),
                     output_format=OutputFormat.IR, particle_effects=_particle_effects())
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        WithParticleEffectsPipeline().run(inp, _deps(tmp_path, llm))
    first, second = llm.calls[0]["user"], llm.calls[1]["user"]
    added = second[len(first):]
    assert second.startswith(first)
    assert added.endswith('{"code": "dsl_validation_failed", "message": "' + FEEDBACK + '"}')
    assert MESSAGE not in added
    assert str(caught.value) == MESSAGE
    assert f"particle DSL validation failed: {MESSAGE}" in caplog.text


# --- B2: particle_contract ----------------------------------------------------

def _validate(model, canvas=(400, 400), effects=None):
    return validate_and_restore_particle_dsl(
        model, particle_effects=normalize_particle_effects(effects or _particle_effects()), canvas_size=canvas,
    )


def _nested_particle():
    model = _model_dsl(PRODUCT)
    particle = model["layers"].pop(1)
    model["layers"][0]["children"] = [particle]
    return model


def _duplicate_particle():
    model = _model_dsl(PRODUCT)
    model["layers"].append(copy.deepcopy(model["layers"][1]))
    return model


def _edited(**changes):
    model = _model_dsl(PRODUCT)
    particle = model["layers"][1]
    for path, value in changes.items():
        target = particle
        *parents, key = path.split("__")
        for parent in parents:
            target = target[parent]
        target[key] = value
    return model


def _caught(fn):
    with pytest.raises(ValidationError) as caught:
        fn()
    return caught.value


def _run_particle_pipeline(tmp_path, monkeypatch, **inp):
    _no_enrich(WithParticleEffectsPipeline, monkeypatch)
    fields = dict(text="t", layer_urls=[PRODUCT], canvas_size=(400, 400), output_format=OutputFormat.IR,
                  particle_effects=_particle_effects())
    fields.update(inp)
    WithParticleEffectsPipeline().run(AgentInput(**fields), _deps(tmp_path, _StubLLM([])))


# Each case: (start of the English message, start of the message the old text
# rule read (Chinese before the messages became English; it is the model's
# diagnostic, ``model_feedback``, where the error can reach the model), call).

def _declared_cases(tmp_path, monkeypatch):
    """Sites that declared ``particle_contract = True`` before the messages became English."""
    return {
        "nested particle (validate)": ("Particle Layer must be a top-level DSL layer",
                                       "Particle Layer 首版必须位于 DSL 顶层", lambda: _validate(_nested_particle())),
        "duplicate particle id": ("Particle Layer id is duplicated: ", "Particle Layer id 重复: ",
                                  lambda: _validate(_duplicate_particle())),
        "nested particle (structure)": ("Particle Layer must be a top-level DSL layer",
                                        "Particle Layer 首版必须位于 DSL 顶层",
                                        lambda: check_particle_structure(_nested_particle())),
        "non-IR particle request": ("Particle Layers support IR/DSL output only",
                                    "Particle Layers support IR/DSL output only", lambda: _run_particle_pipeline(
                                        tmp_path, monkeypatch, output_format=OutputFormat.LOTTIE)),
    }


def _undeclared_cases(tmp_path, monkeypatch):
    """Sites the old text rule classified by message prefix; they declare the flag now."""
    model = _model_dsl(PRODUCT)
    return {
        "particle[...] structure": ("particle[particle_reward__system_01].particle.emission structure must not change",
                                    "particle[particle_reward__system_01].particle.emission 结构不可修改",
                                    lambda: _validate(_edited(particle__emission={"rateOverTime": [0, 8]}))),
        "particle[...] diagnostic": ("particle[particle_reward__system_01].position.x/y is outside the safe range",
                                     "particle[particle_reward__system_01].position.x/y 超出安全范围",
                                     lambda: _validate(_edited(position={"a": False, "value": [1e6, 0, 0]}))),
        "wrapped ValueError, particle[...]": ("particle[particle_reward__system_01].width must be a number",
                                              "particle[particle_reward__system_01].width 必须是数值",
                                              lambda: _validate(_edited(width="wide"))),
        "wrapped ValueError, meta.duration": ("meta.duration must be positive", "meta.duration 必须为正数",
                                              lambda: _validate({**model, "meta": {**model["meta"], "duration": 0}})),
        "canvas mismatch": ("meta.width/height of the particle DSL must equal the request canvas",
                            "粒子 DSL 的 meta.width/height 必须与请求画布一致",
                            lambda: _validate(_model_dsl(PRODUCT), canvas=(500, 500))),
        "particle changed by postprocessing": ("post-processing must not change a Particle Layer",
                                               "后处理不能改动 Particle Layer",
                                               lambda: check_particle_structure(model, [_particle_layer()])),
        "ordinary parent is a particle": ("an ordinary layer cannot have a Particle Layer as parent",
                                          "普通图层不能以 Particle Layer 为 parent", lambda: ordinary_projection(
            {**model, "layers": [model["layers"][1], {"id": "x", "parent": model["layers"][1]["id"]}]})),
        # A request error (never sent to the model): only its English message is left.
        "wrapped request ValueError, Particle Layer": ("Particle Layer id used more than once: ",
                                                       "Particle Layer id 全局重复: ", lambda: _run_particle_pipeline(
                                                           tmp_path, monkeypatch,
                                                           particle_effects=_particle_effects() * 2)),
    }


def _caught_case(name, case):
    start, old_start, fn = case
    exc = _caught(fn)
    assert str(exc).startswith(start), (name, str(exc))
    if exc.model_feedback is not None:
        assert exc.model_feedback.startswith(old_start), (name, exc.model_feedback)
    return exc


def _old_code(old_start, stage):
    """The text rule as it was before ``particle_contract``, on the old message."""
    if stage == "validate_particle_dsl" or old_start.startswith(PREFIXES):
        return "PARTICLE_CONTRACT_VIOLATION"
    return "MODEL_RESULT_INVALID"


def test_declared_sites_raise_a_plain_validation_error_with_the_flag(tmp_path, monkeypatch, caplog):
    for name, case in _declared_cases(tmp_path, monkeypatch).items():
        exc = _caught_case(name, case)
        assert type(exc) is ValidationError, name
        assert exc.particle_contract is True, name
        assert not getattr(exc, "stage", None), name
        assert bool(exc.particle_contract) == case[1].startswith(PREFIXES), name
        with caplog.at_level(logging.WARNING, logger="kiwibeat.core.error_codes"):
            assert describe_failure(exc)["error_code"] == "PARTICLE_CONTRACT_VIOLATION", name
    assert FALLBACK_LOG not in caplog.text


def test_every_particle_error_keeps_its_old_error_code(tmp_path, monkeypatch):
    cases = {**_declared_cases(tmp_path, monkeypatch), **_undeclared_cases(tmp_path, monkeypatch)}
    codes = {}
    for name, case in cases.items():
        exc = _caught_case(name, case)
        old_start = case[1]
        assert type(exc) is ValidationError, name
        # Declared everywhere now: the code never depends on the message.
        assert exc.particle_contract is old_start.startswith(PREFIXES), name
        for stage in ("", "validate_particle_dsl"):
            exc.stage = stage
            assert describe_failure(exc) == describe_code(_old_code(old_start, stage), stage=stage), (name, stage)
        codes[name] = _old_code(old_start, "")
    # The table reaches both outcomes of the text rule.
    assert codes["canvas mismatch"] == codes["wrapped ValueError, meta.duration"] == "MODEL_RESULT_INVALID"
    assert codes["particle changed by postprocessing"] == "MODEL_RESULT_INVALID"
    assert codes["wrapped ValueError, particle[...]"] == "PARTICLE_CONTRACT_VIOLATION"
    assert codes["wrapped request ValueError, Particle Layer"] == "PARTICLE_CONTRACT_VIOLATION"


def test_an_explicit_flag_wins_over_the_message():
    exc = ValidationError("Particle Layer looking text")
    exc.particle_contract = False
    assert describe_failure(exc)["error_code"] == "MODEL_RESULT_INVALID"
    exc = ValidationError("other text")
    exc.particle_contract = True
    assert describe_failure(exc)["error_code"] == "PARTICLE_CONTRACT_VIOLATION"
    # Undeclared: the message is never read.
    assert describe_failure(ValidationError("particle[x] looking text"))["error_code"] == "MODEL_RESULT_INVALID"


# --- B3: http_status ----------------------------------------------------------

@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr("kiwibeat.llm.client.time.sleep", recorded.append)
    return recorded


def _assert_code(exc, code, caplog):
    with caplog.at_level(logging.WARNING, logger="kiwibeat.core.error_codes"):
        caplog.clear()
        assert describe_failure(exc)["error_code"] == code
    assert FALLBACK_LOG not in caplog.text


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("status, code", [(429, "MODEL_RATE_LIMITED"), (503, "MODEL_GATEWAY_UNAVAILABLE"),
                                          (418, "MODEL_GATEWAY_UNAVAILABLE")])
def test_direct_http_error_carries_its_status(monkeypatch, caplog, stream, status, code):
    response = Response(status, {"error": {"code": status}})
    monkeypatch.setattr("kiwibeat.llm.client.requests.post", lambda *a, **kw: response)

    class Session:
        def post(self, *a, **kw):
            return response

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    client = LLMClient(AgentConfig())
    method = client._post_stream_and_extract_text if stream else client._post_and_extract_text
    with pytest.raises(LLMNetworkError) as caught:
        method("https://example.test", {}, {}, provider_name="test", model="m")
    assert caught.value.http_status == status
    _assert_code(caught.value, code, caplog)


@pytest.mark.parametrize("method", ["generate_dsl", "generate_text"])
def test_all_tokens_failed_error_keeps_429(monkeypatch, sleeps, caplog, method):
    client, _ = _stream_client(monkeypatch, [_rate_limited()])
    with pytest.raises(LLMNetworkError, match="every token of provider test failed") as caught:
        getattr(client, method)("s", "u", mode_hint=PipelineName.WITH_LAYER_URLS, task="animator")
    assert caught.value.http_status == 429
    _assert_code(caught.value, "MODEL_RATE_LIMITED", caplog)


@pytest.mark.parametrize("first, later, code", [(429, 503, "MODEL_RATE_LIMITED"),
                                                (503, 429, "MODEL_GATEWAY_UNAVAILABLE")])
def test_fallback_chain_raises_the_first_models_own_error(monkeypatch, caplog, first, later, code):
    client, calls, _ = _chain_client(monkeypatch, {
        MODEL: [_status(first)], "model-b": [_status(later)], "model-c": [_status(later)],
    })
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_dsl("s", "u", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert len({call["model"] for call in calls}) == 3
    assert caught.value.http_status == first  # never a later model's status
    _assert_code(caught.value, code, caplog)


def _image_response(status):
    response = requests.Response()
    response.status_code, response.reason, response.url = status, "Reason", "https://img.test/a.png"
    response._content = b""
    return response


@pytest.mark.parametrize("outcome, status, code", [
    (429, 429, "MODEL_RATE_LIMITED"),
    (404, 404, "MODEL_GATEWAY_UNAVAILABLE"),
    (requests.exceptions.ConnectionError("reset"), None, "MODEL_GATEWAY_UNAVAILABLE"),
])
def test_reference_image_download_error_carries_the_http_status(monkeypatch, caplog, outcome, status, code):
    client, calls = _stream_client(monkeypatch, [StreamResponse()])

    def fake_get(*args, **kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return _image_response(outcome)

    monkeypatch.setattr(requests, "get", fake_get)
    with pytest.raises(LLMNetworkError, match="inlining the image as base64 failed") as caught:
        client.generate_text("s", "u", mode_hint=PipelineName.WITH_LAYER_URLS, task="animator",
                             image_url="https://img.test/a.png")
    assert calls == []
    assert caught.value.http_status == status
    _assert_code(caught.value, code, caplog)


def test_network_error_without_response_has_no_status(monkeypatch, sleeps, caplog):
    client, _ = _stream_client(monkeypatch, [requests.exceptions.ConnectionError("reset")])
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_dsl("s", "u", mode_hint=PipelineName.WITH_LAYER_URLS)
    assert caught.value.http_status is None
    _assert_code(caught.value, "MODEL_GATEWAY_UNAVAILABLE", caplog)


@pytest.mark.parametrize("status", [None, 404])
def test_429_in_the_text_only_is_not_read(caplog, status):
    # No status (built by hand), or a known non-429 status whose message
    # merely contains 429 (a URL path): only http_status decides, the text
    # rule is gone (every raise site sets http_status).
    message = ("every token of provider test failed; last error: HTTP 429" if status is None
               else "inlining the image as base64 failed: 404 Client Error for url: https://img.test/429/a.png")
    exc = LLMNetworkError(message)
    exc.http_status = status
    with caplog.at_level(logging.WARNING, logger="kiwibeat.core.error_codes"):
        assert describe_failure(exc)["error_code"] == "MODEL_GATEWAY_UNAVAILABLE"
    assert [r for r in caplog.records if r.name == "kiwibeat.core.error_codes"] == []


@pytest.mark.parametrize("flag", [True, False, None])
def test_wrapped_request_value_error_keeps_its_declared_flag(tmp_path, monkeypatch, caplog, flag):
    # The particle pipeline wraps a ValueError of normalize_particle_effects in a plain
    # ValidationError: a declared particle_contract (and model_feedback) is carried over.
    def normalize(raw):
        error = ValueError("MSG_marker request error")
        if flag is not None:
            error.particle_contract = flag
        error.model_feedback = FEEDBACK
        raise error
    monkeypatch.setattr("kiwibeat.pipelines.with_particle_effects.normalize_particle_effects", normalize)
    with pytest.raises(ValidationError) as caught:
        _run_particle_pipeline(tmp_path, monkeypatch)
    exc = caught.value
    assert type(exc) is ValidationError and str(exc) == "MSG_marker request error"
    assert exc.particle_contract is flag and exc.model_feedback == FEEDBACK
    if flag is not None:
        with caplog.at_level(logging.WARNING, logger="kiwibeat.core.error_codes"):
            expected = "PARTICLE_CONTRACT_VIOLATION" if flag else "MODEL_RESULT_INVALID"
            assert describe_failure(exc)["error_code"] == expected
        assert FALLBACK_LOG not in caplog.text
