"""Request files: a JSON object -> ``AgentInput``.

``parse_request`` checks every field strictly (arrays must be JSON arrays,
objects objects, numbers numbers, booleans JSON booleans) and turns local
references into ``file://`` URLs:

- in ``layer_urls``, ``ref_image_url``, ``replacement_assets`` values and a
  string ``base_dsl``, a value without a URL scheme (or whose "scheme" is a
  Windows drive letter followed by ``\\`` or ``/``) is a path, resolved
  against ``base_dir`` (the request file's folder). A value with any other
  scheme is left as it is: ``run`` rejects an unsupported one;
- a ``data:`` image in ``layer_urls``, ``ref_image_url`` or
  ``replacement_assets`` is decoded (PNG/JPEG/WebP/GIF, at most 16 MiB) and
  saved through ``asset_store``; its ``file://`` URL is used instead. With
  ``asset_store=None`` or ``allow_file_urls=False`` it is left as it is, for
  ``run`` to publish through the configured uploader;
- with ``allow_file_urls=False`` a path or a ``file://`` URL is refused
  before the file system is touched.

An item of ``particle_effects`` may name a built-in particle preset,
``{"preset": "<id>"}``: it is replaced by that preset's ``particle_effect``
before anything else reads the request (``particle_effect_presets`` tells
which items named one; ``particle_effect_sources`` turns that into the
per-effect provenance a context file records).

Errors are ``RouterError`` (INVALID_REQUEST), except
``ParticleSourceUnsupportedError`` (PARTICLE_SOURCE_UNSUPPORTED), which passes
through unchanged.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from .core.errors import ImageResourceError, RouterError
from .core.image_resources import decode_raster_data_uri
from .core.input_parsing import parse_optional_bool
from .core.local_files import is_local_path, path_to_file_url
from .core.particle_contract import ParticleSourceUnsupportedError, normalize_particle_effects
from .core.types import DEFAULT_CANVAS_SIZE, AgentInput, OutputFormat
from .core.validators.layer_rotation import parse_layer_rotations
from .core.validators.text_layers import parse_text_layers

# Every top-level key a request file may carry. Configuration (model, splitter,
# timeouts, ...) comes from the environment instead.
REQUEST_KEYS = (
    "text",
    "ref_image_url",
    "use_ref_splitter",
    "layer_urls",
    "layer_positions",
    "layer_rotations",
    "text_layers",
    "preserve_layer_order",
    "canvas_size",
    "duration_hint",
    "fps_hint",
    "debug",
    "output_formats",
    "enable_retrieval",
    "particle_effects",
    "edit_instruction",
    "base_dsl",
    "parent_run_id",
    "regenerate",
    "target_layers",
    "replacement_assets",
    "meta_overrides",
)

_FORMAT_ALIASES = {"ir": "ir", "dsl": "ir", "lottie": "lottie", "ge": "ge"}
_META_OVERRIDE_KEYS = ("duration", "fps", "loop")

AssetStore = Callable[[bytes, str], str]


def parse_request(
    data: Dict[str, Any], *, base_dir: Path, asset_store: Optional[AssetStore],
    allow_file_urls: bool = True,
) -> AgentInput:
    """Build an ``AgentInput`` from a request object (see the module docstring).

    ``allow_file_urls`` is the configuration's ``allow_file_urls``.
    """
    if not isinstance(data, dict):
        raise RouterError(f"the request must be a JSON object, not {_json_type(data)}")
    unknown = sorted(str(key) for key in data if key not in REQUEST_KEYS)
    if unknown:
        raise RouterError(f"unknown request keys {unknown}; accepted keys: {list(REQUEST_KEYS)}")
    try:
        return _parse(data, Path(base_dir), asset_store, allow_file_urls)
    except ParticleSourceUnsupportedError:
        raise
    except (ValueError, TypeError, KeyError) as exc:
        raise RouterError(str(exc)) from exc


def _parse(
    data: Dict[str, Any], base_dir: Path, asset_store: Optional[AssetStore], allow_file_urls: bool,
) -> AgentInput:
    def local(value: str, field: str, *, image: bool) -> str:
        return _localize(value, field, base_dir=base_dir, asset_store=asset_store, image=image,
                         allow_file_urls=allow_file_urls)

    layer_urls = [
        local(url, f"layer_urls[{index}]", image=True)
        for index, url in enumerate(_string_list(data, "layer_urls"))
    ]
    ref_image_url = _optional_string(data, "ref_image_url")
    if ref_image_url:
        ref_image_url = local(ref_image_url, "ref_image_url", image=True)

    replacement_assets = _object(data, "replacement_assets") or {}
    for key, value in replacement_assets.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"replacement_assets[{key!r}] must be a non-empty string URL")
    replacement_assets = {
        key: local(value, f"replacement_assets[{key!r}]", image=True)
        for key, value in replacement_assets.items()
    }

    base_dsl = data.get("base_dsl")
    if isinstance(base_dsl, str):
        base_dsl = local(base_dsl, "base_dsl", image=False) if base_dsl.strip() else None
    elif base_dsl is not None and not isinstance(base_dsl, dict):
        raise TypeError(f"base_dsl must be an object or a string (path or URL), not {_json_type(base_dsl)}")

    particle_effects = normalize_particle_effects(
        _expand_particle_presets(data.get("particle_effects"), _canvas_size(data.get("canvas_size"))))
    formats = _output_formats(data.get("output_formats"), particle=bool(particle_effects))

    meta_overrides = _object(data, "meta_overrides")
    if meta_overrides is not None:
        unknown = sorted(set(meta_overrides) - set(_META_OVERRIDE_KEYS))
        if unknown:
            raise ValueError(f"meta_overrides: unknown keys {unknown}; allowed {list(_META_OVERRIDE_KEYS)}")

    canvas = _canvas_size(data.get("canvas_size"))
    return AgentInput(
        text=_optional_string(data, "text") or "",
        ref_image_url=ref_image_url,
        use_ref_splitter=parse_optional_bool(data.get("use_ref_splitter"), "use_ref_splitter"),
        layer_urls=layer_urls,
        layer_positions=_layer_positions(data.get("layer_positions")),
        layer_rotations=parse_layer_rotations(_array_or_none(data, "layer_rotations"), len(layer_urls)),
        text_layers=parse_text_layers(_array_or_none(data, "text_layers")),
        preserve_layer_order=parse_optional_bool(
            data.get("preserve_layer_order"), "preserve_layer_order", default=True),
        canvas_size=canvas if canvas is not None else DEFAULT_CANVAS_SIZE,
        canvas_size_explicit="canvas_size" in data,
        duration_hint=_optional_positive(data, "duration_hint"),
        fps_hint=_optional_int(data, "fps_hint"),
        debug=parse_optional_bool(data.get("debug"), "debug"),
        output_format=_internal_format(formats),
        output_format_explicit=bool(data.get("output_formats")),
        enable_retrieval=parse_optional_bool(data.get("enable_retrieval"), "enable_retrieval"),
        particle_effects=particle_effects,
        edit_instruction=_optional_string(data, "edit_instruction"),
        base_dsl=base_dsl,
        parent_run_id=_optional_string(data, "parent_run_id"),
        regenerate=parse_optional_bool(data.get("regenerate"), "regenerate"),
        target_layers=_string_list(data, "target_layers"),
        replacement_assets=replacement_assets,
        meta_overrides=meta_overrides,
    )


# --- references --------------------------------------------------------------

def _scheme(value: str) -> str:
    try:
        return urlsplit(value).scheme.lower()
    except ValueError:
        return ""


def _localize(
    value: str, field: str, *, base_dir: Path, asset_store: Optional[AssetStore], image: bool,
    allow_file_urls: bool = True,
) -> str:
    """A path -> ``file://`` URL (relative to ``base_dir``); a ``data:`` image ->
    stored file's ``file://`` URL (unchanged without an ``asset_store`` or with
    file URLs off); any other URL unchanged, an unsupported scheme included
    (the request URL check rejects it). With file URLs off a path or a
    ``file://`` URL raises before any file-system access."""
    if not value.strip():
        raise ValueError(f"{field} must not be empty")
    local = is_local_path(value)
    scheme = "" if local else _scheme(value)
    if not allow_file_urls and (local or scheme == "file"):
        raise ValueError(
            f"{field}: local paths and file:// URLs are not allowed by this configuration "
            "(allow_file_urls is off)"
        )
    if local:
        return path_to_file_url(base_dir / value)
    if scheme == "data" and image and asset_store is not None and allow_file_urls:
        try:
            raw, extension = decode_raster_data_uri(value)
        except ImageResourceError as exc:
            raise ValueError(f"{field}: {exc}") from None
        try:
            return asset_store(raw, f"request_image.{extension}")
        except Exception as exc:
            # Not the request's fault: an image-store failure (IMAGE_RESOURCE_FAILED).
            raise ImageResourceError(f"{field}: saving the image to the local store failed: {exc}") from exc
    return value


# --- particle presets ------------------------------------------------------------

_PRESET_KEY = "preset"


def _names_preset(item: Any) -> bool:
    return isinstance(item, Mapping) and _PRESET_KEY in item


def _preset_id(item: Mapping[str, Any], index: int) -> str:
    """The preset id of a ``{"preset": "<id>"}`` item (checked, not loaded)."""
    field = f"particle_effects[{index}]"
    extra = sorted(str(key) for key in item if key != _PRESET_KEY)
    if extra:
        raise ValueError(f"{field}: an item that names a preset takes no other keys, got {extra}")
    preset_id = item[_PRESET_KEY]
    if not isinstance(preset_id, str) or not preset_id.strip():
        raise TypeError(f"{field}.preset must be a non-empty string, not {_json_type(preset_id)}")
    return preset_id.strip()


def _expand_particle_presets(raw: Any, canvas: Optional[Tuple[int, int]] = None) -> Any:
    """``particle_effects`` with each ``{"preset": "<id>"}`` item replaced by
    that built-in preset's ``particle_effect`` (scaled to the request's
    ``canvas_size`` when one is given); anything else is left for
    ``normalize_particle_effects`` to check. An unknown id is a ``ValueError``
    that names the built-in ids."""
    if not isinstance(raw, list) or not any(_names_preset(item) for item in raw):
        return raw
    from .presets import PresetError, load_particle_preset, particle_preset_ids

    expanded: List[Any] = []
    for index, item in enumerate(raw):
        if not _names_preset(item):
            expanded.append(item)
            continue
        preset_id = _preset_id(item, index)
        known = particle_preset_ids()
        if preset_id not in known:
            raise ValueError(f"particle_effects[{index}]: unknown particle preset {preset_id!r}; "
                             f"built-in presets: {', '.join(known) if known else 'none'}")
        try:
            preset = load_particle_preset(preset_id)
            expanded.append(preset.particle_effect_for_canvas(*canvas) if canvas else preset.particle_effect)
        except PresetError as exc:
            raise ValueError(f"particle_effects[{index}]: {exc}") from None
    return expanded


def particle_effect_presets(data: Any) -> List[Optional[str]]:
    """For each item of a request object's ``particle_effects``: the built-in
    preset id it names (``{"preset": "<id>"}``), else None (an effect given
    inline). Reads the request as ``parse_request`` received it."""
    raw = data.get("particle_effects") if isinstance(data, Mapping) else None
    if not isinstance(raw, list):
        return []
    return [_preset_id(item, index) if _names_preset(item) else None for index, item in enumerate(raw)]


def particle_effect_sources(effects: Sequence[Mapping[str, Any]],
                            presets: Sequence[Optional[str]]) -> List[Dict[str, Any]]:
    """Where each normalized effect came from: ``{"preset": "<id>" | None,
    "layer_ids": [...]}`` per effect, in order. ``presets`` is
    ``particle_effect_presets`` of the same request. A None preset is an
    effect given inline: ``kiwibeat convert`` then needs its Galacean Effects
    scene from ``--particle-source``. The context files list the preset
    entries (only) as their ``particle_sources``, the form
    ``kiwibeat.context.particle_sources`` reads."""
    return [
        {
            "preset": presets[index] if index < len(presets) else None,
            "layer_ids": [str(layer.get("id")) for layer in effect.get("particle_layers") or []
                          if isinstance(layer, Mapping)],
        }
        for index, effect in enumerate(effects)
    ]


# --- typed field readers ----------------------------------------------------------

def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "an array"
    if isinstance(value, dict):
        return "an object"
    return type(value).__name__


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _optional_string(data: Dict[str, Any], key: str) -> Optional[str]:
    value = data.get(key)
    if value is None or isinstance(value, str):
        return value
    raise TypeError(f"{key} must be a string, not {_json_type(value)}")


def _array_or_none(data: Dict[str, Any], key: str) -> Optional[list]:
    value = data.get(key)
    if value is None or isinstance(value, list):
        return value
    raise TypeError(f"{key} must be an array, not {_json_type(value)}")


def _string_list(data: Dict[str, Any], key: str) -> List[str]:
    items = _array_or_none(data, key) or []
    for index, item in enumerate(items):
        if not isinstance(item, str):
            raise TypeError(f"{key}[{index}] must be a string, not {_json_type(item)}")
    return list(items)


def _object(data: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    value = data.get(key)
    if value is None or isinstance(value, dict):
        return value
    raise TypeError(f"{key} must be an object, not {_json_type(value)}")


def _optional_number(data: Dict[str, Any], key: str) -> Optional[float]:
    value = data.get(key)
    if value is None or _is_number(value):
        return value
    raise TypeError(f"{key} must be a number, not {_json_type(value)}")


def _optional_positive(data: Dict[str, Any], key: str) -> Optional[float]:
    value = _optional_number(data, key)
    if value is not None and value <= 0:
        raise ValueError(f"{key} must be positive, got {value!r}")
    return value


def _optional_int(data: Dict[str, Any], key: str) -> Optional[int]:
    """A positive integer (``fps_hint``)."""
    value = _optional_positive(data, key)
    if value is None:
        return None
    if int(value) != value:
        raise ValueError(f"{key} must be an integer, got {value!r}")
    return int(value)


def _canvas_size(value: Any) -> Optional[Tuple[int, int]]:
    if value is None:
        return None
    if (
        not isinstance(value, list) or len(value) != 2
        or not all(_is_number(v) and v > 0 and int(v) == v for v in value)
    ):
        raise ValueError(f"canvas_size must be [width, height] with two positive integers, got {value!r}")
    return int(value[0]), int(value[1])


def _layer_positions(value: Any) -> List[Optional[Tuple[float, float, float, float]]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(f"layer_positions must be an array, not {_json_type(value)}")
    out: List[Optional[Tuple[float, float, float, float]]] = []
    for index, item in enumerate(value):
        if item is None:
            out.append(None)
            continue
        if not isinstance(item, list) or len(item) != 4 or not all(_is_number(v) for v in item):
            raise ValueError(
                f"layer_positions[{index}] must be null or [x, y, width, height] (four numbers), got {item!r}"
            )
        out.append(tuple(item))
    return out


def _output_formats(raw: Any, *, particle: bool) -> List[str]:
    """``output_formats`` as a list or comma string; ``dsl`` = ``ir``; default
    ``["ir"]``. Particle requests accept only ``ir``."""
    if raw is None or raw == "" or raw == []:
        formats = ["ir"]
    else:
        if isinstance(raw, str):
            items = [item.strip() for item in raw.split(",") if item.strip()]
            if not items:
                raise ValueError(f"output_formats names no format: {raw!r}")
        elif isinstance(raw, list):
            items = raw
        else:
            raise TypeError(f"output_formats must be an array or a comma-separated string, not {_json_type(raw)}")
        formats = []
        for item in items:
            key = item.strip().lower() if isinstance(item, str) else None
            if key not in _FORMAT_ALIASES:
                raise ValueError(f"unsupported output format {item!r}; choose from ir/dsl, lottie, ge")
            formats.append(_FORMAT_ALIASES[key])
        formats = list(dict.fromkeys(formats))
    if particle and formats != ["ir"]:
        raise ValueError("particle_effects requests only support output_formats ['ir']")
    return formats


def _internal_format(formats: List[str]) -> OutputFormat:
    """The pipeline's single format: the most demanding one asked for (ge needs
    lottie, which needs ir)."""
    if "ge" in formats:
        return OutputFormat.GE
    if "lottie" in formats:
        return OutputFormat.LOTTIE
    return OutputFormat.IR
