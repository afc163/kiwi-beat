"""The context folder shared by ``kiwibeat prepare``, ``enrich``, ``check``
and ``convert --context``; and the smaller context ``generate`` leaves for
``convert`` (see ``write_generate_context``).

``prepare`` writes, into one folder:

- ``context.json``: what ``check`` needs and a host agent reads (see
  ``kiwibeat.commands.prepare``); paths inside it are relative to the folder;
- ``system_prompt.md`` / ``user_message.md``: the prompt ``generate`` would
  send for the request;
- ``base_dsl.json`` (edit requests): the normalized base the model edits;
- ``images/`` (local copies of the layer images) and ``previews/`` (the
  images a model should look at).

This module holds the JSON forms of the request (``AgentInput``) and the
layer metas, the settings snapshot, and reading / writing those files.

``generate`` writes into its output folder a ``context.json`` that only
``convert`` reads: ``{"version": 1, "written_by": "generate", "pipeline",
"run_id", "layers": [{"index", "slot_url", "layer_ids", "local_image_path"[,
"error"]}]}``, one row per remote (http/https) image URL of the final DSL,
with its local copy in ``image_copies/`` (``local_image_path`` null and an
``error`` when it could not be saved); a particle request adds
``particle_effect_sources`` (``{"preset": "<id>" | null, "layer_ids"}`` per
effect) and ``particle_sources`` (its preset entries, as ``prepare`` writes
them). ``check`` and ``enrich`` refuse it.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import AgentConfig
from .core.errors import RouterError
from .core.types import AgentInput, LayerSplitResult, OutputFormat

CONTEXT_VERSION = 1
CONTEXT_FILE = "context.json"
SYSTEM_PROMPT_FILE = "system_prompt.md"
USER_MESSAGE_FILE = "user_message.md"
BASE_DSL_FILE = "base_dsl.json"
IMAGES_DIR = "images"
PREVIEWS_DIR = "previews"
ASSETS_DIR = "assets"
# Present in every folder prepare has written into (also after a failed run).
MARKER_FILE = ".kiwibeat-context"
# generate's context for convert: its marker field and its image folder.
WRITTEN_BY_GENERATE = "generate"
GENERATE_IMAGES_DIR = "image_copies"
_IMAGE_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
# A download is not started with less time than this left before the deadline.
_MIN_DOWNLOAD_SECONDS = 1.0

# Configuration that shapes the prompt and the checks: fixed when the context
# is prepared, so ``check`` validates against the prompt that was written.
SETTINGS_KEYS = (
    "allow_llm_svg",
    "motion_check",
    "layout_offset_mode",
    "separate_tied_z",
    "preserve_layer_order",
    "layer_count_hint",
    "allow_file_urls",
    "bridge_compat",
    "retrieve_images",
    "max_base_dsl_chars",
    "validation_retries",
)

# Pipelines prepare / check support (``from_ref_image`` without the splitter
# runs as text-only with the reference image attached).
SUPPORTED_PIPELINES = ("text_only", "from_ref_image", "with_layer_urls", "edit_dsl", "edit_layers",
                       "with_particle_effects")

_INPUT_FIELDS = tuple(field.name for field in dataclasses.fields(AgentInput))


# --- request and metas ----------------------------------------------------------------

def input_to_json(inp: AgentInput) -> Dict[str, Any]:
    """``inp`` as a JSON object (every ``AgentInput`` field). An inline
    ``base_dsl`` becomes null: the context keeps the normalized base in
    ``base_dsl.json``; a base given as a URL keeps its URL."""
    data: Dict[str, Any] = {}
    for name in _INPUT_FIELDS:
        value = getattr(inp, name)
        if name == "output_format":
            value = OutputFormat(value).value
        elif name == "base_dsl" and not isinstance(value, str):
            value = None
        elif name == "canvas_size" and value is not None:
            value = [value[0], value[1]]
        elif name == "layer_positions":
            value = [list(box) if box is not None else None for box in value or []]
        data[name] = _plain(value)
    return data


def input_from_json(data: Any) -> AgentInput:
    """The ``AgentInput`` written by ``input_to_json``."""
    if not isinstance(data, dict):
        raise RouterError("context.json: request must be an object")
    # Copies: the pipelines may adjust what they are given.
    values = {name: copy.deepcopy(data[name]) for name in _INPUT_FIELDS if name in data}
    if values.get("canvas_size") is not None:
        values["canvas_size"] = tuple(values["canvas_size"])
    if "layer_positions" in values:
        values["layer_positions"] = [tuple(box) if box is not None else None
                                     for box in values["layer_positions"] or []]
    try:
        return AgentInput(**values)
    except (TypeError, ValueError) as exc:
        raise RouterError(f"context.json: request is not a valid request: {exc}") from None


def meta_to_json(meta: LayerSplitResult) -> Dict[str, Any]:
    return {
        "url": meta.url,
        "role_hint": meta.role_hint,
        "bbox": list(meta.bbox) if meta.bbox is not None else None,
        "extra": _plain(dict(meta.extra)),
    }


def meta_from_json(data: Any) -> LayerSplitResult:
    if not isinstance(data, dict) or not isinstance(data.get("url"), str):
        raise RouterError("context.json: layers[].meta must be an object with a url")
    bbox = data.get("bbox")
    return LayerSplitResult(
        url=data["url"],
        role_hint=data.get("role_hint"),
        bbox=tuple(bbox) if bbox is not None else None,
        extra=copy.deepcopy(dict(data.get("extra") or {})),
    )


def layer_metas(context: Dict[str, Any]) -> List[LayerSplitResult]:
    """The enriched layer metas of a ``with_layer_urls`` context, in index order."""
    return [meta_from_json(row.get("meta")) for row in context.get("layers") or []]


def settings_snapshot(cfg: AgentConfig) -> Dict[str, Any]:
    return {key: _plain(getattr(cfg, key)) for key in SETTINGS_KEYS}


def settings_overrides(context: Dict[str, Any]) -> Dict[str, Any]:
    """``load_config`` overrides that restore the prepared settings."""
    settings = context.get("settings") or {}
    if not isinstance(settings, dict):
        raise RouterError("context.json: settings must be an object")
    return {key: settings[key] for key in SETTINGS_KEYS if key in settings}


def asset_dir(folder: Path) -> Optional[Path]:
    """Where embedded images are stored as files: ``KIWIBEAT_ASSET_DIR``, else
    ``<folder>/assets``. None means "use KIWIBEAT_ASSET_DIR" (load_config reads it)."""
    return None if os.environ.get("KIWIBEAT_ASSET_DIR", "").strip() else folder / ASSETS_DIR


# --- files ------------------------------------------------------------------------------

def read_context(folder: Path) -> Dict[str, Any]:
    """``<folder>/context.json``; ``RouterError`` (INVALID_REQUEST) when it is
    missing, unreadable or not a supported context."""
    path = folder / CONTEXT_FILE
    try:
        context = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RouterError(f"context file not found: {path} (run `kiwibeat prepare` first)") from None
    except (OSError, UnicodeError, ValueError) as exc:
        raise RouterError(f"cannot read context file {path}: {exc}") from None
    if not isinstance(context, dict):
        raise RouterError(f"context file {path} must contain a JSON object")
    if context.get("written_by") == WRITTEN_BY_GENERATE:
        raise RouterError(
            f"context file {path} was written by `kiwibeat generate` (local image copies for `kiwibeat convert` "
            "only); run `kiwibeat prepare` for a context folder `check` and `enrich` can use"
        )
    if context.get("version") != CONTEXT_VERSION:
        raise RouterError(
            f"context file {path} has version {context.get('version')!r}; this kiwibeat reads version "
            f"{CONTEXT_VERSION} (run `kiwibeat prepare` again)"
        )
    if context.get("pipeline") not in SUPPORTED_PIPELINES:
        raise RouterError(f"context file {path}: unsupported pipeline {context.get('pipeline')!r}")
    return context


def context_file(folder: Path, relative: Optional[str]) -> Optional[Path]:
    """A path from ``context.json`` (relative to the folder) as an absolute path."""
    if not relative:
        return None
    path = Path(relative)
    return path if path.is_absolute() else folder / path


def read_json_file(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RouterError(f"{what} not found: {path}") from None
    except (OSError, UnicodeError, ValueError) as exc:
        raise RouterError(f"cannot read {what} {path}: {exc}") from None


def write_text_atomic(path: Path, text: str) -> None:
    """Write through a temporary file in the same folder and ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, value: Any) -> None:
    write_text_atomic(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def image_name(index: int, count: int) -> str:
    """``00``, ``01``, ... (wider when there are more than 100 images)."""
    return str(index).zfill(max(2, len(str(max(0, count - 1)))))


def canvas_json(size: Optional[Tuple[int, int]]) -> Dict[str, int]:
    from .core.types import DEFAULT_CANVAS_SIZE

    width, height = size or DEFAULT_CANVAS_SIZE
    return {"width": int(width), "height": int(height)}


# --- generate's context for convert ------------------------------------------------------

def remote_image_urls(dsl: Any) -> Dict[str, List[str]]:
    """``{url: [layer ids]}`` of the http(s) image URLs in a DSL's layer tree,
    in tree order. ``data:`` images are embedded already and ``convert`` copies
    ``file://`` images itself: neither needs a context."""
    from .pipelines.edit_common import iter_layers

    found: Dict[str, List[str]] = {}
    for layer in iter_layers(dsl.get("layers") if isinstance(dsl, dict) else None):
        asset = layer.get("asset")
        url = asset.get("url") if isinstance(asset, dict) else None
        if isinstance(url, str) and url.lower().startswith(("http://", "https://")):
            found.setdefault(url, []).append(str(layer.get("id")))
    return found


def is_generate_context(folder: Path) -> bool:
    """Whether ``<folder>/context.json`` is the one ``generate`` writes."""
    try:
        data = json.loads((folder / CONTEXT_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return False
    return isinstance(data, dict) and data.get("written_by") == WRITTEN_BY_GENERATE


def clear_generate_context(folder: Path) -> None:
    """Remove the ``context.json`` and ``image_copies/`` an earlier ``generate``
    left in ``folder``; a ``context.json`` written by anything else stays (and
    so does ``image_copies/`` next to it)."""
    path = folder / CONTEXT_FILE
    if path.exists() or path.is_symlink():
        if not is_generate_context(folder):
            return
        path.unlink()
    _remove(folder / GENERATE_IMAGES_DIR)


def write_generate_context(
    folder: Path, dsl: Any, *, run_id: str, pipeline: str, deadline: Optional[float] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Path], List[Dict[str, Any]]]:
    """Write ``generate``'s context for ``convert`` into ``folder``: a local copy
    of every remote image of ``dsl`` (downloaded again, each download clamped
    to ``deadline``, a ``time.monotonic()`` value) and ``context.json``.
    ``extra`` adds top-level fields (a particle request's ``particle_sources``
    and ``particle_effect_sources``).

    Returns ``(context.json, problems)``; ``problems`` lists the images left
    without a copy: ``{"url", "layer_ids", "reason"}`` (the reason has the
    URL's query values masked). The path is None when no context was written:
    ``folder`` holds a ``context.json`` that ``generate`` did not write (kept),
    or it could not be written. Never raises for an image."""
    from .core.local_files import sniff_image
    from .llm.redaction import redact_url_in_text

    images = remote_image_urls(dsl)
    path = folder / CONTEXT_FILE
    if (path.exists() or path.is_symlink()) and not is_generate_context(folder):
        reason = f"{path} exists and was not written by kiwibeat generate (kept as it is)"
        return None, [{"url": url, "layer_ids": ids, "reason": reason} for url, ids in images.items()]
    rows: List[Dict[str, Any]] = []
    problems: List[Dict[str, Any]] = []
    try:
        _remove(folder / GENERATE_IMAGES_DIR)
        for index, (url, layer_ids) in enumerate(images.items()):
            row: Dict[str, Any] = {"index": index, "slot_url": url, "layer_ids": layer_ids, "local_image_path": None}
            try:
                if deadline is not None and time.monotonic() > deadline - _MIN_DOWNLOAD_SECONDS:
                    raise TimeoutError("no time left in the request budget")
                content = _download(url, deadline)
                relative = (f"{GENERATE_IMAGES_DIR}/{image_name(index, len(images))}."
                            f"{_IMAGE_EXTENSIONS[sniff_image(content)]}")
                write_bytes(folder / relative, content)
                row["local_image_path"] = relative
            except Exception as exc:  # a missing copy is a warning, never a failed run
                reason = redact_url_in_text(f"{type(exc).__name__}: {exc}", url)[:300]
                row["error"] = reason
                problems.append({"url": url, "layer_ids": layer_ids, "reason": reason})
            rows.append(row)
        write_json(path, {"version": CONTEXT_VERSION, "written_by": WRITTEN_BY_GENERATE, "pipeline": pipeline,
                          "run_id": run_id, "layers": rows, **(extra or {})})
    except OSError as exc:  # no context: no image has a copy convert can find
        reason = f"cannot write {path} or {folder / GENERATE_IMAGES_DIR}: {exc}"[:300]
        return None, [{"url": url, "layer_ids": ids, "reason": reason} for url, ids in images.items()]
    return path, problems


def _download(url: str, deadline: Optional[float]) -> bytes:
    """The image at ``url``, read as the pipelines read layer images."""
    from .pipelines.with_layer_urls import _read_image_size

    kwargs = {} if deadline is None else {"deadline_monotonic": deadline}
    return _read_image_size(url, **kwargs).content


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


# --- particle sources for convert ----------------------------------------------------------

PARTICLE_SOURCES_KEY = "particle_sources"


def particle_sources(context: Any, folder: Path) -> List[Any]:
    """The GE particle sources a context names for ``kiwibeat convert``, as
    ``kiwibeat.bridge.ParticleSource`` objects (``[]`` when it names none).

    ``context["particle_sources"]`` is a list; each item is one of:

    - ``{"preset": "<id>"}``: a built-in particle preset (``kiwibeat presets``);
    - ``{"ge_source": "<file>", "bindings": {"<particle layer id>": "<GE item id>"},
      "authoring_bounds": [x, y, w, h], "texture_fills": {...}}``: a GE particle
      scene (the last two optional; see ``kiwibeat.bridge``);
    - ``"<path>"``: a preset folder (holding ``preset.json``) or a JSON file of
      the form above, as ``convert --particle-source`` takes.

    Other keys of an object item (such as ``layer_ids``) are ignored: a source
    serves the DSL particle layers its bindings name. Relative paths are
    relative to ``folder`` (the context folder); texture URLs inside a GE scene
    are relative to the scene's own folder. Raises ``ValueError`` naming the
    item that cannot be used."""
    from . import bridge, presets

    items = context.get(PARTICLE_SOURCES_KEY) if isinstance(context, dict) else None
    if items is None:
        return []
    where = f"{folder / CONTEXT_FILE}: {PARTICLE_SOURCES_KEY}"
    if not isinstance(items, list):
        raise ValueError(f"{where} must be a list")
    out: List[Any] = []
    for index, item in enumerate(items):
        what = f"{where}[{index}]"
        if isinstance(item, str) and item.strip():
            path = Path(item).expanduser()
            try:
                out.append(bridge.read_particle_source(path if path.is_absolute() else folder / path,
                                                       origin="context"))
            except ValueError as exc:
                raise ValueError(f"{what}: {exc}") from None
        elif isinstance(item, dict) and "preset" in item:
            try:
                preset = presets.load_particle_preset(item["preset"])
            except presets.PresetError as exc:
                raise ValueError(f"{what}: {exc}") from None
            out.append(dataclasses.replace(bridge.particle_source_from_preset(preset), origin="context"))
        elif isinstance(item, dict):
            out.append(bridge.particle_source_from_json(item, folder, what=what, origin="context"))
        else:
            raise ValueError(f"{what} must be a path, {{\"preset\": \"<id>\"}} or {{\"ge_source\", \"bindings\"}}")
    return out


# --- command plumbing shared by prepare / check / enrich --------------------------------

class _Forbidden:
    """Stand-in for the model client (or the prompt registry) where none may be
    used: any attribute access raises, so an accidental model call fails loudly."""

    def __init__(self, what: str):
        self._what = what

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise RuntimeError(f"this kiwibeat command never uses the {self._what} (tried {name!r})")


NO_MODEL = _Forbidden("model client")
NO_PROMPTS = _Forbidden("prompt registry")


def failure(exc: BaseException) -> Dict[str, Any]:
    """The failure object of ``kiwibeat generate`` for ``exc``."""
    from . import cli  # lazy: cli imports the commands

    return cli._failure(exc)


def emit(result: Dict[str, Any]) -> None:
    """Print ``result`` as one JSON line on stdout (configured secrets redacted)."""
    import sys
    from . import cli

    sys.stdout.write(cli._redact(json.dumps(result, ensure_ascii=False, default=str), cli._secret_values()) + "\n")
    sys.stdout.flush()


def read_request(path: Path) -> Any:
    """A request file as ``generate`` reads it (``RouterError`` when unreadable)."""
    from . import cli

    return cli._read_request(path)


class command_logging:
    """Logs to stderr for the duration of a command, as ``generate`` does
    (INFO with ``verbose``, else WARNING; configured secrets redacted)."""

    def __init__(self, verbose: bool):
        self.verbose = verbose

    def __enter__(self) -> "command_logging":
        import logging
        from . import cli

        root = logging.getLogger()
        self._previous = root.level
        self._handler = cli._configure_logging(bool(self.verbose), cli._secret_values())
        return self

    def __exit__(self, *exc: Any) -> None:
        import logging

        root = logging.getLogger()
        root.removeHandler(self._handler)
        root.setLevel(self._previous)


def _plain(value: Any) -> Any:
    """Tuples as lists, recursively (the JSON form)."""
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value
