"""Safe structured logging helpers that attribute log events to requests."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Iterator, List, Mapping, Optional

# Caller-supplied trace id of the request being served. Callers may reuse one
# trace_id for several concurrent requests, so pipeline events are keyed by our
# own run_id (logged as ``trace_id`` for backward compatibility) and carry the
# caller's id separately as ``caller_trace_id``. Thread-pool workers do not
# inherit this var; their events still carry the run_id.
_caller_trace_id: ContextVar[str] = ContextVar("caller_trace_id", default="")


def current_caller_trace() -> str:
    """Return the caller trace id bound for the current context ("" if none)."""
    return _caller_trace_id.get()


@contextmanager
def bind_caller_trace(trace_id: Optional[str]) -> Iterator[None]:
    """Bind the caller's trace id so every ``log_event`` adds ``caller_trace_id``."""
    token = _caller_trace_id.set(trace_id or "")
    try:
        yield
    finally:
        _caller_trace_id.reset(token)


def log_event(
    logger: logging.Logger,
    event: str,
    *,
    trace_id: str = "",
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit one machine-searchable JSON event without dumping hidden prompts."""
    payload: Dict[str, Any] = {"event": event}
    if trace_id:
        payload["trace_id"] = trace_id
    caller_trace_id = _caller_trace_id.get()
    if caller_trace_id:
        payload["caller_trace_id"] = caller_trace_id
    payload.update({key: value for key, value in fields.items() if value is not None})
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":"), default=str,
        )
    except Exception as exc:
        fallback: Dict[str, Any] = {"event": event, "trace_id": trace_id}
        if caller_trace_id:
            fallback["caller_trace_id"] = caller_trace_id
        fallback["log_serialization_error"] = f"{type(exc).__name__}: {exc}"
        encoded = json.dumps(
            fallback,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    logger.log(level, "%s", encoded)


class PipelineLog(List[str]):
    """List-compatible pipeline log that is also emitted immediately.

    The response can still return the collected messages when ``debug=true``,
    while failures no longer lose messages that were buffered before raising.
    """

    def __init__(self, logger: logging.Logger, trace_id: str, pipeline: str) -> None:
        super().__init__()
        self._logger = logger
        self._trace_id = trace_id
        self._pipeline = pipeline

    def append(self, message: str) -> None:
        text = str(message)
        super().append(text)
        log_event(
            self._logger,
            "pipeline_progress",
            trace_id=self._trace_id,
            pipeline=self._pipeline,
            message=text,
        )


@contextmanager
def logged_stage(
    logger: logging.Logger,
    *,
    trace_id: str,
    pipeline: str,
    stage: str,
    **fields: Any,
) -> Iterator[None]:
    """Log stage timing and annotate raised exceptions with their stage."""
    started = time.monotonic()
    log_event(
        logger,
        "stage_start",
        trace_id=trace_id,
        pipeline=pipeline,
        stage=stage,
        **fields,
    )
    try:
        yield
    except Exception as exc:
        try:
            if not getattr(exc, "stage", None):
                setattr(exc, "stage", stage)
        except Exception:
            pass
        log_event(
            logger,
            "stage_failed",
            trace_id=trace_id,
            level=logging.WARNING,
            pipeline=pipeline,
            stage=stage,
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
            error_type=type(exc).__name__,
            error_message=str(exc),
            **fields,
        )
        raise
    else:
        log_event(
            logger,
            "stage_succeeded",
            trace_id=trace_id,
            pipeline=pipeline,
            stage=stage,
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
            **fields,
        )


def summarize_agent_input(inp: Any) -> Dict[str, Any]:
    """Return selected original user fields; never include an inline full DSL."""
    base = getattr(inp, "base_dsl", None)
    if isinstance(base, str):
        base_kind = "url"
        base_url: Optional[str] = base
        inline_base = None
    elif isinstance(base, dict):
        base_kind = "inline"
        base_url = None
        inline_base = summarize_base(base)
    elif base is None:
        base_kind = "none"
        base_url = None
        inline_base = None
    else:
        base_kind = type(base).__name__
        base_url = None
        inline_base = None

    replacement_assets = getattr(inp, "replacement_assets", {}) or {}
    particle_effects = getattr(inp, "particle_effects", []) or []
    return {
        "text": _safe_string(getattr(inp, "text", "")),
        "edit_instruction": _safe_string(getattr(inp, "edit_instruction", None)),
        "ref_image_url": _safe_string(getattr(inp, "ref_image_url", None)),
        "layer_urls": _safe_sequence(getattr(inp, "layer_urls", [])),
        "base_kind": base_kind,
        "base_dsl_url": base_url,
        "inline_base": inline_base,
        "parent_run_id": getattr(inp, "parent_run_id", None),
        "target_layers": _safe_sequence(getattr(inp, "target_layers", [])),
        "replacement_assets": _safe_string_mapping(replacement_assets),
        "meta_overrides": getattr(inp, "meta_overrides", None),
        "regenerate": bool(getattr(inp, "regenerate", False)),
        "use_ref_splitter": bool(getattr(inp, "use_ref_splitter", False)),
        "preserve_layer_order": bool(getattr(inp, "preserve_layer_order", True)),
        "output_format": getattr(getattr(inp, "output_format", None), "value", None),
        "request_debug": bool(getattr(inp, "debug", False)),
        "particle_effect_count": len(particle_effects) if isinstance(particle_effects, list) else None,
        "particle_layer_count": _particle_layer_count(particle_effects),
        "particle_layer_ids": _particle_layer_ids(particle_effects),
    }


def summarize_request_dict(req: Mapping[str, Any]) -> Dict[str, Any]:
    """Summarize a request payload while preserving user text and source URLs."""
    base = req.get("base_dsl")
    inline_base = summarize_base(base) if isinstance(base, dict) else None
    return {
        "request_fields": sorted(str(key) for key in req),
        "text": _safe_string(req.get("text")),
        "edit_instruction": _safe_string(req.get("edit_instruction")),
        "ref_image_url": _safe_string(req.get("ref_image_url")),
        "layer_urls": _safe_sequence(req.get("layer_urls")),
        "layer_rotations": _safe_sequence(req.get("layer_rotations")),
        "preserve_layer_order": req.get("preserve_layer_order"),
        "text_layers": len(req["text_layers"]) if isinstance(req.get("text_layers"), list) else None,
        "base_kind": "url" if isinstance(base, str) else "inline" if isinstance(base, dict) else "none",
        "base_dsl_url": base if isinstance(base, str) else None,
        "inline_base": inline_base,
        "target_layers": _safe_sequence(req.get("target_layers")),
        "replacement_assets": _safe_string_mapping(req.get("replacement_assets")),
        "meta_overrides": req.get("meta_overrides"),
        "regenerate": bool(req.get("regenerate", False)),
        "output_formats": req.get("output_formats"),
        "request_debug": bool(req.get("debug", False)),
        "validation_retries": req.get("validation_retries"),
        "canvas_size": _safe_sequence(req.get("canvas_size")),
        "duration_hint": req.get("duration_hint"),
        "fps_hint": req.get("fps_hint"),
        "enable_retrieval": bool(req.get("enable_retrieval", False)),
        "model_name": _safe_string(req.get("model_name")),
        "thinking_budget": _safe_string(req.get("thinking_budget")),
        "splitter_impl": req.get("splitter_impl"),
        "decomposition_mode": req.get("decomposition_mode"),
        "decomposition_spec": _safe_string(req.get("decomposition_spec")),
        "prompt_profile": req.get("prompt_profile"),
        "output_resolution": req.get("output_resolution"),
        "num_layers": req.get("num_layers"),
        "decompose_prompt": _safe_string(req.get("decompose_prompt")),
        "decompose_use_pe": req.get("decompose_use_pe"),
        "particle_effect_count": len(req.get("particle_effects") or [])
        if isinstance(req.get("particle_effects"), list)
        else None,
        "particle_layer_count": _particle_layer_count(req.get("particle_effects")),
        "particle_layer_ids": _particle_layer_ids(req.get("particle_effects")),
    }


def _particle_layer_count(value: Any) -> Optional[int]:
    if not isinstance(value, list):
        return None
    total = 0
    for effect in value:
        if isinstance(effect, Mapping) and isinstance(effect.get("particle_layers"), list):
            total += len(effect["particle_layers"])
    return total


def _particle_layer_ids(value: Any) -> Any:
    if not isinstance(value, list):
        return None
    return [
        str(layer.get("id"))
        for effect in value
        if isinstance(effect, Mapping) and isinstance(effect.get("particle_layers"), list)
        for layer in effect["particle_layers"]
        if isinstance(layer, Mapping) and layer.get("id")
    ]


def summarize_base(base: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        compact = json.dumps(
            base, ensure_ascii=False, separators=(",", ":"), default=str,
        )
        chars: Optional[int] = len(compact)
        digest: Optional[str] = hashlib.sha256(compact.encode("utf-8")).hexdigest()
        serialization_error = None
    except Exception as exc:
        chars = None
        digest = None
        serialization_error = f"{type(exc).__name__}: {exc}"
    meta = base.get("meta") if isinstance(base.get("meta"), dict) else {}
    return {
        "chars": chars,
        "sha256": digest,
        "serialization_error": serialization_error,
        "top_level_keys": sorted(str(key) for key in base),
        "recursive_layers": count_layers(base.get("layers")),
        "name": meta.get("name"),
        "duration": meta.get("duration"),
        "fps": meta.get("fps"),
        "width": meta.get("width"),
        "height": meta.get("height"),
    }


def _safe_string(value: Any) -> Any:
    if value is None or isinstance(value, str):
        return value
    return f"<invalid:{type(value).__name__}>"


def _safe_sequence(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [
            item
            if isinstance(item, (str, int, float, bool))
            else f"<invalid:{type(item).__name__}>"
            for item in value
        ]
    return f"<invalid:{type(value).__name__}>"


def _safe_string_mapping(value: Any) -> Any:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        return f"<invalid:{type(value).__name__}>"
    return {
        str(key): item if isinstance(item, str) else f"<invalid:{type(item).__name__}>"
        for key, item in value.items()
    }


def count_layers(layers: Any) -> int:
    """Count nested layers without recursion; malformed cycles are ignored."""
    total = 0
    stack = list(layers) if isinstance(layers, list) else []
    seen: set[int] = set()
    while stack:
        layer = stack.pop()
        if not isinstance(layer, dict):
            continue
        identity = id(layer)
        if identity in seen:
            continue
        seen.add(identity)
        total += 1
        children = layer.get("children")
        if isinstance(children, list):
            stack.extend(children)
    return total


def detect_json_format(data: Mapping[str, Any]) -> str:
    if "meta" in data and "layers" in data:
        return "dsl"
    if "v" in data and "fr" in data and "layers" in data:
        return "lottie"
    if "elements" in data:
        return "ge"
    if "result" in data or "ok" in data:
        return "response_envelope"
    return "unknown_json"


def error_category(exc: BaseException) -> str:
    """Stable, low-cardinality category used for log aggregation."""
    from .core.errors import (
        EditError,
        ImageResourceError,
        LLMAuthError,
        LLMDeadlineExceeded,
        LLMNetworkError,
        LLMSchemaError,
        RenderError,
        RouterError,
        SplitterError,
        ValidationError,
    )

    if isinstance(exc, LLMDeadlineExceeded):
        return "DEADLINE"
    if isinstance(exc, ImageResourceError):
        return "IMAGE_RESOURCE"
    if isinstance(exc, (RouterError, EditError)):
        return "CLIENT_INPUT"
    if isinstance(exc, LLMAuthError):
        return "LLM_AUTH"
    if isinstance(exc, LLMNetworkError):
        return "LLM_NETWORK"
    if isinstance(exc, LLMSchemaError):
        return "LLM_OUTPUT"
    if isinstance(exc, SplitterError):
        return "SPLITTER"
    if isinstance(exc, ValidationError):
        return "DSL_VALIDATION"
    if isinstance(exc, RenderError):
        return "CONVERSION"
    return "INTERNAL"


def llm_call_metadata(llm: Any) -> Dict[str, Any]:
    value = getattr(llm, "last_call_meta", None)
    return dict(value) if isinstance(value, dict) else {}


def json_structure_balance(text: str) -> Dict[str, int]:
    """Count structural JSON delimiters while ignoring delimiters in strings."""
    braces = 0
    brackets = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            braces += 1
        elif char == "}":
            braces -= 1
        elif char == "[":
            brackets += 1
        elif char == "]":
            brackets -= 1
    return {
        "brace_delta": braces,
        "bracket_delta": brackets,
        "unterminated_string": int(in_string),
    }
