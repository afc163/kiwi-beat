"""Built-in particle presets.

Each preset is a folder ``particles/<id>/`` shipped as package data:

    preset.json       metadata, the request item, the bindings (see ``ParticlePreset``)
    source.ge.json    the Galacean Effects particle scene (GE >= 3.5), textures by relative path
    textures/*.png    the particle textures (drawn by ``draw_textures.py`` in the same folder)

``preset.json``::

    {
      "id": "confetti",                       # folder name; lowercase letters, digits, "_"
      "title": "...", "description": "...", "use_cases": ["..."],
      "default_size": [750, 1000],            # canvas the preset was authored for
      "authoring_bounds": [x, y, w, h],       # the area the particles cover on that canvas
      "scaling_note": "...",                  # how far the preset can be resized
      "entry_edge": "top",                    # optional: "top" / "bottom" for canvas-covering presets
      "ge_source": "source.ge.json",
      "ge_version": "3.9",                    # the "version" of source.ge.json
      "bindings": {"<particle layer id>": "<GE item id>"},
      "texture_fills": {"<GE ParticleSystem component id>": 0.18},  # optional
      "particle_effect": {...}                # one item of a request's "particle_effects"
    }

``texture_fills`` is the mean alpha (0, 1] of each system's texture: design-bridge's
``particleTextureFills`` (its sprite-size compensation needs it for textures it has not
measured). Texture URLs in ``source.ge.json`` are relative to the preset folder.

Particle layer ids start with ``kb_<preset id>_`` so a DSL layer can be traced back to
its preset (``preset_for_layer``). See ``README.md`` next to this file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PARTICLES_DIR = Path(__file__).resolve().parent / "particles"
PRESET_FILE = "preset.json"
LAYER_ID_PREFIX = "kb_"
# A local (not canvas-covering) preset is never auto-scaled below this factor.
MIN_LOCAL_SCALE = 0.6
_ID = re.compile(r"^[a-z][a-z0-9_]*$")


class PresetError(ValueError):
    """An unknown preset id, or a preset folder that cannot be read."""


@dataclass(frozen=True)
class ParticlePreset:
    id: str
    title: str
    description: str
    use_cases: Tuple[str, ...]
    default_size: Tuple[int, int]
    authoring_bounds: Tuple[float, float, float, float]
    scaling_note: str
    ge_version: str
    folder: Path
    ge_source_path: Path
    bindings: Dict[str, str] = field(default_factory=dict)
    # GE ParticleSystem component id -> mean alpha of its texture, in (0, 1].
    texture_fills: Dict[str, float] = field(default_factory=dict)
    # One item of a request's ``particle_effects`` (a fresh copy on every access).
    _particle_effect: Dict[str, Any] = field(default_factory=dict, repr=False)
    # "top" / "bottom": the canvas edge the particles of a canvas-covering preset enter from.
    entry_edge: Optional[str] = None

    @property
    def particle_effect(self) -> Dict[str, Any]:
        return json.loads(json.dumps(self._particle_effect))

    @property
    def layer_ids(self) -> Tuple[str, ...]:
        return tuple(self.bindings)

    @property
    def covers_canvas(self) -> bool:
        """True when the particles cover the whole authored canvas (a full-screen effect)."""
        return tuple(self.authoring_bounds) == (0.0, 0.0, float(self.default_size[0]), float(self.default_size[1]))

    def particle_effect_for_canvas(self, width: float, height: float) -> Dict[str, Any]:
        """``particle_effect`` placed on a ``width`` x ``height`` canvas.

        Every particle layer box is scaled by one factor (the contract keeps
        the aspect ratio): a preset that ``covers_canvas`` is scaled to cover
        the new canvas, centred horizontally, with its ``entry_edge`` (top or
        bottom) kept on the canvas edge; any other one is scaled to fit (not
        below ``MIN_LOCAL_SCALE``) and its centre moves in proportion to the canvas. Values are rounded to
        0.01 px. On ``default_size`` this is ``particle_effect`` unchanged.
        """
        width, height = float(width), float(height)
        if not (width > 0 and height > 0):
            raise PresetError(f"canvas size must be positive, got {width:g} x {height:g}")
        effect = self.particle_effect
        base_w, base_h = self.default_size
        if (width, height) == (float(base_w), float(base_h)):
            return effect
        ratio_x, ratio_y = width / base_w, height / base_h
        if self.covers_canvas:
            scale = max(ratio_x, ratio_y)
        else:
            # A local effect follows the smaller side, but not below the size it still reads at.
            scale = max(min(ratio_x, ratio_y), MIN_LOCAL_SCALE)
        for layer in effect["particle_layers"]:
            x, y, z = layer["position"]["value"]
            box_h = layer["height"] * scale
            if self.covers_canvas:
                # Keep the edge the particles enter from on the canvas edge: on a canvas
                # of another aspect a centred cover box would push it off the canvas.
                centre_y = {"top": box_h / 2, "bottom": height - box_h / 2}.get(self.entry_edge, height / 2)
                centre = (width / 2, centre_y)
            else:
                centre = (x * ratio_x, y * ratio_y)
            layer["width"] = _rounded(layer["width"] * scale)
            layer["height"] = _rounded(box_h)
            layer["position"] = {"a": False, "value": [_rounded(centre[0]), _rounded(centre[1]), z]}
        return effect

    def texture_files(self) -> List[Path]:
        """The texture files ``source.ge.json`` refers to, in its ``images`` order."""
        try:
            scene = json.loads(self.ge_source_path.read_text(encoding="utf-8"))
            urls = [str(image["url"]) for image in scene.get("images") or []]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise PresetError(f"particle preset {self.id!r}: cannot read {self.ge_source_path.name}: {exc}") from None
        return [self.folder / url for url in urls]


def _rounded(value: float) -> float:
    number = round(float(value), 2)
    return int(number) if number.is_integer() else number


def particle_preset_ids() -> List[str]:
    """Ids of the built-in particle presets, sorted."""
    if not PARTICLES_DIR.is_dir():
        return []
    return sorted(path.name for path in PARTICLES_DIR.iterdir() if (path / PRESET_FILE).is_file())


def load_particle_preset(preset_id: str) -> ParticlePreset:
    """The built-in preset ``preset_id``; ``PresetError`` when there is none."""
    if not isinstance(preset_id, str) or not _ID.match(preset_id):
        raise PresetError(f"invalid particle preset id {preset_id!r}")
    folder = PARTICLES_DIR / preset_id
    path = folder / PRESET_FILE
    if not path.is_file():
        known = ", ".join(particle_preset_ids()) or "none"
        raise PresetError(f"unknown particle preset {preset_id!r} (built in: {known})")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        preset = ParticlePreset(
            id=str(data["id"]),
            title=str(data["title"]),
            description=str(data["description"]),
            use_cases=tuple(str(item) for item in data.get("use_cases", [])),
            default_size=(int(data["default_size"][0]), int(data["default_size"][1])),
            authoring_bounds=tuple(float(v) for v in data["authoring_bounds"]),  # type: ignore[arg-type]
            scaling_note=str(data.get("scaling_note", "")),
            ge_version=str(data["ge_version"]),
            folder=folder,
            ge_source_path=folder / str(data["ge_source"]),
            bindings={str(k): str(v) for k, v in data["bindings"].items()},
            texture_fills={str(k): float(v) for k, v in (data.get("texture_fills") or {}).items()},
            _particle_effect=data["particle_effect"],
            entry_edge=data.get("entry_edge") if data.get("entry_edge") in ("top", "bottom") else None,
        )
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise PresetError(f"particle preset {preset_id!r} cannot be read: {exc}") from None
    if preset.id != preset_id or len(preset.authoring_bounds) != 4 or not preset.ge_source_path.is_file():
        raise PresetError(f"particle preset {preset_id!r} is incomplete")
    if not all(0 < value <= 1 for value in preset.texture_fills.values()):
        raise PresetError(f"particle preset {preset_id!r}: texture_fills must be in (0, 1]")
    return preset


def load_particle_presets() -> List[ParticlePreset]:
    return [load_particle_preset(preset_id) for preset_id in particle_preset_ids()]


def preset_for_layer(layer_id: Any) -> Optional[ParticlePreset]:
    """The built-in preset that owns the particle layer id ``layer_id``, if any."""
    if not isinstance(layer_id, str) or not layer_id.startswith(LAYER_ID_PREFIX):
        return None
    for preset in load_particle_presets():
        if layer_id in preset.bindings:
            return preset
    return None
