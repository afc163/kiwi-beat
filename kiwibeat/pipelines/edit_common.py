"""Shared helpers for the DSL-editing pipelines (edit_dsl, edit_layers).

Holds the bits both editors need (layer walk, base resolution, canvas
inheritance, base size guard). Each pipeline keeps its *own* asset strategy:
edit_dsl unconditionally restores assets; edit_layers splices by target id.
"""
from __future__ import annotations

import copy
import json
import logging
from dataclasses import replace
from typing import Any, Dict, Iterator, List, Optional, Tuple

import requests

from ..config import AgentConfig
from ..core.errors import EditError
from ..core.image_resources import MAX_BASE_INPUT_BYTES, ImageResources
from ..core.io_utils import safe_run_dir
from ..core.local_files import is_file_url, read_file_url
from ..core.request_urls import file_references_in_dsl
from ..observability import detect_json_format, log_event, summarize_base
from ..core.types import DEFAULT_CANVAS_SIZE, AgentInput, OutputFormat
from ..core.validators.inline_svg import restore_inline_svg_assets
from ..core.validators.particle_edit_guard import has_particle_layers
from ..core.validators.text_blocks import collapse_text_blocks

logger = logging.getLogger(__name__)

# Timeout for fetching base_dsl from a URL (seconds).
_DSL_URL_TIMEOUT = 10
_BASE_TOO_LARGE = "the base DSL exceeds the 96 MiB limit"
_LOTTIE_HINT = (" (the URL returned a Lottie file, not a DSL/IR one: use the dsl_url of the generation "
                "response, not its lottie_url)")


def iter_layers(layers: Any) -> Iterator[Dict[str, Any]]:
    """Depth-first walk over a DSL layer tree (layers + nested children)."""
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        yield layer
        children = layer.get("children")
        if children:
            yield from iter_layers(children)


def resolve_base(
    inp: AgentInput,
    config: AgentConfig,
    *,
    run_id: str = "",
    pipeline: str = "",
) -> dict:
    """Resolve the base DSL for editing.

    Resolution priority:
      1. ``base_dsl`` is a dict → deep-copy and return (inline, existing behaviour)
      2. ``base_dsl`` is a string (URL) → fetch JSON from URL
      3. ``parent_run_id`` → load dsl.json from output_root
      4. None of the above → raise EditError

    With ``config.allow_file_urls`` off, a base holding ``file://`` image
    references is rejected (``EditError``, INVALID_REQUEST) whatever its source.
    """
    if inp.base_dsl is not None and not isinstance(inp.base_dsl, (dict, str)):
        raise EditError(
            f"invalid base_dsl type: expected dict or str, got {type(inp.base_dsl).__name__}"
        )
    if isinstance(inp.base_dsl, dict) and inp.base_dsl:
        data = copy.deepcopy(inp.base_dsl)
        reject_file_references(data, config)
        log_event(
            logger,
            "base_resolved",
            trace_id=run_id,
            pipeline=pipeline,
            source="inline",
            detected_format=detect_json_format(data),
            **summarize_base(data),
        )
        return data
    if isinstance(inp.base_dsl, str) and inp.base_dsl.strip():
        # Only forwarded when False, so stubs of the reader keep their call shape.
        file_kwargs = {} if getattr(config, "allow_file_urls", True) else {"allow_file_urls": False}
        data = fetch_dsl_from_url(inp.base_dsl.strip(), run_id=run_id, pipeline=pipeline, **file_kwargs)
        reject_file_references(data, config)
        return data
    if inp.parent_run_id:
        try:
            run_dir = safe_run_dir(config.output_root, inp.parent_run_id)
        except ValueError as exc:
            raise EditError(f"cannot locate parent_run_id={inp.parent_run_id!r}: {exc}") from exc
        dsl_path = run_dir / "dsl.json"
        if not dsl_path.is_file():
            raise EditError(f"parent_run {inp.parent_run_id} has no dsl.json")
        if dsl_path.stat().st_size > MAX_BASE_INPUT_BYTES:
            raise EditError(_BASE_TOO_LARGE)
        try:
            data = json.loads(dsl_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise EditError(f"reading the parent dsl.json failed: {exc}") from exc
        reject_file_references(data, config)
        log_event(
            logger,
            "base_resolved",
            trace_id=run_id,
            pipeline=pipeline,
            source="parent_run_id",
            parent_run_id=inp.parent_run_id,
            detected_format=detect_json_format(data),
            **summarize_base(data),
        )
        return data
    raise EditError("an edit needs base_dsl (an inline dict or a URL) or a parent_run_id that resolves")


def fetch_dsl_from_url(
    url: str, *, run_id: str = "", pipeline: str = "", allow_file_urls: bool = True,
) -> dict:
    """Download a DSL JSON from *url* and return the parsed dict.

    Validates that the response is valid JSON and contains the required
    ``meta`` and ``layers`` keys.  Raises ``EditError`` on any failure. A
    ``file://`` URL is read locally (same 96 MiB limit, same checks) unless
    ``allow_file_urls`` is False.
    """
    if is_file_url(url):
        resp = None
        payload = _read_dsl_file(url, allow_file_urls=allow_file_urls, run_id=run_id, pipeline=pipeline)
    elif not url.startswith(("http://", "https://")):
        raise EditError(
            f"the base_dsl URL must start with http:// or https://, got: {url!r}"
        )
    else:
        log_event(
            logger,
            "base_fetch_start",
            trace_id=run_id,
            pipeline=pipeline,
            base_dsl_url=url,
        )
        resp = None
        payload = bytearray()
        try:
            resp = requests.get(url, timeout=_DSL_URL_TIMEOUT, stream=True)
            resp.raise_for_status()
            for chunk in resp.iter_content(chunk_size=64 * 1024):
                if len(payload) + len(chunk) > MAX_BASE_INPUT_BYTES:
                    raise EditError(_BASE_TOO_LARGE)
                payload.extend(chunk)
        except Exception as exc:
            log_event(
                logger,
                "base_fetch_failed",
                trace_id=run_id,
                level=logging.WARNING,
                pipeline=pipeline,
                base_dsl_url=url,
                error_type=type(exc).__name__,
                error_message=str(exc),
            )
            raise EditError(f"downloading the base_dsl URL failed: {exc}") from exc
        finally:
            if resp is not None:
                resp.close()
    # No HTTP response for a file:// base: status and content type are None.
    http_status = resp.status_code if resp is not None else None
    content_type = resp.headers.get("content-type") if resp is not None else None
    try:
        data = json.loads(payload)
    except (ValueError, json.JSONDecodeError) as exc:
        log_event(
            logger,
            "base_format_rejected",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            base_dsl_url=url,
            http_status=http_status,
            content_type=content_type,
            bytes=len(payload),
            detected_format="invalid_json",
            reason="json_decode_failed",
            error_message=str(exc),
        )
        raise EditError(f"the base_dsl URL did not return valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        log_event(
            logger,
            "base_format_rejected",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            base_dsl_url=url,
            http_status=http_status,
            content_type=content_type,
            bytes=len(payload),
            detected_format=type(data).__name__,
            reason="not_json_object",
        )
        raise EditError(
            f"the base_dsl URL did not return a JSON object, got type: {type(data).__name__}"
        )
    if "meta" not in data:
        detected = detect_json_format(data)
        log_event(
            logger,
            "base_format_rejected",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            base_dsl_url=url,
            http_status=http_status,
            content_type=content_type,
            bytes=len(payload),
            top_level_keys=sorted(str(key) for key in data),
            detected_format=detected,
            reason="missing_meta",
            hint="use_dsl_url_instead_of_lottie_url" if detected == "lottie" else None,
        )
        _hint = ""
        if "v" in data and "fr" in data:
            _hint = _LOTTIE_HINT
        raise EditError(
            f"the JSON from the base_dsl URL has no 'meta' field and is not a valid DSL{_hint}"
        )
    if "layers" not in data:
        log_event(
            logger,
            "base_format_rejected",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            base_dsl_url=url,
            http_status=http_status,
            content_type=content_type,
            bytes=len(payload),
            top_level_keys=sorted(str(key) for key in data),
            detected_format=detect_json_format(data),
            reason="missing_layers",
        )
        _hint = ""
        if "elements" in data:
            _hint = (" (the JSON has 'elements' instead of 'layers', so it is not in the DSL format: pass the "
                     "DSL JSON that the dsl_url of a generation response points to)")
        elif "v" in data and "fr" in data:
            _hint = _LOTTIE_HINT
        raise EditError(
            f"the JSON from the base_dsl URL has no 'layers' field and is not a valid DSL{_hint}"
        )
    log_event(
        logger,
        "base_resolved",
        trace_id=run_id,
        pipeline=pipeline,
        source="url",
        base_dsl_url=url,
        http_status=http_status,
        content_type=content_type,
        bytes=len(payload),
        detected_format="dsl",
        **summarize_base(data),
    )
    return data


def reject_file_references(base: Any, config: Any) -> None:
    """With ``allow_file_urls`` off, a base DSL holding ``file://`` image
    references is refused (``EditError``, INVALID_REQUEST). Nothing is done
    (or walked) when file URLs are allowed."""
    if getattr(config, "allow_file_urls", True):
        return
    found = file_references_in_dsl(base)
    if found:
        shown = ", ".join(found[:5]) + (f" (+{len(found) - 5} more)" if len(found) > 5 else "")
        raise EditError(
            "base_dsl holds file:// image references, which this configuration does not allow "
            f"(allow_file_urls is off): {shown}"
        )


def _read_dsl_file(url: str, *, allow_file_urls: bool, run_id: str, pipeline: str) -> bytes:
    """Bytes of a ``file://`` base DSL (at most 96 MiB); ``EditError`` on failure."""
    log_event(logger, "base_fetch_start", trace_id=run_id, pipeline=pipeline, base_dsl_url=url)
    try:
        if not allow_file_urls:
            raise ValueError("file:// URLs are not allowed by this configuration")
        return read_file_url(url, MAX_BASE_INPUT_BYTES)
    except (OSError, ValueError) as exc:
        log_event(
            logger,
            "base_fetch_failed",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            base_dsl_url=url,
            error_type=type(exc).__name__,
            error_message=str(exc),
        )
        raise EditError(f"reading base_dsl file failed: {exc}") from exc


def guard_base_size(base: dict, max_chars: int) -> str:
    """Return compact JSON of *base*; raise EditError if it exceeds *max_chars*."""
    base_json = json.dumps(base, ensure_ascii=False, separators=(",", ":"))
    if len(base_json) > max_chars:
        raise EditError(
            f"base DSL too large: {len(base_json)} characters > limit {max_chars}; "
            "shorten the base or raise AgentConfig.max_base_dsl_chars"
        )
    return base_json


def prepare_edit_base(
    base: dict, resources: ImageResources, max_chars: int, *, run_id: str = "",
) -> dict:
    """Normalize trusted input before prompt size/identity checks, without relayout."""
    guard_base_input_size(base)
    # Self-drawn SVGs come back from GE as data URIs; restore them before the
    # raster-only image publication below.
    restored = restore_inline_svg_assets(base)
    if restored:
        log_event(logger, "inline_svg_restored", trace_id=run_id,
                  count=len(restored), layer_ids=restored)
    resources.normalize_dsl(base)
    # The model edits the flat text shape only; the block is re-added on output.
    collapse_text_blocks(base)
    guard_base_size(base, max_chars)
    return base


def particle_base_input(inp: AgentInput, base: dict) -> AgentInput:
    """Edits of a base with Particle Layers return DSL only.

    Lottie/GE cannot carry particles, so an explicit Lottie/GE request is
    rejected and a defaulted one narrows to DSL. Particle-free bases: *inp*.
    """
    if not has_particle_layers(base):
        return inp
    if inp.output_format_explicit and inp.output_format in (OutputFormat.LOTTIE, OutputFormat.GE):
        raise EditError(
            "the base DSL has Particle Layers (type=particle), which Lottie/GE cannot carry: its edit "
            "returns DSL only; set output_formats to [\"ir\"] or leave it out"
        )
    return replace(inp, output_format=OutputFormat.IR)


def guard_base_input_size(base: dict) -> None:
    # Count in chunks rather than allocating a second complete encoded document.
    size = 0
    for chunk in json.JSONEncoder(ensure_ascii=False).iterencode(base):
        size += len(chunk.encode("utf-8"))
        if size > MAX_BASE_INPUT_BYTES:
            raise EditError(_BASE_TOO_LARGE)


def effective_canvas(inp: AgentInput, base: dict, logs: List[str]) -> Tuple[int, int]:
    """Explicit caller canvas wins; otherwise inherit the base DSL's canvas."""
    if inp.canvas_size_explicit and inp.canvas_size:
        return (int(inp.canvas_size[0]), int(inp.canvas_size[1]))
    meta = base.get("meta") or {}
    w, h = meta.get("width"), meta.get("height")
    if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
        logs.append(f"  canvas inherited from the base: {int(w)}x{int(h)}")
        return (int(w), int(h))
    return tuple(inp.canvas_size) if inp.canvas_size else DEFAULT_CANVAS_SIZE
