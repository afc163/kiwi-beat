"""Centralized agent configuration. Priority: overrides > env > defaults.

One OpenAI-compatible model endpoint (plus, optionally, a separate one for
the vision model), configured from ``KIWIBEAT_*`` (or ``OPENAI_*``)
environment variables by ``load_config()``, or built in code as
``AgentConfig(llm_providers=[LLMProviderConfig(...)], ...)``.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit

from .core.errors import AgentError

logger = logging.getLogger(__name__)


_AGENT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _AGENT_DIR.parent

DEFAULT_PROMPT_TEXT_ONLY = _AGENT_DIR / "prompts" / "dsl_gen_text_only.txt"
DEFAULT_PROMPT_WITH_LAYERS = _AGENT_DIR / "prompts" / "dsl_gen_with_layers.txt"
DEFAULT_PROMPT_DSL_EDIT = _AGENT_DIR / "prompts" / "dsl_edit.txt"
DEFAULT_PROMPT_DSL_LAYER_EDIT = _AGENT_DIR / "prompts" / "dsl_layer_edit.txt"
DEFAULT_OUTPUT_DIR_NAME = "kiwibeat_output"

# Output-token limit sent when a token-limit field is configured.
DEFAULT_MAX_TOKENS = 32768
_MAX_TOKENS_RANGE = (1024, 262144)
DEFAULT_CONNECT_TIMEOUT = 30.0
DEFAULT_READ_TIMEOUT = 180.0
DEFAULT_VALIDATION_RETRIES = 1
# Animator/DSL resilience (generate_dsl only; see llm/client.py).
DEFAULT_LLM_RATE_LIMIT_RETRIES = 2
DEFAULT_LLM_RATE_LIMIT_BACKOFF_SECONDS = (5.0, 15.0)
DEFAULT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS = 30.0
DEFAULT_LLM_TRUNCATION_RETRIES = 1
# Overall cap per generate_dsl on same-model retries (network, 429, truncation)
# across the whole animator chain. Each model is additionally bounded by its
# own allowance (1 call + its network retries + its 429 retries); switching
# token or model is never capped, only the deadline blocks it.
DEFAULT_LLM_MAX_CALLS_PER_REQUEST = 8
# Request deadline (see deadline.py).
DEFAULT_REQUEST_BUDGET_SECONDS = 600.0
DEFAULT_POSTPROCESS_RESERVE_SECONDS = 60.0
DEFAULT_MIN_ATTEMPT_SECONDS = 90.0
_LLM_RATE_LIMIT_RETRIES_RANGE = (0, 5)
_LLM_TRUNCATION_RETRIES_RANGE = (0, 2)
_LLM_MAX_CALLS_PER_REQUEST_RANGE = (1, 10)
DEFAULT_RETRIEVE_TOPK = 1
DEFAULT_LOTTIE_IMAGE_MODE = "url"
# Edit pipeline: max char length of the base DSL embedded into the edit prompt.
# Guards against blowing the context window when base_dsl has many inline SVGs.
DEFAULT_MAX_BASE_DSL_CHARS = 200_000

# --- Model endpoint -----------------------------------------------------------
DEFAULT_PROVIDER_NAME = "default"
# The provider load_config() builds from KIWIBEAT_VISION_BASE_URL /
# KIWIBEAT_VISION_API_KEY (vision_only).
VISION_PROVIDER_NAME = "vision"
TOKEN_LIMIT_FIELDS = ("none", "max_tokens", "max_completion_tokens")
IMAGE_MODES = ("inline", "url")
DEFAULT_REQUEST_ID_HEADER = "x-request-id"
DEFAULT_NETWORK_RETRIES = 1
_NETWORK_RETRIES_RANGE = (0, 3)

# --- Layer splitter -----------------------------------------------------------
# Built-in splitter implementations (KIWIBEAT_SPLITTER): the test stub and the
# public adapters, whose KIWIBEAT_SPLIT_* settings (API key, base URL, model,
# timeout) are read by kiwibeat.splitter.settings. Any other splitter is
# passed to run(..., splitter=...).
SPLITTER_IMPLS = ("mock", "gemini", "ming")


@dataclass(frozen=True)
class LLMProviderConfig:
    """One OpenAI-compatible chat-completions endpoint.

    ``url`` is the full ``.../chat/completions`` URL; ``tokens`` are Bearer
    keys tried in order. Nothing is added to a request because of a model
    name: provider-specific options (thinking, temperature, ...) go into
    ``extra_body`` (or ``vision_extra_body`` for layer-summary calls).
    """

    name: str
    url: str
    models: List[str] = field(default_factory=list)
    tokens: List[str] = field(default_factory=list)
    stream: bool = True
    # True: system and user messages are content-block lists; False: plain
    # strings, except a user message with images (always blocks).
    content_blocks: bool = False
    extra_headers: Dict[str, str] = field(default_factory=dict)
    # Retries before the first response data on non-4xx network errors.
    initial_network_retries: int = DEFAULT_NETWORK_RETRIES
    # Merged into the top level of every request body (overrides built fields).
    extra_body: Dict[str, Any] = field(default_factory=dict)
    # Used instead of extra_body for task="general" (layer summaries) when not
    # None; {} sends nothing extra.
    vision_extra_body: Optional[Dict[str, Any]] = None
    # "none" (no token limit is sent), "max_tokens" or "max_completion_tokens".
    token_limit_field: str = "none"
    # Ask for usage in the stream (stream_options.include_usage); stream only.
    stream_usage: bool = False
    # "inline": images are downloaded and sent as base64 data URIs; "url":
    # http(s) image URLs are sent as they are. data: URIs always pass through
    # and file:// images are always read locally and inlined.
    image_mode: str = "inline"
    # Response header copied into last_call_meta["trace_id"].
    request_id_header: str = DEFAULT_REQUEST_ID_HEADER
    # True: serves only the vision (layer-summary, task="general") calls. For
    # those it is tried before the other providers; animator calls never use
    # it (see ``routed_providers``).
    vision_only: bool = False

    def __post_init__(self) -> None:
        # A misspelt choice would otherwise silently change the request.
        if self.token_limit_field not in TOKEN_LIMIT_FIELDS:
            raise _config_invalid(
                f"LLMProviderConfig.token_limit_field={self.token_limit_field!r} is not one of "
                f"{list(TOKEN_LIMIT_FIELDS)}"
            )
        if self.image_mode not in IMAGE_MODES:
            raise _config_invalid(
                f"LLMProviderConfig.image_mode={self.image_mode!r} is not one of {list(IMAGE_MODES)}"
            )

    def has_auth(self) -> bool:
        return bool(self.tokens)


DEFAULT_LAYER_ENRICH_WORKERS = 4
_LAYER_ENRICH_WORKERS_RANGE = (1, 16)


@dataclass(frozen=True)
class AgentConfig:
    llm_providers: List[LLMProviderConfig] = field(default_factory=list)

    # Model names; empty by default (load_config() fills them from env).
    # The animator model is default_animator_model or model_name; the
    # general (vision) model is default_general_model, else the animator model.
    model_name: str = ""
    default_general_model: str = ""
    default_animator_model: str = ""
    # First animator fallback, kept for backward compatibility; the client uses
    # ``fallback_animator_models`` (the full ordered chain after the primary)
    # and only falls back to this field when that tuple is empty.
    fallback_animator_model: str = ""
    fallback_animator_models: tuple = ()
    fallback_general_model: str = ""
    # Output-token limit, sent only when the provider's token_limit_field is
    # not "none".
    max_tokens: int = DEFAULT_MAX_TOKENS
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT
    read_timeout: float = DEFAULT_READ_TIMEOUT
    first_byte_timeout_seconds: float = 300.0
    stream_idle_timeout_seconds: float = 180.0
    stream_break_retry: bool = False
    # Tells the model how many layers to keep. KIWIBEAT_LAYER_COUNT_HINT=0
    # turns it off.
    layer_count_hint: bool = True
    # Generation answers in which no layer moves are a validation failure
    # (retried with feedback; a still answer is returned with an
    # animation_missing warning when nothing better comes).
    motion_check: bool = True
    # Requested-layout offset repair (core/validators/layout_offset.py) for
    # layer_urls / particle requests with layer_positions: "repair" (default)
    # shifts the position tracks of layers whose anchor and position the model
    # paired the wrong way (or wrote in canvas coordinates inside a translated
    # group) and returns the layer_positions_corrected warning; "log" only
    # logs what it would change; "off" skips it. Any other value reads as
    # "repair". KIWIBEAT_LAYOUT_OFFSET_MODE.
    layout_offset_mode: str = "repair"
    # Siblings sharing a position z get distinct values in every pipeline's
    # output, keeping the converter's order (core/validators/z_order.py).
    # KIWIBEAT_SEPARATE_TIED_Z=0 turns it off.
    separate_tied_z: bool = True
    # Last step of every pipeline's output: rewrite what design-bridge rejects
    # but means the same here (core/bridge_compat.py). KIWIBEAT_BRIDGE_COMPAT=0
    # turns it off (a service whose own converter reads the DSL as it is).
    bridge_compat: bool = True
    # layer_urls requests keep the bottom-to-top order of layer_urls unless
    # they pass preserve_layer_order=false. KIWIBEAT_PRESERVE_LAYER_ORDER=0
    # ignores the request field everywhere.
    preserve_layer_order: bool = True
    # The model may draw source=llm_svg layers (asset.svg). Off by default:
    # every pipeline except text_only (exempt) uses the SVG-free prompts
    # (prompts/no_llm_svg.py; one solid-colour rect is the only drawing
    # allowed) and drops or restores SVG layers the model still writes, plus
    # glyph stand-in texts (core/validators/llm_svg_guard.py).
    # KIWIBEAT_ALLOW_LLM_SVG=1 restores the earlier prompts and behaviour.
    allow_llm_svg: bool = False
    validation_retries: int = DEFAULT_VALIDATION_RETRIES
    # HTTP 429 handling inside one generate_dsl call: retries on the same
    # provider/token, waiting Retry-After (seconds or HTTP-date) when present,
    # else the backoff step for that retry; every wait is capped and jittered.
    llm_rate_limit_retries: int = DEFAULT_LLM_RATE_LIMIT_RETRIES
    llm_rate_limit_backoff_seconds: tuple = DEFAULT_LLM_RATE_LIMIT_BACKOFF_SECONDS
    llm_rate_limit_max_wait_seconds: float = DEFAULT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS
    # Re-asks after a stream that ended with no finish_reason and unclosed
    # JSON. A "length"/"max_tokens" stop is never retried. Truncation and
    # optional stream-break recovery share one slot per generate_dsl.
    llm_truncation_retries: int = DEFAULT_LLM_TRUNCATION_RETRIES
    # Overall cap on model calls in one generate_dsl call (all animator models
    # together) that same-target retries (network before first data, 429
    # backoff, truncation, stream-break recovery) may not exceed. Moving to another token
    # or the next fallback model is not capped. Per model, 429 retries are only
    # spent on the last model of the chain; earlier models switch immediately.
    llm_max_calls_per_request: int = DEFAULT_LLM_MAX_CALLS_PER_REQUEST
    # Parallel per-layer enrichment (image size + vision summary) in the
    # layer_urls / ref-image pipelines. 1 = the old strictly sequential loop.
    layer_enrich_workers: int = DEFAULT_LAYER_ENRICH_WORKERS
    # Request time budget shared by every generate_dsl caller (deadline.py).
    # The model-call deadline is budget start + request_budget_seconds -
    # postprocess_reserve_seconds; no model call starts with less than
    # min_attempt_seconds left, and a running stream is cut at the deadline.
    request_budget_seconds: float = DEFAULT_REQUEST_BUDGET_SECONDS
    # Time kept free after the pipeline returns, for output upload and
    # response building by the caller.
    postprocess_reserve_seconds: float = DEFAULT_POSTPROCESS_RESERVE_SECONDS
    # Minimum time left before the deadline for a model call to start. A fixed
    # floor, never derived from the previous attempt's duration (a lazy short
    # output takes ~7 s, a full big-poster answer minutes).
    min_attempt_seconds: float = DEFAULT_MIN_ATTEMPT_SECONDS
    # Per-request ``timeout_seconds`` from the caller. Replaces the budget for
    # that request, clamped to [MIN_REQUEST_TIMEOUT_SECONDS, budget]; None =
    # not given.
    request_timeout_seconds: Optional[float] = None
    # Legacy particle-only aliases: when set (not None) they replace
    # request_budget_seconds / postprocess_reserve_seconds for the
    # with_particle_effects pipeline.
    particle_retry_budget_seconds: Optional[float] = None
    particle_postprocess_reserve_seconds: Optional[float] = None
    # Optional time.monotonic() of request receipt, supplied per request by the
    # caller so the budget counts from the real request start instead of
    # pipeline start. None falls back to pipeline start.
    request_started_monotonic: Optional[float] = None

    # Built-in splitter for reference images: None (none; inject one through
    # run(..., splitter=...)), "mock", "gemini" or "ming". KIWIBEAT_SPLITTER.
    splitter_impl: Optional[str] = None

    # Debug output (run directories) and, through asset_dir, the local image
    # store used when no image uploader is configured.
    output_root: Path = field(default_factory=lambda: Path.cwd() / DEFAULT_OUTPUT_DIR_NAME)
    # Folder of the local image store; None derives output_root / "assets".
    asset_dir: Optional[Path] = None
    # file:// URLs (local files) are accepted in requests and read by the
    # image / base-DSL readers. A service that accepts untrusted requests
    # turns this off. KIWIBEAT_ALLOW_FILE_URLS.
    allow_file_urls: bool = True
    prompt_text_only: Path = DEFAULT_PROMPT_TEXT_ONLY
    prompt_with_layers: Path = DEFAULT_PROMPT_WITH_LAYERS
    prompt_dsl_edit: Path = DEFAULT_PROMPT_DSL_EDIT
    prompt_dsl_layer_edit: Path = DEFAULT_PROMPT_DSL_LAYER_EDIT
    max_base_dsl_chars: int = DEFAULT_MAX_BASE_DSL_CHARS

    retrieve_images: bool = False
    retrieve_topk: int = DEFAULT_RETRIEVE_TOPK
    lottie_image_mode: str = DEFAULT_LOTTIE_IMAGE_MODE
    alpha_bleed: bool = True

    def __post_init__(self) -> None:
        if self.asset_dir is None and self.output_root is not None:
            object.__setattr__(self, "asset_dir", Path(self.output_root) / "assets")


def _config_invalid(message: str) -> AgentError:
    """A ``CONFIG_INVALID`` failure: a plain AgentError marked ``config_invalid``."""
    error = AgentError(message)
    error.config_invalid = True
    return error


def _not_configured(message: str) -> AgentError:
    """A ``MODEL_NOT_CONFIGURED`` failure: a plain AgentError marked ``not_configured``."""
    error = AgentError(message)
    error.not_configured = True
    return error


def _split_csv(raw: str) -> List[str]:
    return [item.strip() for item in (raw or "").split(",") if item.strip()]


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _json_object_env(name: str) -> Optional[Dict[str, Any]]:
    """A JSON object from env ``name``; None when unset or blank."""
    raw = _env(name)
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise _config_invalid(f"{name} is not valid JSON: {exc.msg}") from None
    if not isinstance(value, dict):
        raise _config_invalid(f"{name} must be a JSON object, not {type(value).__name__}")
    return value


def _choice_env(name: str, choices, default: str) -> str:
    raw = _env(name)
    if not raw:
        return default
    value = raw.lower()
    if value not in choices:
        raise _config_invalid(f"{name}={raw!r} is not one of {list(choices)}")
    return value


def _normalize_chat_completions_url(raw: str) -> str:
    """Accept either an OpenAI base URL or a full chat-completions endpoint.

    Only the path decides: ``/chat/completions`` is appended to it unless it
    already ends with it; a query string and a fragment stay after the path
    (``https://gw.example.com/v1?key=k`` ->
    ``https://gw.example.com/v1/chat/completions?key=k``).
    """
    url = (raw or "").strip()
    if not url:
        return url
    try:
        parts = urlsplit(url)
    except ValueError:
        # Neither the URL nor the parser's message (it may quote the host
        # part) is echoed: the URL may carry a key.
        raise _config_invalid("the model base URL is not a valid URL") from None
    path = parts.path.rstrip("/")
    if not path.endswith("/chat/completions"):
        path = f"{path}/chat/completions"
    return urlunsplit(parts._replace(path=path))


def _headers_env(name: str) -> Dict[str, str]:
    value = _json_object_env(name) or {}
    bad = [key for key, item in value.items() if not isinstance(item, str)]
    if bad:
        raise _config_invalid(f"{name}: header values must be strings (keys {sorted(bad)})")
    return dict(value)


def _parse_fallback_models(raw) -> tuple:
    """KIWIBEAT_FALLBACK_MODELS: a comma list, in order; unset, blank or
    "none" (any case) means no fallback."""
    value = (raw or "").strip()
    if not value or value.lower() == "none":
        return ()
    return tuple(dict.fromkeys(_split_csv(value)))


def _main_endpoint_env() -> Tuple[str, List[str]]:
    """``(base URL, keys)`` of the main endpoint as set in the environment."""
    return (
        _env("KIWIBEAT_LLM_BASE_URL") or _env("OPENAI_BASE_URL"),
        _split_csv(_env("KIWIBEAT_LLM_API_KEY") or _env("OPENAI_API_KEY")),
    )


def _vision_endpoint_env() -> Optional[Tuple[str, List[str]]]:
    """``(base URL, keys)`` of the separate vision endpoint, or None when
    neither KIWIBEAT_VISION_BASE_URL nor KIWIBEAT_VISION_API_KEY is set. Each
    one that is unset falls back to the main endpoint's value on its own."""
    own_url = _env("KIWIBEAT_VISION_BASE_URL")
    own_tokens = _split_csv(_env("KIWIBEAT_VISION_API_KEY"))
    if not (own_url or own_tokens):
        return None
    url, tokens = _main_endpoint_env()
    return own_url or url, own_tokens or tokens


def _env_role_models() -> Tuple[List[str], List[str]]:
    """``(animator models, vision models)`` the KIWIBEAT_*MODEL* variables
    name; the vision model is the animator model unless KIWIBEAT_VISION_MODEL
    is set (as the client picks it)."""
    animator = _env("KIWIBEAT_MODEL")
    fallbacks = _parse_fallback_models(os.environ.get("KIWIBEAT_FALLBACK_MODELS"))
    return (
        _model_union(animator, *fallbacks),
        _model_union(_env("KIWIBEAT_VISION_MODEL") or animator, _env("KIWIBEAT_VISION_FALLBACK_MODEL")),
    )


def _provider_options_env() -> Dict[str, Any]:
    """The LLMProviderConfig options of both endpoints (KIWIBEAT_LLM_* and
    KIWIBEAT_VISION_EXTRA_BODY); an invalid value raises a ``CONFIG_INVALID``
    AgentError."""
    extra_body = _json_object_env("KIWIBEAT_LLM_EXTRA_BODY") or {}
    vision_extra_body = _json_object_env("KIWIBEAT_VISION_EXTRA_BODY")
    extra_headers = _headers_env("KIWIBEAT_LLM_HEADERS")
    default_limit_field = "max_tokens" if _env("KIWIBEAT_MAX_TOKENS") else "none"
    token_limit_field = _choice_env("KIWIBEAT_LLM_TOKEN_LIMIT_FIELD", TOKEN_LIMIT_FIELDS, default_limit_field)
    image_mode = _choice_env("KIWIBEAT_LLM_IMAGE_MODE", IMAGE_MODES, "inline")
    return dict(
        stream=_env_flag("KIWIBEAT_LLM_STREAM", default=True),
        content_blocks=_env_flag("KIWIBEAT_LLM_CONTENT_BLOCKS", default=False),
        extra_headers=extra_headers,
        initial_network_retries=_clamp_int(
            os.environ.get("KIWIBEAT_LLM_NETWORK_RETRIES"), DEFAULT_NETWORK_RETRIES, *_NETWORK_RETRIES_RANGE,
        ),
        extra_body=extra_body,
        vision_extra_body=vision_extra_body,
        token_limit_field=token_limit_field,
        stream_usage=_env_flag("KIWIBEAT_LLM_STREAM_USAGE", default=False),
        image_mode=image_mode,
        request_id_header=_env("KIWIBEAT_LLM_REQUEST_ID_HEADER") or DEFAULT_REQUEST_ID_HEADER,
    )


def _load_llm_provider(models: Optional[List[str]] = None) -> Optional[LLMProviderConfig]:
    """The ``default`` provider from env, or None when none of URL, key and
    model is set. Never fails because URL, key or model is missing
    (``require_llm_ready`` reports that); invalid values of the other
    variables raise a ``CONFIG_INVALID`` AgentError. ``models`` replaces the
    model list derived from the KIWIBEAT_*MODEL* variables (used when
    ``load_config`` overrides change the model fields). With a separate
    vision endpoint (``_load_vision_provider``) it lists only the animator
    models."""
    url, tokens = _main_endpoint_env()
    if models is None:
        if _vision_endpoint_env() is not None:
            models = _env_role_models()[0]
        else:
            fallbacks = _parse_fallback_models(os.environ.get("KIWIBEAT_FALLBACK_MODELS"))
            models = _model_union(
                _env("KIWIBEAT_MODEL"), *fallbacks,
                _env("KIWIBEAT_VISION_MODEL"), _env("KIWIBEAT_VISION_FALLBACK_MODEL"),
            )

    # Validated even when no provider is built, so a typo never goes unnoticed.
    options = _provider_options_env()

    if not (url or tokens or models):
        return None
    return LLMProviderConfig(
        name=DEFAULT_PROVIDER_NAME,
        url=_normalize_chat_completions_url(url),
        models=models,
        tokens=tokens,
        **options,
    )


_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> Optional[Tuple[str, str, Optional[int]]]:
    """``(scheme, host, port)`` of ``url``, or None when it has none."""
    try:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        port = parts.port or _DEFAULT_PORTS.get(scheme)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    return (scheme, host, port) if scheme and host else None


def _load_vision_provider(models: Optional[List[str]] = None) -> Optional[LLMProviderConfig]:
    """The ``vision`` provider (``vision_only``: it serves only the vision
    calls) from env, or None when neither KIWIBEAT_VISION_BASE_URL nor
    KIWIBEAT_VISION_API_KEY is set. URL and keys each fall back to the main
    endpoint's; the URL is normalized like the main one. It lists the vision
    model (KIWIBEAT_VISION_MODEL, else KIWIBEAT_MODEL) and
    KIWIBEAT_VISION_FALLBACK_MODEL; ``models`` replaces that list (as in
    ``_load_llm_provider``). Every other option is the main endpoint's, with
    one exception: KIWIBEAT_LLM_HEADERS are left out when the vision URL is on
    another scheme, host or port than KIWIBEAT_LLM_BASE_URL, so a header that
    authenticates at the main endpoint never reaches another server."""
    endpoint = _vision_endpoint_env()
    if endpoint is None:
        return None
    raw_url, tokens = endpoint
    url = _normalize_chat_completions_url(raw_url)
    if models is None:
        models = _env_role_models()[1]
    options = _provider_options_env()
    main_url = _main_endpoint_env()[0]
    if main_url:
        main_url = _normalize_chat_completions_url(main_url)
        origin = _origin(url)
        if url != main_url and (origin is None or origin != _origin(main_url)):
            options["extra_headers"] = {}
    return LLMProviderConfig(
        name=VISION_PROVIDER_NAME,
        url=url,
        models=models,
        tokens=tokens,
        vision_only=True,
        **options,
    )


def _model_union(*names: str) -> List[str]:
    """Non-empty model names, de-duplicated, in order."""
    return [name for name in dict.fromkeys(names) if name]


# AgentConfig fields that name models; overriding one rebuilds the default
# provider's model list (unless llm_providers is overridden too).
_MODEL_FIELDS = (
    "model_name", "default_animator_model", "default_general_model",
    "fallback_animator_model", "fallback_animator_models", "fallback_general_model",
)


def _configured_fallbacks(values: Dict[str, Any]) -> tuple:
    fallbacks = tuple(values.get("fallback_animator_models") or ())
    if not fallbacks and values.get("fallback_animator_model"):
        fallbacks = (values["fallback_animator_model"],)
    return fallbacks


def _configured_models(values: Dict[str, Any]) -> List[str]:
    """Every model the merged config fields name: animator, fallbacks, vision, vision fallback."""
    return _model_union(
        values.get("default_animator_model") or "", values.get("model_name") or "",
        *_configured_fallbacks(values),
        values.get("default_general_model") or "", values.get("fallback_general_model") or "",
    )


def _configured_role_models(values: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """``(animator models, vision models)`` the merged config fields name
    (``_env_role_models`` for the fields)."""
    animator = values.get("default_animator_model") or values.get("model_name") or ""
    return (
        _model_union(values.get("default_animator_model") or "", values.get("model_name") or "",
                     *_configured_fallbacks(values)),
        _model_union(values.get("default_general_model") or animator, values.get("fallback_general_model") or ""),
    )


def _env_providers(values: Optional[Dict[str, Any]] = None) -> List[LLMProviderConfig]:
    """The providers built from env: ``default`` and, with
    KIWIBEAT_VISION_BASE_URL / KIWIBEAT_VISION_API_KEY, ``vision`` after it.
    ``values`` (merged config fields) replaces the model lists the
    KIWIBEAT_*MODEL* variables give."""
    if values is None:
        providers = [_load_llm_provider(), _load_vision_provider()]
    elif _vision_endpoint_env() is None:
        providers = [_load_llm_provider(models=_configured_models(values))]
    else:
        animator, vision = _configured_role_models(values)
        providers = [_load_llm_provider(models=animator), _load_vision_provider(models=vision)]
    return [provider for provider in providers if provider is not None]


def routed_providers(providers: List[LLMProviderConfig], *, vision: bool) -> List[LLMProviderConfig]:
    """The providers a model call may use, in the order they are searched for
    the model: for a vision call (task "general") the ``vision_only`` ones
    first, then the others; for an animator call only the others. The first
    provider that lists the model serves it (``require_llm_ready`` and the
    client route the same way)."""
    general = [provider for provider in providers or [] if not getattr(provider, "vision_only", False)]
    if not vision:
        return general
    return [provider for provider in providers or [] if getattr(provider, "vision_only", False)] + general


def _all_models(providers: List[LLMProviderConfig]) -> List[str]:
    out: List[str] = []
    seen = set()
    for provider in providers:
        for model in provider.models:
            if model not in seen:
                out.append(model)
                seen.add(model)
    return out


def load_config(overrides: Optional[dict] = None) -> AgentConfig:
    """Build an AgentConfig from env vars, then apply dict overrides on top.

    Model endpoint (one provider named "default"; built when at least one of
    URL, key and model is set, and never failing because one is missing):
      KIWIBEAT_LLM_BASE_URL (or OPENAI_BASE_URL): base URL; "/chat/completions"
        is appended to its path unless already there (a query string is kept)
      KIWIBEAT_LLM_API_KEY (or OPENAI_API_KEY): key, or a comma list tried in order
      KIWIBEAT_MODEL: animator (DSL) model
      KIWIBEAT_FALLBACK_MODELS: comma list of animator fallbacks ("none" = none)
      KIWIBEAT_VISION_MODEL: layer-summary model (empty: the animator model)
      KIWIBEAT_VISION_FALLBACK_MODEL
      KIWIBEAT_LLM_EXTRA_BODY / KIWIBEAT_VISION_EXTRA_BODY / KIWIBEAT_LLM_HEADERS: JSON objects
      KIWIBEAT_LLM_STREAM (1), KIWIBEAT_LLM_STREAM_USAGE (0), KIWIBEAT_LLM_CONTENT_BLOCKS (0)
      KIWIBEAT_LLM_TOKEN_LIMIT_FIELD (none | max_tokens | max_completion_tokens;
        default none, or max_tokens when KIWIBEAT_MAX_TOKENS is set)
      KIWIBEAT_MAX_TOKENS (32768, clamped to [1024, 262144]; sent only with a
        token-limit field. Some providers default to small output limits.)
      KIWIBEAT_LLM_IMAGE_MODE (inline | url), KIWIBEAT_LLM_NETWORK_RETRIES (1, [0, 3]),
      KIWIBEAT_LLM_REQUEST_ID_HEADER (x-request-id)

    Optional separate endpoint for the vision model (a second provider named
    "vision", built only when one of the two is set; unset, the vision model
    is served by the "default" provider as above):
      KIWIBEAT_VISION_BASE_URL: base URL of the vision calls (layer summaries
        and the vision fallback); normalized like KIWIBEAT_LLM_BASE_URL;
        unset: the main base URL
      KIWIBEAT_VISION_API_KEY: key or comma list for it; unset: the main key
      With it, "default" lists the animator models only and "vision" the
      vision model (KIWIBEAT_VISION_MODEL, else KIWIBEAT_MODEL) and
      KIWIBEAT_VISION_FALLBACK_MODEL; animator calls never go to "vision".
      The other KIWIBEAT_LLM_* options and KIWIBEAT_VISION_EXTRA_BODY apply
      to it unchanged, except KIWIBEAT_LLM_HEADERS: not sent when the vision
      URL is on another scheme, host or port than KIWIBEAT_LLM_BASE_URL.

    Other settings:
      KIWIBEAT_CONNECT_TIMEOUT (30), KIWIBEAT_READ_TIMEOUT (180),
      KIWIBEAT_FIRST_BYTE_TIMEOUT (300), KIWIBEAT_STREAM_IDLE_TIMEOUT (180),
      KIWIBEAT_STREAM_BREAK_RETRY (0), KIWIBEAT_LAYER_COUNT_HINT (1; 0 turns it off),
      KIWIBEAT_LLM_RATE_LIMIT_RETRIES (2), KIWIBEAT_LLM_RATE_LIMIT_BACKOFF_SECONDS ("5,15"),
      KIWIBEAT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS (30), KIWIBEAT_LLM_TRUNCATION_RETRIES (1),
      KIWIBEAT_LLM_MAX_CALLS_PER_REQUEST (overall cap per generate_dsl, default 8),
      KIWIBEAT_REQUEST_BUDGET_SECONDS (600), KIWIBEAT_POSTPROCESS_RESERVE_SECONDS (60),
      KIWIBEAT_MIN_ATTEMPT_SECONDS (90): request deadline
      KIWIBEAT_MOTION_CHECK, KIWIBEAT_LAYOUT_OFFSET_MODE, KIWIBEAT_SEPARATE_TIED_Z,
      KIWIBEAT_BRIDGE_COMPAT (1), KIWIBEAT_PRESERVE_LAYER_ORDER, KIWIBEAT_ALLOW_LLM_SVG, KIWIBEAT_LAYER_ENRICH_WORKERS,
      KIWIBEAT_OUTPUT_ROOT (./kiwibeat_output), KIWIBEAT_ASSET_DIR (<output root>/assets),
      KIWIBEAT_ALLOW_FILE_URLS (1), KIWIBEAT_SPLITTER (unset, "mock", "gemini" or "ming";
        the public ones read KIWIBEAT_SPLIT_API_KEY / _BASE_URL / _MODEL / _TIMEOUT / _SIZE,
        see kiwibeat.splitter.settings),
      KIWIBEAT_RETRIEVE_IMAGES (0), KIWIBEAT_RETRIEVE_TOPK (1),
      KIWIBEAT_LOTTIE_IMAGE_MODE (url), KIWIBEAT_ALPHA_BLEED (1),
      KIWIBEAT_PROMPT_WITH_LAYERS (experiments only: path of a replacement
        dsl_gen_with_layers prompt; ignored with a warning unless the file exists)

    An invalid JSON object or an unknown enum value raises an AgentError
    marked ``config_invalid`` (error code CONFIG_INVALID).
    """
    providers = _env_providers()
    animator = _env("KIWIBEAT_MODEL")
    fallback_animators = _parse_fallback_models(os.environ.get("KIWIBEAT_FALLBACK_MODELS"))
    fallback_animators = tuple(m for m in fallback_animators if m != animator)

    values: Dict[str, Any] = dict(
        llm_providers=providers,
        model_name=animator,
        default_animator_model=animator,
        default_general_model=_env("KIWIBEAT_VISION_MODEL"),
        fallback_animator_models=fallback_animators,
        fallback_animator_model=fallback_animators[0] if fallback_animators else "",
        fallback_general_model=_env("KIWIBEAT_VISION_FALLBACK_MODEL"),
        max_tokens=_clamp_int(
            os.environ.get("KIWIBEAT_MAX_TOKENS"), DEFAULT_MAX_TOKENS, *_MAX_TOKENS_RANGE,
        ),
        connect_timeout=_parse_positive_float(os.environ.get("KIWIBEAT_CONNECT_TIMEOUT"), DEFAULT_CONNECT_TIMEOUT),
        read_timeout=_parse_positive_float(os.environ.get("KIWIBEAT_READ_TIMEOUT"), DEFAULT_READ_TIMEOUT),
        first_byte_timeout_seconds=_parse_positive_float(os.environ.get("KIWIBEAT_FIRST_BYTE_TIMEOUT"), 300.0),
        stream_idle_timeout_seconds=_parse_positive_float(os.environ.get("KIWIBEAT_STREAM_IDLE_TIMEOUT"), 180.0),
        stream_break_retry=os.environ.get("KIWIBEAT_STREAM_BREAK_RETRY", "0").strip() == "1",
        layer_count_hint=_env_flag("KIWIBEAT_LAYER_COUNT_HINT", default=True),
        motion_check=_env_flag("KIWIBEAT_MOTION_CHECK", default=True),
        layout_offset_mode=_normalize_choice(
            os.environ.get("KIWIBEAT_LAYOUT_OFFSET_MODE"), ("off", "log", "repair"), "repair"),
        separate_tied_z=_env_flag("KIWIBEAT_SEPARATE_TIED_Z", default=True),
        bridge_compat=_env_flag("KIWIBEAT_BRIDGE_COMPAT", default=True),
        preserve_layer_order=_env_flag("KIWIBEAT_PRESERVE_LAYER_ORDER", default=True),
        allow_llm_svg=_env_flag("KIWIBEAT_ALLOW_LLM_SVG", default=False),
        splitter_impl=_splitter_impl_env(os.environ.get("KIWIBEAT_SPLITTER")),
        layer_enrich_workers=_clamp_int(
            os.environ.get("KIWIBEAT_LAYER_ENRICH_WORKERS"),
            DEFAULT_LAYER_ENRICH_WORKERS, *_LAYER_ENRICH_WORKERS_RANGE,
        ),
        llm_rate_limit_retries=_clamp_int(
            os.environ.get("KIWIBEAT_LLM_RATE_LIMIT_RETRIES"),
            DEFAULT_LLM_RATE_LIMIT_RETRIES, *_LLM_RATE_LIMIT_RETRIES_RANGE,
        ),
        llm_rate_limit_backoff_seconds=_parse_backoff_seconds(
            os.environ.get("KIWIBEAT_LLM_RATE_LIMIT_BACKOFF_SECONDS"),
            DEFAULT_LLM_RATE_LIMIT_BACKOFF_SECONDS,
        ),
        llm_rate_limit_max_wait_seconds=_parse_positive_float(
            os.environ.get("KIWIBEAT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS"),
            DEFAULT_LLM_RATE_LIMIT_MAX_WAIT_SECONDS,
        ),
        llm_truncation_retries=_clamp_int(
            os.environ.get("KIWIBEAT_LLM_TRUNCATION_RETRIES"),
            DEFAULT_LLM_TRUNCATION_RETRIES, *_LLM_TRUNCATION_RETRIES_RANGE,
        ),
        llm_max_calls_per_request=_clamp_int(
            os.environ.get("KIWIBEAT_LLM_MAX_CALLS_PER_REQUEST"),
            DEFAULT_LLM_MAX_CALLS_PER_REQUEST, *_LLM_MAX_CALLS_PER_REQUEST_RANGE,
        ),
        request_budget_seconds=_parse_positive_float(
            os.environ.get("KIWIBEAT_REQUEST_BUDGET_SECONDS"), DEFAULT_REQUEST_BUDGET_SECONDS,
        ),
        postprocess_reserve_seconds=_parse_non_negative_float(
            os.environ.get("KIWIBEAT_POSTPROCESS_RESERVE_SECONDS"), DEFAULT_POSTPROCESS_RESERVE_SECONDS,
        ),
        min_attempt_seconds=_parse_non_negative_float(
            os.environ.get("KIWIBEAT_MIN_ATTEMPT_SECONDS"), DEFAULT_MIN_ATTEMPT_SECONDS,
        ),
        allow_file_urls=_env_flag("KIWIBEAT_ALLOW_FILE_URLS", default=True),
        retrieve_images=_env_flag("KIWIBEAT_RETRIEVE_IMAGES", default=False),
        retrieve_topk=_parse_positive_int(
            os.environ.get("KIWIBEAT_RETRIEVE_TOPK", str(DEFAULT_RETRIEVE_TOPK)),
            DEFAULT_RETRIEVE_TOPK,
        ),
        lottie_image_mode=_normalize_lottie_image_mode(
            os.environ.get("KIWIBEAT_LOTTIE_IMAGE_MODE", DEFAULT_LOTTIE_IMAGE_MODE)
        ),
        alpha_bleed=os.environ.get("KIWIBEAT_ALPHA_BLEED", "1").strip().lower()
            not in ("0", "false", "off", "no"),
        prompt_with_layers=_prompt_path_env("KIWIBEAT_PROMPT_WITH_LAYERS", DEFAULT_PROMPT_WITH_LAYERS),
    )
    if _env("KIWIBEAT_OUTPUT_ROOT"):
        values["output_root"] = Path(_env("KIWIBEAT_OUTPUT_ROOT"))
    if _env("KIWIBEAT_ASSET_DIR"):
        values["asset_dir"] = Path(_env("KIWIBEAT_ASSET_DIR"))
    if overrides:
        clean_overrides = {k: v for k, v in overrides.items() if v is not None}
        unknown = sorted(set(clean_overrides) - {f.name for f in fields(AgentConfig)})
        if unknown:
            raise TypeError(f"load_config: unknown AgentConfig fields {unknown}")
        if "retrieve_topk" in clean_overrides:
            clean_overrides["retrieve_topk"] = _parse_positive_int(
                str(clean_overrides["retrieve_topk"]),
                DEFAULT_RETRIEVE_TOPK,
            )
        if "lottie_image_mode" in clean_overrides:
            clean_overrides["lottie_image_mode"] = _normalize_lottie_image_mode(
                str(clean_overrides["lottie_image_mode"])
            )
        if "splitter_impl" in clean_overrides:
            clean_overrides["splitter_impl"] = _splitter_impl_value(
                clean_overrides["splitter_impl"], "splitter_impl"
            )
        if "layer_enrich_workers" in clean_overrides:
            clean_overrides["layer_enrich_workers"] = _clamp_int(
                clean_overrides["layer_enrich_workers"],
                DEFAULT_LAYER_ENRICH_WORKERS, *_LAYER_ENRICH_WORKERS_RANGE,
            )
        if "fallback_animator_models" in clean_overrides:
            chain = tuple(clean_overrides["fallback_animator_models"])
            clean_overrides["fallback_animator_models"] = chain
            clean_overrides.setdefault("fallback_animator_model", chain[0] if chain else "")
        elif "fallback_animator_model" in clean_overrides:
            single = str(clean_overrides["fallback_animator_model"]).strip()
            clean_overrides["fallback_animator_models"] = (single,) if single else ()
        values.update(clean_overrides)
        if "llm_providers" not in clean_overrides and set(_MODEL_FIELDS) & set(clean_overrides):
            # The env providers must list the models the overrides name.
            values["llm_providers"] = _env_providers(values)
    # Built once, so a derived asset_dir follows the final output_root.
    return AgentConfig(**values)


def _prompt_path_env(name: str, default: Path) -> Path:
    """Experiment-only prompt override: an existing file (relative paths: cwd,
    then the project root); anything else is ignored with a warning."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    for path in (Path(raw), _PROJECT_ROOT / raw):
        if path.is_file():
            return path.resolve()
    logger.warning("%s=%s is not an existing file; ignored, using the default prompt %s", name, raw, default)
    return default


def _normalize_lottie_image_mode(raw: str) -> str:
    value = (raw or DEFAULT_LOTTIE_IMAGE_MODE).strip().lower()
    if value in ("url", "external"):
        return "url"
    return "base64"


def _normalize_choice(raw, valid_values, default):
    value = (str(raw) if raw is not None else "").strip().lower()
    return value if value in valid_values else default


def _parse_positive_int(raw: str, default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _parse_positive_float(raw, default: float, minimum: float = 0.0) -> float:
    """Parse float; values <= 0 or below ``minimum`` fall back to ``default``."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value <= 0 or value < minimum:
        return default
    return value


def _parse_non_negative_float(raw, default: float) -> float:
    """Finite float >= 0; anything else (unset, negative, nan/inf) -> ``default``."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value) or value < 0:
        return default
    return value


def _parse_backoff_seconds(raw, default: tuple) -> tuple:
    """Comma-separated non-negative seconds, e.g. "5,15"; anything invalid
    falls back to ``default`` as a whole."""
    if raw is None or not str(raw).strip():
        return default
    try:
        values = tuple(float(item) for item in _split_csv(str(raw)))
    except ValueError:
        return default
    if not values or any(not (0.0 <= value < float("inf")) for value in values):
        return default
    return values


def _clamp_int(raw, default: int, lo: int, hi: int) -> int:
    """Parse int and clamp to [lo, hi]; fall back to default on parse failure."""
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, value))


def _splitter_impl_value(raw, name: str) -> Optional[str]:
    """None (no built-in splitter) or one of SPLITTER_IMPLS; anything else is
    a CONFIG_INVALID error."""
    value = (str(raw) if raw is not None else "").strip().lower()
    if not value:
        return None
    if value not in SPLITTER_IMPLS:
        raise _config_invalid(
            f"{name}={raw!r}: the built-in splitters are {', '.join(repr(v) for v in SPLITTER_IMPLS)}; "
            "pass any other splitter to run(..., splitter=...)"
        )
    return value


def _splitter_impl_env(raw) -> Optional[str]:
    return _splitter_impl_value(raw, "KIWIBEAT_SPLITTER")


def _env_flag(name: str, *, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def require_llm_ready(cfg: AgentConfig, *, animator: bool = True) -> None:
    """Fail before any model call when the config cannot reach a model.

    Raises an AgentError marked ``not_configured`` (error code
    MODEL_NOT_CONFIGURED) when there is no provider, no animator model, a
    model (animator, fallbacks, vision, vision fallback) that no provider
    lists, or a provider serving one of them without a URL or an API key.
    Each model is looked up the way the client routes its calls
    (``routed_providers``). ``animator=False`` checks only the vision model
    (the animator model when no vision model is set) and its fallback: for
    callers that make vision calls only (``kiwibeat enrich``).
    """
    providers = list(cfg.llm_providers or [])
    if not providers:
        raise _not_configured(
            "No model endpoint is configured: set KIWIBEAT_LLM_BASE_URL (or OPENAI_BASE_URL), "
            "KIWIBEAT_LLM_API_KEY (or OPENAI_API_KEY) and KIWIBEAT_MODEL"
        )
    animator_model = cfg.default_animator_model or cfg.model_name
    wanted = []
    if animator:
        if not animator_model:
            raise _not_configured("No model is configured: set KIWIBEAT_MODEL")
        fallbacks = tuple(cfg.fallback_animator_models or ())
        if not fallbacks and cfg.fallback_animator_model:
            fallbacks = (cfg.fallback_animator_model,)
        wanted += [
            ("animator model (KIWIBEAT_MODEL)", animator_model, False),
            *(("animator fallback (KIWIBEAT_FALLBACK_MODELS)", m, False) for m in fallbacks),
        ]
    vision_model = cfg.default_general_model or animator_model
    if not vision_model:
        raise _not_configured("No vision model is configured: set KIWIBEAT_VISION_MODEL (or KIWIBEAT_MODEL)")
    wanted += [
        ("vision model (KIWIBEAT_VISION_MODEL)" if cfg.default_general_model
         else "vision model (KIWIBEAT_MODEL; KIWIBEAT_VISION_MODEL is unset)", vision_model, True),
        ("vision fallback (KIWIBEAT_VISION_FALLBACK_MODEL)", cfg.fallback_general_model, True),
    ]
    for role, model, vision in wanted:
        if not model:
            continue
        provider = next((p for p in routed_providers(providers, vision=vision) if model in p.models), None)
        if provider is None:
            listed = ", ".join(_all_models(routed_providers(providers, vision=vision))) or "<none>"
            raise _not_configured(
                f"The {role} {model!r} is not listed by any provider (listed: {listed})"
            )
        own = getattr(provider, "vision_only", False)
        if not provider.url:
            raise _not_configured(
                f"Provider {provider.name!r} has no URL: set "
                + ("KIWIBEAT_VISION_BASE_URL or " if own else "")
                + "KIWIBEAT_LLM_BASE_URL (or OPENAI_BASE_URL)"
            )
        if not provider.has_auth():
            raise _not_configured(
                f"Provider {provider.name!r} has no API key: set "
                + ("KIWIBEAT_VISION_API_KEY or " if own else "")
                + "KIWIBEAT_LLM_API_KEY (or OPENAI_API_KEY)"
            )
