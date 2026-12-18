"""``kiwibeat split``: one flat reference image -> local layer images and a
request file that ``kiwibeat prepare`` / ``kiwibeat generate`` accept.

Two ways to get the layers:

- **Public API** (``--provider gemini`` or ``ming``, default
  ``KIWIBEAT_SPLITTER``; key, base URL and model from ``KIWIBEAT_SPLIT_*``, see
  ``kiwibeat.splitter.settings``): calls a public layer-decomposition API with
  the caller's own key;
- **Pre-separated full-canvas layers** (``--from-layers <file>...`` or
  ``--from-layers <folder>``): no API call and no key. Takes full-canvas
  registered layer images (for example from a host agent's built-in Nano Banana
  image tool or exported from Google AI Studio web UI), crops each layer to its
  visible pixels and maps its box to ``--image``.

Writes into ``--out``:

- ``layers/NN-<role>.png``: every layer cropped to its visible pixels
  (transparent PNG), numbered bottom to top in the provider's (or caller's) order;
- ``request.json``: ``layer_urls`` (paths relative to the request file,
  in that order), ``layer_positions`` (``[x, y, w, h]`` in the reference
  image's pixels), ``canvas_size`` (the reference image's size),
  ``preserve_layer_order: false``, ``text`` when ``--text`` is given and
  ``particle_effects: [{"preset": "<id>"}, ...]`` when ``--preset`` names
  built-in particle presets (``kiwibeat presets list``; each id once, in the
  order given; ``prepare`` expands them and scales them to ``canvas_size``);
- ``.kiwibeat-split``: the marker of a folder this command wrote. A later
  run into a folder with the marker removes ``request.json`` and the
  ``layers/NN-<role>.png`` files only; any other non-empty folder is refused.

The layer order is a hint, not a guarantee: ``preserve_layer_order`` is false,
so the animation model chooses the z order.

Prints one JSON object on stdout: ``{"ok": true, "request": "<abs path>",
"layers": [{"file", "position", "role"}], "canvas_size": [w, h], "provider",
"model", "layer_order", "presets", "notes"}`` (exit 0; ``layer_order`` says
where the hint comes from: ``bottom_to_top_documented`` when the provider
documents its order, ``caller_supplied`` for ``--from-layers``, else
``not_guaranteed``; ``presets`` only with ``--preset``);
or the failure object of the other commands (``ok: false``, ``error_code``,
``error_stage``, ``retryable``, ``error_message``; exit 1) with ``error_code``
``SPLITTER_NOT_CONFIGURED`` (no provider or no key), ``SPLITTER_FAILED``,
``SPLITTER_TIMEOUT``, ``INVALID_REQUEST`` (bad ``--image`` / ``--from-layers``
/ ``--out``, or an unknown ``--preset`` id: refused before any provider call
or file write), ``IMAGE_RESOURCE_FAILED`` (an ``--image`` URL that cannot be
downloaded) or ``CONFIG_INVALID``. The API key is never written to disk or
printed.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ..core.errors import ImageResourceError, RouterError, SplitterError
from ..core.local_files import MAX_LOCAL_IMAGE_BYTES, is_local_path, read_local_file, sniff_image
from ..presets import particle_preset_ids
from ..splitter.base import build_public_splitter
from ..splitter.layers import (
    LAYER_FILE_NAME,
    PlacedLayer,
    image_size,
    is_opaque,
    layer_file_name,
    open_rgba,
    place_full_canvas,
    same_aspect,
)
from ..splitter.public import SplitLayers, read_reference
from ..splitter.settings import (
    PROVIDERS,
    SPLIT_STAGE,
    env_secrets,
    load_splitter_settings,
    provider_from_env,
)

logger = logging.getLogger(__name__)

LAYERS_DIR = "layers"
REQUEST_FILE = "request.json"
MARKER_FILE = ".kiwibeat-split"
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "split",
        help="split a flat reference image into layer images and write a request file",
        description=(
            "Split one flat reference image into transparent layer images with a public "
            "layer-decomposition API (your own key) or from pre-separated full-canvas layer images "
            "(--from-layers, no key), and write layers/NN-<role>.png and request.json (layer_urls, "
            "layer_positions, canvas_size) into --out, ready for `kiwibeat prepare` or "
            "`kiwibeat generate`. The layers are numbered bottom to top as a hint only: "
            "request.json sets preserve_layer_order to false, so the animation model chooses the "
            "z order. --preset adds built-in particle presets to request.json (particle_effects). "
            "For API providers, the key comes from KIWIBEAT_SPLIT_API_KEY; "
            "KIWIBEAT_SPLIT_BASE_URL and KIWIBEAT_SPLIT_MODEL change the endpoint and the model."
        ),
    )
    parser.add_argument("--image", required=True, help="reference image: a local path or an http(s) URL")
    parser.add_argument("--out", required=True,
                        help="output folder: new, empty, or an earlier split output (its "
                             f"{MARKER_FILE} marker), whose request.json and layer images are replaced")
    parser.add_argument("--provider", choices=PROVIDERS,
                        help="gemini (Gemini API image model) or ming (ming-image layer model, OpenAI "
                             "image-edits protocol); default: KIWIBEAT_SPLITTER")
    parser.add_argument("--from-layers", nargs="+", metavar="PATH",
                        help="local full-canvas aligned layer images (bottom to top), or one folder "
                             "holding them: crop and map them to --image without calling an API")
    parser.add_argument("--text", help="what to animate: written to request.json as \"text\"")
    parser.add_argument("--layers-description",
                        help="optional layer plan sent to the provider (which layers to separate)")
    parser.add_argument("--preset", dest="presets", action="extend", nargs="+", metavar="ID",
                        help="built-in particle preset ids (see `kiwibeat presets list`), several after one "
                             "flag and/or by repeating it: written to request.json as "
                             "\"particle_effects\": [{\"preset\": ID}, ...], each id once, in order")
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    from .. import cli  # lazy: cli imports the commands

    secrets = sorted(set(cli._secret_values()) | set(env_secrets()), key=len, reverse=True)
    root = logging.getLogger()
    previous = root.level
    handler = cli._configure_logging(bool(args.verbose), secrets)
    try:
        try:
            result = split(
                image=args.image, out_dir=Path(args.out), provider=args.provider,
                from_layers=args.from_layers, text=args.text,
                layers_description=args.layers_description, presets=args.presets,
            )
            code = 0
        except Exception as exc:  # every failure becomes the failure JSON
            result = cli._failure(exc)
            code = 1
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)
    sys.stdout.write(cli._redact(json.dumps(result, ensure_ascii=False, default=str), secrets) + "\n")
    sys.stdout.flush()
    return code


def split(*, image: str, out_dir: Path, provider: Optional[str] = None,
          from_layers: Optional[Sequence[str]] = None, text: Optional[str] = None,
          layers_description: Optional[str] = None,
          presets: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    preset_ids = _preset_ids(presets)
    folder = out_dir.resolve()
    _check_folder(folder)
    if from_layers is not None:
        if provider is not None or layers_description is not None:
            raise _invalid("--from-layers cannot be used with --provider or --layers-description")
        layer_paths = _resolve_layer_paths(from_layers)
        raw = _read_image(image, env_secrets())
        result = _place_local_layers(raw, layer_paths)
        provider_name, model_name, order_kind = "local", "from-layers", "caller_supplied"
        order_who = "caller's"
    else:
        provider = provider or provider_from_env()
        if provider not in PROVIDERS:
            error = SplitterError(
                "No layer splitter provider: pass --provider gemini|ming, set KIWIBEAT_SPLITTER, "
                "or pass pre-separated full-canvas layers with --from-layers"
                + (" (the mock splitter returns no images)" if provider == "mock" else "")
            )
            error.not_configured = True
            error.stage = SPLIT_STAGE
            raise error
        settings = load_splitter_settings(provider)
        raw = _read_image(image, settings.secrets())
        splitter = build_public_splitter(settings, layers_description=layers_description)
        result = splitter.decompose(raw)
        provider_name, model_name = settings.provider, settings.model
        order_kind = "bottom_to_top_documented" if result.order_documented else "not_guaranteed"
        order_who = "provider's"

    _claim_folder(folder)
    count = len(result.layers)
    rows: List[Dict[str, Any]] = []
    urls: List[str] = []
    positions: List[List[int]] = []
    for index, layer in enumerate(result.layers):
        relative = f"{LAYERS_DIR}/{layer_file_name(index, count, layer.role)}"
        path = folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(layer.png_bytes())
        urls.append(relative)
        positions.append([int(value) for value in layer.box])
        rows.append({"file": str(path), "position": positions[-1], "role": layer.role})

    request: Dict[str, Any] = {}
    if text and text.strip():
        request["text"] = text.strip()
    request.update(
        layer_urls=urls,
        layer_positions=positions,
        canvas_size=list(result.canvas_size),
        # Neither provider keeps a stacking order (preserves_source_order is
        # False for both): the file order is a hint, the model decides.
        preserve_layer_order=False,
    )
    if preset_ids:
        request["particle_effects"] = [{"preset": preset_id} for preset_id in preset_ids]
    _write_json(folder / REQUEST_FILE, request)  # last: a failed run leaves none

    notes = list(result.notes)
    if "text" not in request:
        notes.append('request.json has no "text": add what to animate before running prepare / generate')
    notes.append(f"the layers are numbered bottom to top in the {order_who} order, a hint only: request.json "
                 "sets preserve_layer_order to false, so the animation model chooses the z order")
    for note in notes:
        logger.info("split_note %s", note)
    printed: Dict[str, Any] = {
        "ok": True,
        "request": str(folder / REQUEST_FILE),
        "layers": rows,
        "canvas_size": list(result.canvas_size),
        "provider": provider_name,
        "model": model_name,
        "layer_order": order_kind,
    }
    if preset_ids:
        printed["presets"] = preset_ids
    printed["notes"] = notes
    return printed


# --- input ---------------------------------------------------------------------------

def _read_image(value: str, secrets: List[str]) -> bytes:
    """The reference image: a local path (INVALID_REQUEST when unreadable) or
    a file:// / http(s) / data: URL (IMAGE_RESOURCE_FAILED when unreadable)."""
    if not value or not value.strip():
        raise _invalid("--image must not be empty")
    if is_local_path(value):
        path = Path(value).expanduser()
        if not path.is_file():
            raise _invalid(f"--image {path}: no such file")
        try:
            raw = read_local_file(path, MAX_LOCAL_IMAGE_BYTES)
        except (OSError, ValueError) as exc:
            raise _invalid(f"--image {path}: cannot read it: {exc}") from None
    else:
        try:
            raw = read_reference(value, secrets=secrets)
        except SplitterError as exc:
            error = ImageResourceError(str(exc))
            error.stage = "image_resources"
            raise error from None
    try:
        sniff_image(raw)
    except ValueError as exc:
        raise _invalid(f"--image is not a PNG, JPEG, WebP or GIF image: {exc}") from None
    return raw


def _resolve_layer_paths(entries: Sequence[str]) -> List[Path]:
    """Full-canvas layer image paths from ``--from-layers``: either one folder
    of image files (sorted by file name) or explicit local image file paths."""
    cleaned = [str(item or "").strip() for item in entries]
    if not cleaned or any(not item for item in cleaned):
        raise _invalid("--from-layers must name at least one image file or folder")
    if len(cleaned) == 1:
        single = Path(cleaned[0]).expanduser()
        if single.is_dir():
            paths = sorted(
                (item for item in single.iterdir()
                 if item.is_file() and not item.name.startswith(".") and item.suffix.lower() in _IMAGE_SUFFIXES),
                key=lambda item: item.name,
            )
            if not paths:
                raise _invalid(f"--from-layers {single}: folder holds no PNG, JPEG, WebP or GIF images")
            return paths
    paths = []
    for raw_path in cleaned:
        if not is_local_path(raw_path):
            raise _invalid(f"--from-layers {raw_path}: expected a local file path")
        path = Path(raw_path).expanduser()
        if path.is_dir():
            raise _invalid(f"--from-layers {path}: pass either one folder or a list of image files, not both")
        if not path.is_file():
            raise _invalid(f"--from-layers {path}: no such file")
        paths.append(path)
    return paths


def _place_local_layers(reference_raw: bytes, layer_paths: Sequence[Path]) -> SplitLayers:
    """Crop full-canvas registered layer images to their visible pixels and map
    each box to the ``reference_raw`` canvas."""
    try:
        source = image_size(reference_raw)
    except ValueError as exc:
        raise _invalid(f"--image cannot be decoded: {exc}") from None
    notes: List[str] = []
    layers: List[PlacedLayer] = []
    for index, path in enumerate(layer_paths):
        try:
            raw = read_local_file(path, MAX_LOCAL_IMAGE_BYTES)
            sniff_image(raw)
            image = open_rgba(raw)
        except (OSError, ValueError) as exc:
            raise _invalid(f"--from-layers {path}: {exc}") from None
        canvas = tuple(image.size)
        if not same_aspect(canvas, source):
            notes.append(f"layer {index} ({path.name}) is {canvas[0]}x{canvas[1]} for a "
                         f"{source[0]}x{source[1]} reference: its box was scaled per axis")
        placed = place_full_canvas(image, canvas=canvas, source=source)
        if placed is None:
            notes.append(f"layer {index} ({path.name}) is empty and was dropped")
            continue
        crop, box = placed
        opaque = is_opaque(image)
        if not layers and opaque:
            role = "background"
        else:
            role = "foreground"
            if opaque:
                notes.append(
                    f"layer {index} ({path.name}) is fully opaque and covers the whole canvas: "
                    "re-export foreground layers on a transparent PNG background so they do not "
                    "hide layers below"
                )
        layers.append(PlacedLayer(image=crop, box=box, role=role, provider_index=index))
    if not layers:
        raise _invalid("--from-layers produced no visible layers (every image was empty)")
    return SplitLayers(canvas_size=source, layers=layers, order_documented=True, notes=notes)


def _preset_ids(entries: Optional[Sequence[str]]) -> List[str]:
    """The ``--preset`` ids, each once (first occurrence, order kept); an id
    that is not a built-in particle preset is INVALID_REQUEST naming them."""
    ids = list(dict.fromkeys(str(item or "").strip() for item in entries or ()))
    if not ids:
        return []
    known = particle_preset_ids()
    unknown = [preset_id for preset_id in ids if preset_id not in known]
    if unknown:
        names = ", ".join(repr(preset_id) for preset_id in unknown)
        raise _invalid(f"--preset: unknown particle preset{'s' if len(unknown) > 1 else ''} {names}; "
                       f"built-in presets: {', '.join(known) if known else 'none'}")
    return ids


def _invalid(message: str) -> RouterError:
    error = RouterError(message)
    error.stage = "request_setup"
    return error


# --- the folder ------------------------------------------------------------------------

def _check_folder(folder: Path) -> None:
    """Refuse a file, or a non-empty folder without the marker of an earlier
    split (so a wrong ``--out`` never loses data), or a marked folder whose
    ``request.json`` / ``layers`` is not what split writes there (a regular
    file / folder). Nothing is changed here."""
    if folder.exists() and not folder.is_dir():
        raise _invalid(f"--out {folder} exists and is not a folder")
    if not folder.is_dir() or not any(folder.iterdir()):
        return
    if not (folder / MARKER_FILE).is_file():
        raise _invalid(f"--out {folder} is a non-empty folder that kiwibeat split did not write (it has no "
                       f"{MARKER_FILE} marker); choose an empty or new folder")
    for name, kind, is_kind in ((REQUEST_FILE, "file", Path.is_file), (LAYERS_DIR, "folder", Path.is_dir)):
        path = folder / name
        if path.is_symlink() or (path.exists() and not is_kind(path)):
            raise _invalid(f"--out {folder}: {name} is not a {kind} kiwibeat split wrote; move it away "
                           "or choose an empty or new folder")


def _claim_folder(folder: Path) -> None:
    """Create ``folder``, mark it, and remove what an earlier split wrote:
    ``request.json`` and the ``layers/NN-<role>.png`` files. The marker comes
    first, so a run that stops part-way still leaves a folder the next run
    may clean."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER_FILE).write_text(
        "Written by `kiwibeat split`; a new split run replaces request.json and the "
        "layers/NN-<role>.png files here.\n",
        encoding="utf-8")
    request = folder / REQUEST_FILE
    if request.is_file() and not request.is_symlink():
        request.unlink()
    layers = folder / LAYERS_DIR
    if layers.is_dir() and not layers.is_symlink():
        for path in layers.iterdir():
            if LAYER_FILE_NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink():
                path.unlink()


def _write_json(path: Path, value: Any) -> None:
    from ..context import write_json

    write_json(path, value)
