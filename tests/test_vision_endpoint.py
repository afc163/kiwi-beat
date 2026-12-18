"""Optional separate endpoint for the vision (layer-summary) model:
KIWIBEAT_VISION_BASE_URL / KIWIBEAT_VISION_API_KEY.

Hosts and keys are made up; nothing goes to the network (the client's
transports or its HTTP session are stubbed).
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest
import requests

from kiwibeat import cli, orchestrator
from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config, require_llm_ready
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import AgentError, LLMAuthError, LLMNetworkError
from kiwibeat.core.types import PipelineName
from kiwibeat.llm.client import LLMClient
from kiwibeat.request import parse_request

from .test_cmd_prepare import layers_answer, layers_request, prepare

MAIN_URL = "https://llm.example.com/v1"
MAIN_ENDPOINT = "https://llm.example.com/v1/chat/completions"
VISION_URL = "https://vision.example.com/api/v2/?region=eu"
VISION_ENDPOINT = "https://vision.example.com/api/v2/chat/completions?region=eu"
MAIN_KEY = "main-key-0001"
VISION_KEY = "vision-key-0001"
MODE = PipelineName.WITH_LAYER_URLS


def _env(monkeypatch, **values):
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _main_env(monkeypatch, **extra):
    _env(monkeypatch, KIWIBEAT_LLM_BASE_URL=MAIN_URL, KIWIBEAT_LLM_API_KEY=MAIN_KEY, KIWIBEAT_MODEL="model-a",
         **extra)


def _stub_transport(monkeypatch, *, fail_models=(), answer='{"ok": true}'):
    """Replace both transports of LLMClient; every call is recorded as
    ``{url, token, model, provider, headers}``. Models in ``fail_models``
    answer with an auth failure; ``answer`` is the text, or a function of
    the request body."""
    calls = []

    def post(self, url, headers, payload, *, provider_name, model, **kwargs):
        calls.append({"url": url, "token": headers["Authorization"][len("Bearer "):], "model": payload["model"],
                      "provider": provider_name, "headers": dict(headers)})
        if payload["model"] in fail_models:
            raise LLMAuthError("HTTP 401")
        return answer(payload) if callable(answer) else answer

    monkeypatch.setattr(LLMClient, "_post_stream_and_extract_text", post)
    monkeypatch.setattr(LLMClient, "_post_and_extract_text", post)
    return calls


def _targets(calls):
    return [(call["url"], call["token"], call["model"]) for call in calls]


# --- providers from env -----------------------------------------------------------------

@pytest.mark.parametrize("blank", [None, "", "   "])
def test_unset_vision_endpoint_builds_the_same_single_provider(monkeypatch, blank):
    _main_env(monkeypatch, KIWIBEAT_FALLBACK_MODELS="model-b", KIWIBEAT_VISION_MODEL="model-v",
              KIWIBEAT_VISION_FALLBACK_MODEL="model-w", KIWIBEAT_LLM_HEADERS='{"X-Title": "kiwibeat"}')
    if blank is not None:
        _env(monkeypatch, KIWIBEAT_VISION_BASE_URL=blank, KIWIBEAT_VISION_API_KEY=blank)
    expected = LLMProviderConfig(name="default", url=MAIN_ENDPOINT, tokens=[MAIN_KEY],
                                 models=["model-a", "model-b", "model-v", "model-w"],
                                 extra_headers={"X-Title": "kiwibeat"})
    cfg = load_config()
    assert cfg.llm_providers == [expected] and expected.vision_only is False
    # Model overrides rebuild that one provider, as before.
    assert load_config({"default_general_model": "model-x"}).llm_providers == [
        replace(expected, models=["model-a", "model-b", "model-x", "model-w"])]
    require_llm_ready(cfg)


def test_vision_url_only_reuses_the_main_key(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_FALLBACK_MODELS="model-b", KIWIBEAT_VISION_MODEL="model-v",
              KIWIBEAT_VISION_FALLBACK_MODEL="model-w", KIWIBEAT_VISION_BASE_URL=VISION_URL)
    cfg = load_config()
    default, vision = cfg.llm_providers
    assert (default.name, default.url, default.tokens, default.vision_only) == (
        "default", MAIN_ENDPOINT, [MAIN_KEY], False)
    assert default.models == ["model-a", "model-b"]          # the animator models only
    assert (vision.name, vision.url, vision.tokens, vision.vision_only) == (
        "vision", VISION_ENDPOINT, [MAIN_KEY], True)         # normalized like the main URL, query kept
    assert vision.models == ["model-v", "model-w"]
    require_llm_ready(cfg)


def test_vision_key_only_reuses_the_main_url(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_VISION_API_KEY=f" {VISION_KEY} , vision-key-0002 ")
    cfg = load_config()
    default, vision = cfg.llm_providers
    assert (default.url, default.tokens, default.models) == (MAIN_ENDPOINT, [MAIN_KEY], ["model-a"])
    # No KIWIBEAT_VISION_MODEL: the vision calls use the animator model, on the vision endpoint.
    assert (vision.url, vision.tokens, vision.models) == (MAIN_ENDPOINT, [VISION_KEY, "vision-key-0002"], ["model-a"])
    require_llm_ready(cfg)


def test_vision_url_and_key_take_every_other_option_from_the_main_endpoint(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
              KIWIBEAT_VISION_MODEL="model-v", KIWIBEAT_LLM_STREAM="0", KIWIBEAT_LLM_STREAM_USAGE="1",
              KIWIBEAT_LLM_CONTENT_BLOCKS="1", KIWIBEAT_LLM_IMAGE_MODE="url", KIWIBEAT_LLM_NETWORK_RETRIES="0",
              KIWIBEAT_LLM_TOKEN_LIMIT_FIELD="max_completion_tokens", KIWIBEAT_LLM_REQUEST_ID_HEADER="X-Trace",
              KIWIBEAT_LLM_EXTRA_BODY='{"reasoning_effort": "low"}', KIWIBEAT_VISION_EXTRA_BODY='{"temperature": 0}')
    default, vision = load_config().llm_providers
    assert (vision.url, vision.tokens, vision.models) == (VISION_ENDPOINT, [VISION_KEY], ["model-v"])
    for field in ("stream", "stream_usage", "content_blocks", "image_mode", "initial_network_retries",
                  "token_limit_field", "request_id_header", "extra_body", "vision_extra_body"):
        assert getattr(vision, field) == getattr(default, field), field


def test_a_vision_call_sends_the_vision_extra_body_as_before(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
              KIWIBEAT_LLM_EXTRA_BODY='{"reasoning_effort": "low"}', KIWIBEAT_VISION_EXTRA_BODY='{"temperature": 0}')
    bodies = []
    _stub_transport(monkeypatch, answer=lambda payload: bodies.append(payload) or "OK")
    client = LLMClient(load_config())
    client.generate_text("S", "U", mode_hint=MODE, task="general")
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert bodies[0]["temperature"] == 0 and "reasoning_effort" not in bodies[0]
    assert bodies[1]["reasoning_effort"] == "low" and "temperature" not in bodies[1]


@pytest.mark.parametrize("vision_env, sent", [
    ({"KIWIBEAT_VISION_API_KEY": VISION_KEY}, True),                                  # the main URL itself
    ({"KIWIBEAT_VISION_BASE_URL": "https://LLM.example.com:443/vision/v1"}, True),    # same scheme, host, port
    ({"KIWIBEAT_VISION_BASE_URL": "https://vision.example.com/v1"}, False),           # another host
    ({"KIWIBEAT_VISION_BASE_URL": "http://llm.example.com/v1"}, False),               # another scheme
    ({"KIWIBEAT_VISION_BASE_URL": "https://llm.example.com:8443/v1"}, False),         # another port
])
def test_main_headers_reach_the_vision_endpoint_only_on_the_same_server(monkeypatch, vision_env, sent):
    headers = {"X-Title": "kiwibeat", "api-key": "header-key-0001"}
    _main_env(monkeypatch, KIWIBEAT_LLM_HEADERS=json.dumps(headers), **vision_env)
    default, vision = load_config().llm_providers
    assert default.extra_headers == headers
    assert vision.extra_headers == (headers if sent else {})

    calls = _stub_transport(monkeypatch)
    LLMClient(load_config()).generate_text("S", "U", mode_hint=MODE, task="general")
    assert ("api-key" in calls[0]["headers"]) is sent


def test_model_overrides_rebuild_both_providers(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_MODEL="model-v")
    cfg = load_config({"default_animator_model": "model-n", "model_name": "model-n",
                       "fallback_animator_models": ("model-f",), "default_general_model": "model-x",
                       "fallback_general_model": "model-y"})
    default, vision = cfg.llm_providers
    assert (default.models, vision.models) == (["model-n", "model-f"], ["model-x", "model-y"])
    assert (vision.url, vision.vision_only) == (VISION_ENDPOINT, True)
    require_llm_ready(cfg)
    # No vision model anywhere: the animator model named by the override is the vision model.
    for name in ("KIWIBEAT_MODEL", "KIWIBEAT_VISION_MODEL"):
        monkeypatch.delenv(name)
    default, vision = load_config({"default_animator_model": "model-n"}).llm_providers
    assert (default.models, vision.models) == (["model-n"], ["model-n"])


# --- routing ----------------------------------------------------------------------------

def test_vision_calls_go_to_the_vision_endpoint_and_animator_calls_never_do(monkeypatch):
    # No KIWIBEAT_VISION_MODEL: both roles use model-a, each on its own endpoint.
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY)
    cfg = load_config()
    require_llm_ready(cfg)
    calls = _stub_transport(monkeypatch)
    client = LLMClient(cfg)
    client.generate_text("S", "U", mode_hint=MODE, task="general")
    assert client.last_call_meta["provider"] == "vision"
    client.generate_text("S", "U", mode_hint=MODE, task="animator")
    assert client.generate_dsl("S", "U", mode_hint=MODE) == {"ok": True}
    assert client.last_call_meta["provider"] == "default"
    assert _targets(calls) == [(VISION_ENDPOINT, VISION_KEY, "model-a"), (MAIN_ENDPOINT, MAIN_KEY, "model-a"),
                               (MAIN_ENDPOINT, MAIN_KEY, "model-a")]


def test_the_vision_fallback_model_uses_the_vision_endpoint(monkeypatch):
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
              KIWIBEAT_VISION_MODEL="model-v", KIWIBEAT_VISION_FALLBACK_MODEL="model-w")
    calls = _stub_transport(monkeypatch, fail_models={"model-v"})
    client = LLMClient(load_config())
    assert client.generate_text("S", "U", mode_hint=MODE, task="general") == '{"ok": true}'
    assert _targets(calls) == [(VISION_ENDPOINT, VISION_KEY, "model-v"), (VISION_ENDPOINT, VISION_KEY, "model-w")]
    assert client.last_call_meta["provider"] == "vision"
    assert client.last_call_meta["fallback_from"]["provider"] == "vision"


def test_animator_fallbacks_stay_on_the_main_endpoint(monkeypatch):
    # model-b is both the animator fallback and the vision model.
    _main_env(monkeypatch, KIWIBEAT_FALLBACK_MODELS="model-b", KIWIBEAT_VISION_MODEL="model-b",
              KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY)
    calls = _stub_transport(monkeypatch, fail_models={"model-a"})
    client = LLMClient(load_config())
    assert client.generate_dsl("S", "U", mode_hint=MODE) == {"ok": True}
    assert _targets(calls) == [(MAIN_ENDPOINT, MAIN_KEY, "model-a"), (MAIN_ENDPOINT, MAIN_KEY, "model-b")]
    calls.clear()
    client.generate_text("S", "U", mode_hint=MODE, task="general")
    assert _targets(calls) == [(VISION_ENDPOINT, VISION_KEY, "model-b")]


def test_a_model_only_a_vision_provider_lists_is_never_an_animator_target(monkeypatch):
    # Code-built, vision provider first: the order never sends animator calls there.
    vision = LLMProviderConfig(name="pictures", url=VISION_ENDPOINT, models=["model-a", "model-c"],
                               tokens=[VISION_KEY], vision_only=True)
    main = LLMProviderConfig(name="main", url=MAIN_ENDPOINT, models=["model-a"], tokens=[MAIN_KEY])
    cfg = AgentConfig(llm_providers=[vision, main], default_animator_model="model-a",
                      fallback_animator_models=("model-c",))
    with pytest.raises(AgentError, match="animator fallback .*'model-c'") as caught:
        require_llm_ready(cfg)
    assert describe_failure(caught.value)["error_code"] == "MODEL_NOT_CONFIGURED"
    require_llm_ready(cfg, animator=False)   # the vision side alone is fine

    calls = _stub_transport(monkeypatch, fail_models={"model-a"})
    with pytest.raises(LLMAuthError):
        LLMClient(cfg).generate_dsl("S", "U", mode_hint=MODE)
    assert _targets(calls) == [(MAIN_ENDPOINT, MAIN_KEY, "model-a")]   # model-c skipped, not sent to "pictures"
    calls = _stub_transport(monkeypatch)
    LLMClient(cfg).generate_text("S", "U", mode_hint=MODE, task="general")
    assert _targets(calls) == [(VISION_ENDPOINT, VISION_KEY, "model-a")]


def test_generate_sends_summaries_to_the_vision_endpoint_and_the_dsl_call_to_the_main_one(tmp_path, monkeypatch):
    request = layers_request(tmp_path)
    inp = parse_request(json.loads(request.read_text(encoding="utf-8")), base_dir=request.parent,
                        asset_store=None, allow_file_urls=True)
    answer = json.dumps(layers_answer(inp.layer_urls))
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
              KIWIBEAT_VISION_MODEL="model-v")
    calls = _stub_transport(
        monkeypatch, answer=lambda payload: "A plain shape；无文字" if payload["model"] == "model-v" else answer)
    out = orchestrator.run(inp, load_config({"output_root": tmp_path / "out", "asset_dir": tmp_path / "assets"}))
    assert out.pipeline == PipelineName.WITH_LAYER_URLS and out.dsl["layers"]
    vision_calls = [call for call in calls if call["model"] == "model-v"]
    animator_calls = [call for call in calls if call["model"] == "model-a"]
    assert len(vision_calls) == 3 and len(animator_calls) == 1 and len(calls) == 4
    assert set(_targets(vision_calls)) == {(VISION_ENDPOINT, VISION_KEY, "model-v")}
    assert _targets(animator_calls) == [(MAIN_ENDPOINT, MAIN_KEY, "model-a")]


# --- readiness --------------------------------------------------------------------------

def test_a_vision_provider_without_url_or_key_names_both_variables(monkeypatch):
    _env(monkeypatch, KIWIBEAT_VISION_API_KEY=VISION_KEY, KIWIBEAT_VISION_MODEL="model-v")
    cfg = load_config()
    assert [provider.name for provider in cfg.llm_providers] == ["vision"]
    with pytest.raises(AgentError, match="KIWIBEAT_VISION_BASE_URL or KIWIBEAT_LLM_BASE_URL") as caught:
        require_llm_ready(cfg, animator=False)
    assert caught.value.not_configured is True and type(caught.value) is AgentError

    monkeypatch.delenv("KIWIBEAT_VISION_API_KEY")
    _env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL)
    with pytest.raises(AgentError, match="KIWIBEAT_VISION_API_KEY or KIWIBEAT_LLM_API_KEY"):
        require_llm_ready(load_config(), animator=False)


def test_enrich_runs_with_only_the_vision_endpoint_configured(tmp_path, capsys, monkeypatch):
    out = tmp_path / "ctx"
    assert prepare(capsys, layers_request(tmp_path), out)[0] == 0
    _env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
         KIWIBEAT_VISION_MODEL="model-v")
    calls = _stub_transport(monkeypatch, answer="A plain shape；无文字")
    code = cli.main(["enrich", "--context", str(out)])
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and result["summaries"] == 3 and result["failed"] == [], result
    assert len(calls) == 3 and set(_targets(calls)) == {(VISION_ENDPOINT, VISION_KEY, "model-v")}
    # generate still needs the animator model.
    with pytest.raises(AgentError, match="KIWIBEAT_MODEL"):
        require_llm_ready(load_config())


def test_enrich_without_any_vision_model_is_not_configured(tmp_path, capsys, monkeypatch):
    out = tmp_path / "ctx"
    assert prepare(capsys, layers_request(tmp_path), out)[0] == 0
    _env(monkeypatch, KIWIBEAT_VISION_BASE_URL=VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY)
    code = cli.main(["enrich", "--context", str(out)])
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and result["error_code"] == "MODEL_NOT_CONFIGURED", result
    assert "KIWIBEAT_VISION_MODEL" in result["error_message"]


# --- secrets ----------------------------------------------------------------------------

QUERY_SECRET = "vision-query-secret-0001"
SECRET_VISION_URL = f"https://user-name-0001:pass-word-0001@vision.example.com/v1?key={QUERY_SECRET}"


def test_cli_secret_values_include_the_vision_endpoint(monkeypatch):
    _env(monkeypatch, KIWIBEAT_VISION_API_KEY=f"Bearer {VISION_KEY}, vision-key-0002",
         KIWIBEAT_VISION_BASE_URL=SECRET_VISION_URL)
    secrets = set(cli._secret_values())
    assert {VISION_KEY, f"Bearer {VISION_KEY}", "vision-key-0002", QUERY_SECRET,
            "user-name-0001", "pass-word-0001"} <= secrets


class _ErrorResponse:
    def __init__(self, status, body):
        self.status_code = status
        self.content = json.dumps(body).encode()
        self.headers = {"Content-Type": "application/json"}

    def iter_content(self, chunk_size):
        yield self.content

    def close(self):
        pass


def _session(monkeypatch, outcome):
    """Stub the pooled HTTP session: every post returns or raises ``outcome``."""
    posted = []

    class Session:
        def post(self, url, **kwargs):
            posted.append({"url": url, **kwargs})
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr("kiwibeat.llm.client._http_session", Session)
    monkeypatch.setattr("kiwibeat.llm.client.requests.post", lambda url, **kwargs: Session().post(url, **kwargs))
    return posted


@pytest.mark.parametrize("stream", ["1", "0"])
def test_vision_endpoint_secrets_are_redacted_from_errors_and_call_metadata(monkeypatch, stream):
    _main_env(monkeypatch, KIWIBEAT_VISION_BASE_URL=SECRET_VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY,
              KIWIBEAT_VISION_MODEL="model-v", KIWIBEAT_LLM_STREAM=stream, KIWIBEAT_LLM_NETWORK_RETRIES="0")
    cfg = load_config()
    vision_endpoint = cfg.llm_providers[1].url
    # An error body that echoes the key and the URL credentials.
    posted = _session(monkeypatch, _ErrorResponse(503, {"error": {"code": VISION_KEY, "detail": QUERY_SECRET,
                                                                 "user": "pass-word-0001"}}))
    client = LLMClient(cfg)
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_text("S", "U", mode_hint=MODE, task="general")
    assert posted[0]["url"] == vision_endpoint
    text = str(caught.value) + json.dumps(client.last_call_meta, default=str)
    for secret in (VISION_KEY, QUERY_SECRET, "pass-word-0001", "user-name-0001"):
        assert secret not in text
    assert "[REDACTED]" in json.dumps(client.last_call_meta, default=str)

    # A transport error that quotes the full URL.
    _session(monkeypatch, requests.exceptions.ConnectionError(f"cannot reach {vision_endpoint}"))
    with pytest.raises(LLMNetworkError) as caught:
        client.generate_text("S", "U", mode_hint=MODE, task="general")
    assert QUERY_SECRET not in str(caught.value) and "pass-word-0001" not in str(caught.value)
    assert "key=[REDACTED]" in str(caught.value)


def test_cli_redacts_the_vision_endpoint_secrets(tmp_path, capsys, monkeypatch):
    _env(monkeypatch, KIWIBEAT_VISION_BASE_URL=SECRET_VISION_URL, KIWIBEAT_VISION_API_KEY=VISION_KEY)
    cases = [
        # The request text is logged at INFO (-v); no animator model is configured.
        ({"text": f"mention {VISION_KEY} and {QUERY_SECRET}"}, "MODEL_NOT_CONFIGURED", "err"),
        # An unknown request key is echoed in the error message.
        ({"text": "t", VISION_KEY: 1}, "INVALID_REQUEST", "out"),
    ]
    for index, (data, error_code, where) in enumerate(cases):
        request = tmp_path / f"r{index}.json"
        request.write_text(json.dumps(data), encoding="utf-8")
        out = tmp_path / f"out{index}"
        code = cli.main(["generate", "--request", str(request), "--out", str(out), "-v"])
        captured = capsys.readouterr()
        result = json.loads(captured.out.strip().splitlines()[-1])
        assert code == 1 and result["error_code"] == error_code, result
        assert "[REDACTED]" in (captured.err if where == "err" else result["error_message"])
        for text in (captured.out, captured.err, (out / "result.json").read_text(encoding="utf-8")):
            assert VISION_KEY not in text and QUERY_SECRET not in text
