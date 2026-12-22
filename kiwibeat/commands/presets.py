"""``kiwibeat presets``: the built-in particle presets (``kiwibeat.presets``).

Four subcommands, each printing one JSON object on stdout:

- ``list``: ``{"ok": true, "presets": [{"id", "title", "use_cases",
  "default_size", "motion_profile", "layer_ids"}]}``; ``motion_profile`` is
  the preset's ``behavior_summary`` (one sentence);
- ``show <id>``: ``{"ok": true, "preset": {...}}``: every field of its
  ``preset.json`` (``particle_effect`` included), ``ge_source`` as an absolute
  path, plus ``folder``, ``layer_ids`` and ``textures`` (absolute paths);
- ``request <id> [<id> ...] --out request.json [--text ...] [--canvas W H]``:
  writes a request file whose ``particle_effects`` holds the presets'
  request items, placed on the canvas (``ParticlePreset.particle_effect_for_canvas``;
  default canvas: the first preset's ``default_size``), with an empty
  ``layer_urls`` to fill in. Prints ``{"ok": true, "request", "presets",
  "canvas_size", "particle_layer_ids", "notes"}``. An existing file is
  refused unless ``--force``;
- ``export <id> --out <folder>``: copies the preset folder (``preset.json``,
  ``source.ge.json``, ``textures/``, ``draw_textures.py``) for editing.
  ``--out`` must be new, empty, or a folder this command wrote (it holds a
  ``.kiwibeat-preset`` marker), whose preset files are then replaced; other
  files there are kept. Prints ``{"ok": true, "preset", "folder", "files",
  "notes"}`` (``files`` relative to ``folder``).

Failures exit 1 with ``{"ok": false, "error_code": "INVALID_REQUEST",
"error_stage", "retryable", "error_message"}`` (unknown preset, bad
``--canvas``, an ``--out`` that is refused, a broken preset folder).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .. import presets as presets_module
from ..core.errors import RouterError

MARKER_FILE = ".kiwibeat-preset"
# What `export` copies from a preset folder (and replaces in a marked --out folder).
_EXPORT_SKIP = {"__pycache__"}


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "presets",
        help="list the built-in particle presets, show one, or write a request or a copy from them",
        description=(
            "Built-in particle presets: Galacean Effects particle scenes with their request items "
            "(particle_effects). `list` and `show` describe them, `request` writes a request file "
            "that uses them, `export` copies a preset folder so you can edit it."
        ),
    )
    actions = parser.add_subparsers(dest="presets_action", metavar="<action>")
    actions.required = True

    listing = actions.add_parser("list", help="list the presets (one JSON object)")
    listing.set_defaults(handler=run)

    show = actions.add_parser("show", help="the full metadata and request item of one preset")
    show.add_argument("preset", help="preset id (see `kiwibeat presets list`)")
    show.set_defaults(handler=run)

    request = actions.add_parser(
        "request",
        help="write a request file whose particle_effects use one or more presets",
        description=(
            "Write a request file whose particle_effects hold the presets' request items, placed on "
            "the canvas (a full-canvas preset is scaled to cover it, a local one to fit, keeping its "
            "aspect ratio). Add your layer images to layer_urls (a particle request needs at least "
            "one) and a text, then run `kiwibeat prepare` or `kiwibeat generate`."
        ),
    )
    request.add_argument("preset", nargs="+", help="preset ids, each at most once")
    request.add_argument("--out", required=True, help="request file to write (refused when it exists, unless --force)")
    request.add_argument("--text", help="what to animate: written as the request's \"text\"")
    request.add_argument("--canvas", nargs=2, type=float, metavar=("W", "H"),
                         help="canvas size in pixels (default: the first preset's default size)")
    request.add_argument("--force", action="store_true", help="overwrite an existing --out file")
    request.set_defaults(handler=run)

    export = actions.add_parser(
        "export",
        help="copy a preset folder for editing",
        description=(
            "Copy a preset folder (preset.json, source.ge.json, textures/, draw_textures.py) into --out. "
            "--out must be new, empty, or an earlier export (it holds a .kiwibeat-preset marker), whose "
            "preset files are then replaced."
        ),
    )
    export.add_argument("preset", help="preset id")
    export.add_argument("--out", required=True,
                        help="output folder: new, empty, or one an earlier export wrote; any other folder is refused")
    export.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    from .. import cli  # lazy: cli imports the commands

    try:
        action = args.presets_action
        if action == "list":
            result = list_presets()
        elif action == "show":
            result = show_preset(args.preset)
        elif action == "request":
            result = write_request(args.preset, Path(args.out), text=args.text, canvas=args.canvas,
                                   force=bool(args.force))
        else:
            result = export_preset(args.preset, Path(args.out))
        code = 0
    except Exception as exc:  # every failure becomes the failure JSON
        result = cli._failure(exc)
        code = 1
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return code


# --- the actions -----------------------------------------------------------------------

def list_presets() -> Dict[str, Any]:
    rows = []
    for preset in _load_all():
        effect = preset.particle_effect
        rows.append({
            "id": preset.id,
            "title": preset.title,
            "use_cases": list(preset.use_cases),
            "default_size": list(preset.default_size),
            "motion_profile": effect["motion_profile"]["behavior_summary"],
            "layer_ids": list(preset.layer_ids),
        })
    return {"ok": True, "presets": rows}


def show_preset(preset_id: str) -> Dict[str, Any]:
    preset = _load(preset_id)
    try:
        data = json.loads((preset.folder / presets_module.PRESET_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise _invalid(f"particle preset {preset_id!r} cannot be read: {exc}") from None
    data["ge_source"] = str(preset.ge_source_path)
    data["folder"] = str(preset.folder)
    data["layer_ids"] = list(preset.layer_ids)
    data["textures"] = [str(path) for path in _textures(preset)]
    return {"ok": True, "preset": data}


def write_request(preset_ids: Sequence[str], out: Path, *, text: Optional[str] = None,
                  canvas: Optional[Sequence[float]] = None, force: bool = False) -> Dict[str, Any]:
    duplicated = sorted({item for item in preset_ids if list(preset_ids).count(item) > 1})
    if duplicated:
        raise _invalid(f"each preset may be named once (their particle layer ids would clash): {duplicated}")
    from ..core.particle_contract import MAX_PARTICLE_EFFECTS

    if len(preset_ids) > MAX_PARTICLE_EFFECTS:
        raise _invalid(f"a request takes at most {MAX_PARTICLE_EFFECTS} particle effects, got {len(preset_ids)} presets")
    chosen = [_load(preset_id) for preset_id in preset_ids]
    if canvas is None:
        width, height = chosen[0].default_size
    else:
        width, height = (_number(value) for value in canvas)
        if not (width > 0 and height > 0):
            raise _invalid(f"--canvas must be two positive numbers, got {canvas[0]:g} {canvas[1]:g}")
    target = out.expanduser().resolve()
    if target.is_dir():
        raise _invalid(f"--out {target} is a folder; name the request file to write")
    if (target.exists() or target.is_symlink()) and not force:
        raise _invalid(f"--out {target} exists; pass --force to overwrite it")
    if not target.parent.is_dir():
        raise _invalid(f"--out {target}: the folder {target.parent} does not exist")

    effects = [preset.particle_effect_for_canvas(width, height) for preset in chosen]
    request: Dict[str, Any] = {}
    if text and text.strip():
        request["text"] = text.strip()
    request["canvas_size"] = [width, height]
    request["layer_urls"] = []
    request["particle_effects"] = effects
    from ..context import write_json

    write_json(target, request)

    notes = ['add your layer images to "layer_urls" (bottom to top): a particle request needs at least one']
    if "text" not in request:
        notes.append('request has no "text": add what to animate before running prepare / generate')
    for preset in chosen:
        if (width, height) != tuple(float(v) for v in preset.default_size):
            how = "cover" if preset.covers_canvas else "fit"
            notes.append(f"{preset.id}: authored on {preset.default_size[0]}x{preset.default_size[1]}; its particle "
                         f"area was scaled to {how} the {width:g}x{height:g} canvas (how it behaves at other sizes: "
                         f"scaling_note of `kiwibeat presets show {preset.id}`)")
    return {
        "ok": True,
        "request": str(target),
        "presets": [preset.id for preset in chosen],
        "canvas_size": [width, height],
        "particle_layer_ids": [layer_id for preset in chosen for layer_id in preset.layer_ids],
        "notes": notes,
    }


def export_preset(preset_id: str, out: Path) -> Dict[str, Any]:
    preset = _load(preset_id)
    folder = out.expanduser().resolve()
    sources = _preset_files(preset.folder)
    _check_folder(folder, sources)
    _claim_folder(folder, sources)
    for relative in sources:
        destination = folder / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(preset.folder / relative, destination)
    return {
        "ok": True,
        "preset": preset.id,
        "folder": str(folder),
        "files": [path.as_posix() for path in sources],
        "notes": ["texture URLs in source.ge.json are relative to this folder; run draw_textures.py here to "
                  "redraw the textures; keep the particle layer ids (kb_<preset id>_...) and bindings in "
                  "step with source.ge.json"],
    }


# --- helpers ---------------------------------------------------------------------------

def _invalid(message: str) -> RouterError:
    error = RouterError(message)
    error.stage = "request_setup"
    return error


def _number(value: Any) -> float:
    number = float(value)
    return int(number) if number.is_integer() else number


def _load(preset_id: str) -> "presets_module.ParticlePreset":
    try:
        return presets_module.load_particle_preset(preset_id)
    except presets_module.PresetError as exc:
        raise _invalid(str(exc)) from None


def _load_all() -> List["presets_module.ParticlePreset"]:
    try:
        return presets_module.load_particle_presets()
    except presets_module.PresetError as exc:
        raise _invalid(str(exc)) from None


def _textures(preset: "presets_module.ParticlePreset") -> List[Path]:
    try:
        return preset.texture_files()
    except presets_module.PresetError as exc:
        raise _invalid(str(exc)) from None


def _preset_files(folder: Path) -> List[Path]:
    """Regular files of a preset folder, relative, sorted (caches and dot files left out)."""
    found = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if any(part in _EXPORT_SKIP or part.startswith(".") for part in relative.parts):
            continue
        if path.is_file() and not path.is_symlink():
            found.append(relative)
    return found


def _check_folder(folder: Path, files: Sequence[Path]) -> None:
    """Refuse a file, a non-empty folder without the marker, or a marked folder
    where one of the preset's paths is not what export writes there. Nothing is
    changed here."""
    if folder.exists() and not folder.is_dir():
        raise _invalid(f"--out {folder} exists and is not a folder")
    if not folder.is_dir() or not any(folder.iterdir()):
        return
    if not (folder / MARKER_FILE).is_file():
        raise _invalid(f"--out {folder} is a non-empty folder that kiwibeat presets export did not write (it has "
                       f"no {MARKER_FILE} marker); choose an empty or new folder")
    for relative in files:
        path = folder / relative
        for parent in reversed(list(relative.parents)[:-1]):  # textures/ ... must be real folders
            if (folder / parent).is_symlink() or ((folder / parent).exists() and not (folder / parent).is_dir()):
                raise _invalid(f"--out {folder}: {parent.as_posix()} is not a folder export wrote; move it away or "
                               "choose an empty or new folder")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise _invalid(f"--out {folder}: {relative.as_posix()} is not a file export wrote; move it away or "
                           "choose an empty or new folder")


def _claim_folder(folder: Path, files: Sequence[Path]) -> None:
    """Create and mark ``folder`` (the marker first), then remove the preset files
    an earlier export wrote; other files stay."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER_FILE).write_text(
        "Written by `kiwibeat presets export`; a new export replaces the preset files here "
        "(preset.json, source.ge.json, textures/, draw_textures.py) and keeps any other file.\n",
        encoding="utf-8")
    for relative in files:
        path = folder / relative
        if path.is_file() and not path.is_symlink():
            path.unlink()
