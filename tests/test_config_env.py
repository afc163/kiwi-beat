"""load_config() from KIWIBEAT_* / OPENAI_* variables, configuration errors and require_llm_ready."""
from __future__ import annotations

from pathlib import Path

import pytest

from kiwibeat import orchestrator
from kiwibeat.config import AgentConfig, LLMProviderConfig, load_config, require_llm_ready
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import AgentError
from kiwibeat.core.types import AgentInput


def _provider(cfg):
    assert len(cfg.llm_providers) == 1
    return cfg.llm_providers[0]


def test_no_env_builds_no_provider_and_never_fails():
    cfg = load_config()
    assert cfg.llm_providers == []
    assert (cfg.model_name, cfg.default_animator_model, cfg.default_general_model) == ("", "", "")
    assert cfg.fallback_animator_models == () and cfg.fallback_animator_model == ""


def test_kiwibeat_variables(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "https://llm.example/v1/")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "k1, k2")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    monkeypatch.setenv("KIWIBEAT_FALLBACK_MODELS", "model-b,model-a, model-c")
    monkeypatch.setenv("KIWIBEAT_VISION_MODEL", "model-v")
    monkeypatch.setenv("KIWIBEAT_VISION_FALLBACK_MODEL", "model-b")
    cfg = load_config()
    provider = _provider(cfg)
    assert provider.name == "default"
    assert provider.url == "https://llm.example/v1/chat/completions"
    assert provider.tokens == ["k1", "k2"]
    # animator, fallbacks, vision, vision fallback: non-empty, de-duplicated, in order
    assert provider.models == ["model-a", "model-b", "model-c", "model-v"]
    assert (cfg.default_animator_model, cfg.model_name) == ("model-a", "model-a")
    assert cfg.fallback_animator_models == ("model-b", "model-c")
    assert cfg.fallback_animator_model == "model-b"
    assert (cfg.default_general_model, cfg.fallback_general_model) == ("model-v", "model-b")
    require_llm_ready(cfg)


def test_openai_fallback_variables(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    provider = _provider(load_config())
    assert provider.url == "https://api.example/v1/chat/completions" and provider.tokens == ["sk-test"]
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "https://other.example/v1/chat/completions")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "kb-key")
    provider = _provider(load_config())
    assert provider.url == "https://other.example/v1/chat/completions" and provider.tokens == ["kb-key"]


@pytest.mark.parametrize("raw", ["", "none", "NONE"])
def test_no_fallback_models(monkeypatch, raw):
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    monkeypatch.setenv("KIWIBEAT_FALLBACK_MODELS", raw)
    cfg = load_config()
    assert cfg.fallback_animator_models == () and _provider(cfg).models == ["model-a"]


def test_provider_defaults_from_env_match_the_dataclass(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    env = _provider(load_config())
    code = LLMProviderConfig(name="default", url="", models=["model-a"])
    for field in ("stream", "content_blocks", "extra_headers", "initial_network_retries", "extra_body",
                  "vision_extra_body", "token_limit_field", "stream_usage", "image_mode", "request_id_header"):
        assert getattr(env, field) == getattr(code, field), field
    assert (code.stream, code.initial_network_retries, code.token_limit_field) == (True, 1, "none")
    assert (code.stream_usage, code.image_mode, code.request_id_header) == (False, "inline", "x-request-id")
    assert code.vision_extra_body is None and code.extra_body == {}


def test_provider_options_from_env(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    for name, value in {
        "KIWIBEAT_LLM_EXTRA_BODY": '{"reasoning_effort": "low"}',
        "KIWIBEAT_VISION_EXTRA_BODY": "{}",
        "KIWIBEAT_LLM_HEADERS": '{"X-Title": "kiwibeat"}',
        "KIWIBEAT_LLM_STREAM": "0",
        "KIWIBEAT_LLM_STREAM_USAGE": "1",
        "KIWIBEAT_LLM_CONTENT_BLOCKS": "1",
        "KIWIBEAT_LLM_TOKEN_LIMIT_FIELD": "MAX_COMPLETION_TOKENS",
        "KIWIBEAT_LLM_IMAGE_MODE": "url",
        "KIWIBEAT_LLM_NETWORK_RETRIES": "9",
        "KIWIBEAT_LLM_REQUEST_ID_HEADER": "X-Trace",
        "KIWIBEAT_CONNECT_TIMEOUT": "12",
    }.items():
        monkeypatch.setenv(name, value)
    cfg = load_config()
    provider = _provider(cfg)
    assert provider.extra_body == {"reasoning_effort": "low"} and provider.vision_extra_body == {}
    assert provider.extra_headers == {"X-Title": "kiwibeat"}
    assert (provider.stream, provider.stream_usage, provider.content_blocks) == (False, True, True)
    assert (provider.token_limit_field, provider.image_mode) == ("max_completion_tokens", "url")
    assert provider.initial_network_retries == 3   # clamped to [0, 3]
    assert provider.request_id_header == "X-Trace"
    assert cfg.connect_timeout == 12.0


@pytest.mark.parametrize("raw, field, limit", [
    (None, "none", 32768),
    ("16384", "max_tokens", 16384),     # KIWIBEAT_MAX_TOKENS alone switches the field on
    ("100", "max_tokens", 1024),        # clamped to [1024, 262144]
    ("999999", "max_tokens", 262144),
    ("abc", "max_tokens", 32768),
])
def test_max_tokens_env(monkeypatch, raw, field, limit):
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    if raw is not None:
        monkeypatch.setenv("KIWIBEAT_MAX_TOKENS", raw)
    cfg = load_config()
    assert (_provider(cfg).token_limit_field, cfg.max_tokens) == (field, limit)


def test_explicit_token_limit_field_wins_over_max_tokens(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    monkeypatch.setenv("KIWIBEAT_MAX_TOKENS", "4096")
    monkeypatch.setenv("KIWIBEAT_LLM_TOKEN_LIMIT_FIELD", "none")
    assert _provider(load_config()).token_limit_field == "none"


@pytest.mark.parametrize("name, value", [
    ("KIWIBEAT_LLM_EXTRA_BODY", "{not json"),
    ("KIWIBEAT_LLM_EXTRA_BODY", "[1, 2]"),
    ("KIWIBEAT_VISION_EXTRA_BODY", '"low"'),
    ("KIWIBEAT_LLM_HEADERS", "{bad"),
    ("KIWIBEAT_LLM_HEADERS", '{"X-Count": 3}'),
    ("KIWIBEAT_LLM_TOKEN_LIMIT_FIELD", "max_output_tokens"),
    ("KIWIBEAT_LLM_IMAGE_MODE", "base64"),
    ("KIWIBEAT_SPLITTER", "remote"),
])
def test_invalid_values_are_config_invalid(monkeypatch, name, value):
    monkeypatch.setenv(name, value)   # no URL, key or model: validated anyway
    with pytest.raises(AgentError, match=name) as caught:
        load_config()
    assert caught.value.config_invalid is True
    described = describe_failure(caught.value)
    assert (described["error_code"], described["error_stage"], described["retryable"]) == (
        "CONFIG_INVALID", "configuration", False)


def test_config_invalid_through_run_is_a_request_setup_failure(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_EXTRA_BODY", "nope")
    with pytest.raises(AgentError) as caught:
        orchestrator.run(AgentInput(text="t"))
    assert describe_failure(caught.value)["error_code"] == "CONFIG_INVALID"


def _no_http(monkeypatch):
    import kiwibeat.llm.client as client_module

    def refuse(*args, **kwargs):
        raise AssertionError("no HTTP call expected")

    monkeypatch.setattr(client_module, "_http_session", refuse)
    monkeypatch.setattr(client_module.requests, "post", refuse)
    monkeypatch.setattr(client_module.requests, "get", refuse)


@pytest.mark.parametrize("env, needle", [
    ({}, "KIWIBEAT_LLM_BASE_URL"),
    ({"KIWIBEAT_LLM_BASE_URL": "https://llm.example/v1", "KIWIBEAT_LLM_API_KEY": "k"}, "KIWIBEAT_MODEL"),
    ({"KIWIBEAT_LLM_API_KEY": "k", "KIWIBEAT_MODEL": "model-a"}, "KIWIBEAT_LLM_BASE_URL"),
    ({"KIWIBEAT_LLM_BASE_URL": "https://llm.example/v1", "KIWIBEAT_MODEL": "model-a"}, "KIWIBEAT_LLM_API_KEY"),
])
def test_missing_endpoint_parts_are_model_not_configured(monkeypatch, tmp_path, env, needle):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("KIWIBEAT_OUTPUT_ROOT", str(tmp_path))
    _no_http(monkeypatch)
    with pytest.raises(AgentError, match=needle) as caught:
        orchestrator.run(AgentInput(text="t"))
    assert caught.value.not_configured is True
    described = describe_failure(caught.value)
    assert (described["error_code"], described["error_stage"], described["retryable"]) == (
        "MODEL_NOT_CONFIGURED", "configuration", False)


@pytest.mark.parametrize("fields, needle", [
    ({"default_animator_model": "model-x"}, "model-x"),
    ({"default_animator_model": "model-a", "fallback_animator_models": ("model-y",)}, "model-y"),
    ({"default_animator_model": "model-a", "default_general_model": "model-v"}, "model-v"),
    ({"default_animator_model": "model-a", "fallback_general_model": "model-w"}, "model-w"),
])
def test_code_built_config_with_an_unlisted_model(monkeypatch, tmp_path, fields, needle):
    provider = LLMProviderConfig(name="test", url="https://llm.example/v1/chat/completions",
                                 models=["model-a"], tokens=["k"])
    cfg = AgentConfig(llm_providers=[provider], output_root=tmp_path, **fields)
    _no_http(monkeypatch)
    with pytest.raises(AgentError, match=needle) as caught:
        orchestrator.run(AgentInput(text="t"), cfg)
    assert describe_failure(caught.value)["error_code"] == "MODEL_NOT_CONFIGURED"


def test_config_errors_are_not_new_exception_classes():
    with pytest.raises(AgentError) as caught:
        require_llm_ready(AgentConfig())
    assert type(caught.value) is AgentError


def test_code_built_config_needs_no_env_and_derives_the_asset_dir(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cfg = AgentConfig()
    assert cfg.output_root == tmp_path / "kiwibeat_output"
    assert cfg.asset_dir == tmp_path / "kiwibeat_output" / "assets"
    assert cfg.allow_file_urls is True and cfg.splitter_impl is None
    assert AgentConfig(output_root=tmp_path / "o").asset_dir == tmp_path / "o" / "assets"
    assert AgentConfig(asset_dir=tmp_path / "a").asset_dir == tmp_path / "a"


def test_output_and_asset_dirs_from_env_and_overrides(monkeypatch, tmp_path):
    monkeypatch.setenv("KIWIBEAT_OUTPUT_ROOT", str(tmp_path / "env_out"))
    cfg = load_config()
    assert cfg.asset_dir == tmp_path / "env_out" / "assets"
    cfg = load_config({"output_root": tmp_path / "over"})
    assert cfg.asset_dir == tmp_path / "over" / "assets"   # follows the final output root
    monkeypatch.setenv("KIWIBEAT_ASSET_DIR", str(tmp_path / "store"))
    assert load_config({"output_root": tmp_path / "over"}).asset_dir == Path(tmp_path / "store")
    monkeypatch.setenv("KIWIBEAT_ALLOW_FILE_URLS", "0")
    assert load_config().allow_file_urls is False


def test_generic_settings_renamed(monkeypatch):
    for name, value in {
        "KIWIBEAT_RETRIEVE_IMAGES": "1", "KIWIBEAT_RETRIEVE_TOPK": "3", "KIWIBEAT_LOTTIE_IMAGE_MODE": "base64",
        "KIWIBEAT_ALPHA_BLEED": "0", "KIWIBEAT_LAYER_COUNT_HINT": "0", "KIWIBEAT_ALLOW_LLM_SVG": "1",
    }.items():
        monkeypatch.setenv(name, value)
    cfg = load_config()
    assert (cfg.retrieve_images, cfg.retrieve_topk, cfg.lottie_image_mode) == (True, 3, "base64")
    assert (cfg.alpha_bleed, cfg.layer_count_hint, cfg.allow_llm_svg) == (False, False, True)
    for name in ("KIWIBEAT_RETRIEVE_IMAGES", "KIWIBEAT_RETRIEVE_TOPK"):
        monkeypatch.delenv(name)
    assert load_config().retrieve_images is False


# --- review fixes: model overrides, provider choices -------------------------------------

def test_model_overrides_update_the_env_provider(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.example/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    cfg = load_config({"default_animator_model": "model-n", "model_name": "model-n",
                       "fallback_animator_models": ("model-f",), "default_general_model": "model-v"})
    assert _provider(cfg).models == ["model-n", "model-f", "model-v"]
    assert cfg.fallback_animator_model == "model-f"
    require_llm_ready(cfg)
    # No KIWIBEAT_MODEL in env: the override alone names the model.
    monkeypatch.delenv("KIWIBEAT_MODEL")
    cfg = load_config({"default_animator_model": "model-n"})
    assert _provider(cfg).models == ["model-n"] and _provider(cfg).url.endswith("/chat/completions")
    require_llm_ready(cfg)


def test_model_overrides_never_fail_without_an_endpoint():
    cfg = load_config({"default_animator_model": "model-n"})
    assert _provider(cfg).models == ["model-n"] and _provider(cfg).url == ""
    with pytest.raises(AgentError, match="KIWIBEAT_LLM_BASE_URL"):
        require_llm_ready(cfg)


def test_explicit_providers_in_overrides_are_kept(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setenv("KIWIBEAT_MODEL", "model-a")
    own = LLMProviderConfig(name="own", url="https://own.example/v1/chat/completions", models=["m"], tokens=["k"])
    cfg = load_config({"llm_providers": [own], "default_animator_model": "m"})
    assert cfg.llm_providers == [own]


@pytest.mark.parametrize("field, value", [("token_limit_field", "max_token"), ("image_mode", "base64")])
def test_code_built_provider_with_an_unknown_choice_is_config_invalid(field, value):
    with pytest.raises(AgentError, match=field) as caught:
        LLMProviderConfig(name="test", url="https://llm.example/v1/chat/completions", **{field: value})
    assert caught.value.config_invalid is True
    assert describe_failure(caught.value)["error_code"] == "CONFIG_INVALID"
