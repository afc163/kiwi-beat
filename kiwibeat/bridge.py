"""Thin wrapper around the Node scripts in ``bridge/`` (design-bridge).

``bridge/`` validates DSL with the design-bridge npm packages, converts it to
Lottie and Galacean Effects and builds the static preview page. It needs
Node 20.19 or newer and ``npm install`` run once inside that folder.

The folder is, in this order: ``KIWIBEAT_BRIDGE_DIR`` (when set it must be
the folder: no fallback); ``<package>/../bridge`` (a source checkout or an
editable install); ``./bridge`` in the current folder (a regular install run
from the repository root). A folder counts only when it holds ``convert.mjs``.
``KIWIBEAT_NODE`` overrides the ``node`` executable.

Particle Layers play in Galacean Effects only with the GE particle scene each
one comes from: a *particle source* (``ParticleSource``) is a GE scene file, a
``bindings`` map {particle layer id in the DSL: GE item id} and optional
``authoring_bounds`` [x, y, w, h] (the area the particles cover in the scene's
preview pixels) and ``texture_fills`` {ParticleSystem component or GE item id:
mean alpha of its texture, (0, 1]}. On disk it is a preset folder (holding
``preset.json``) or a small JSON file, both of the form
``{"ge_source": "x.ge.json", "bindings": {...}, "authoring_bounds": [...],
"texture_fills": {...}}`` with ``ge_source`` relative to that file's folder;
texture URLs inside the GE scene are relative to the scene's own folder.
``convert`` and ``validate_dsl`` pass sources to Node as a JSON list (absolute
paths); ``bridge/particles.mjs`` does the design-bridge work.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

MIN_NODE = (20, 19, 0)
_DEFAULT_TIMEOUT = 120.0
# Next to the package: the repository's bridge folder in a source checkout.
_PACKAGE_BRIDGE_DIR = Path(__file__).resolve().parent.parent / "bridge"


class BridgeError(RuntimeError):
    """The bridge could not run (not: "the DSL is invalid", which is a normal result).

    ``kind`` is one of ``node_missing``, ``node_version``, ``bridge_missing``,
    ``packages_missing``, ``timeout``, ``usage``, ``out_dir_refused`` (the
    output folder holds files the script did not write), ``internal``.
    """

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


def bridge_dir() -> Path:
    """The folder holding ``convert.mjs`` (search order in the module docstring);
    raises ``BridgeError`` when there is none."""
    override = os.environ.get("KIWIBEAT_BRIDGE_DIR", "").strip()
    package_side, cwd_side = _PACKAGE_BRIDGE_DIR, Path.cwd() / "bridge"
    if override:
        candidate = Path(override).expanduser()
        if (candidate / "convert.mjs").is_file():
            return candidate
        raise BridgeError(
            f"bridge scripts not found in {candidate}: KIWIBEAT_BRIDGE_DIR does not point at the bridge folder "
            f"(the one holding convert.mjs); unset it to use {package_side} or {cwd_side}",
            "bridge_missing",
        )
    for candidate in (package_side, cwd_side):
        if (candidate / "convert.mjs").is_file():
            return candidate
    raise BridgeError(
        f"bridge scripts (convert.mjs) not found in {package_side} (next to the package) or {cwd_side} "
        "(the current folder): run kiwibeat from the repository root, or set KIWIBEAT_BRIDGE_DIR to the "
        "repository's bridge folder",
        "bridge_missing",
    )


def node_binary() -> str:
    override = os.environ.get("KIWIBEAT_NODE", "").strip()
    found = shutil.which(override) if override else shutil.which("node")
    if not found:
        raise BridgeError(
            "Node.js was not found: install Node %s or newer (or set KIWIBEAT_NODE)" % ".".join(map(str, MIN_NODE)),
            "node_missing",
        )
    return found


def available() -> bool:
    """True when the bridge can probably run: Node is on the path and the npm
    packages are installed. Cheap (no subprocess); the scripts still check the
    Node version themselves."""
    try:
        folder = bridge_dir()
        node_binary()
    except BridgeError:
        return False
    return (folder / "node_modules" / "@galacean" / "dsl-ir" / "package.json").is_file()


# --- particle sources ------------------------------------------------------------

PRESET_FILE = "preset.json"


@dataclass(frozen=True)
class ParticleSource:
    """A GE particle scene and which DSL particle layers come from which of its items."""

    ge_source: Path                      # absolute path of the GE scene file
    bindings: Dict[str, str]             # particle layer id in the DSL -> GE item id
    authoring_bounds: Optional[Tuple[float, float, float, float]] = None
    texture_fills: Optional[Dict[str, float]] = None
    label: str = ""                      # how results name it
    origin: str = ""                     # "particle-source", "context" or "preset"

    def to_json(self, layers: Optional[Iterable[str]] = None) -> Dict[str, Any]:
        """The object ``bridge/particles.mjs`` reads; ``layers`` keeps only those bindings."""
        keep = None if layers is None else set(layers)
        out: Dict[str, Any] = {
            "ge_source": str(self.ge_source),
            "bindings": {k: v for k, v in self.bindings.items() if keep is None or k in keep},
            "label": self.label or self.ge_source.name,
        }
        if self.authoring_bounds is not None:
            out["authoring_bounds"] = list(self.authoring_bounds)
        if self.texture_fills:
            out["texture_fills"] = dict(self.texture_fills)
        return out


def particle_source_from_json(data: Any, base: Path, *, what: str, label: str = "",
                              origin: str = "") -> ParticleSource:
    """A source from its JSON object; ``ge_source`` is relative to ``base`` (a folder).
    ``ValueError`` says what is wrong, naming ``what``."""
    if not isinstance(data, dict):
        raise ValueError(f"{what} must be a JSON object with ge_source and bindings")
    ge = data.get("ge_source")
    if not isinstance(ge, str) or not ge.strip():
        hint = (" (it looks like a GE scene: a particle source names the scene in ge_source and adds the bindings)"
                if "compositions" in data else "")
        raise ValueError(f"{what} has no ge_source (the GE scene file){hint}")
    path = Path(ge).expanduser()
    path = (path if path.is_absolute() else base / path).resolve()
    if not path.is_file():
        raise ValueError(f"{what}: GE scene not found: {path}")
    bindings = data.get("bindings")
    if (not isinstance(bindings, dict) or not bindings
            or not all(isinstance(k, str) and k and isinstance(v, str) and v for k, v in bindings.items())):
        raise ValueError(f"{what}: bindings must map particle layer ids to GE item ids")
    bounds = data.get("authoring_bounds")
    if bounds is not None:
        if not (isinstance(bounds, list) and len(bounds) == 4 and all(_finite(v) for v in bounds)
                and bounds[2] > 0 and bounds[3] > 0):
            raise ValueError(f"{what}: authoring_bounds must be [x, y, width, height] with a positive size")
        bounds = tuple(float(v) for v in bounds)
    fills = data.get("texture_fills")
    if fills is not None:
        if not (isinstance(fills, dict) and all(isinstance(k, str) and _finite(v) and 0 < v <= 1
                                                for k, v in fills.items())):
            raise ValueError(f"{what}: texture_fills must map ids to numbers in (0, 1]")
        fills = {k: float(v) for k, v in fills.items()}
    return ParticleSource(ge_source=path, bindings=dict(bindings), authoring_bounds=bounds,
                          texture_fills=fills or None, label=label or path.name, origin=origin)


def read_particle_source(path: Path, *, origin: str = "particle-source", label: str = "") -> ParticleSource:
    """A preset folder (its ``preset.json``) or a particle source JSON file."""
    path = Path(path).expanduser()
    file = path / PRESET_FILE if path.is_dir() else path
    if path.is_dir() and not file.is_file():
        raise ValueError(f"particle source {path} is a folder without {PRESET_FILE} (not a preset folder)")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"particle source not found: {path}") from None
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"cannot read particle source {file}: {exc}") from None
    name = label or (f"preset {data.get('id')}" if path.is_dir() and isinstance(data, dict) and data.get("id")
                     else path.name)
    return particle_source_from_json(data, file.parent.resolve(), what=f"particle source {file}", label=name,
                                     origin=origin)


def particle_source_from_preset(preset: Any) -> ParticleSource:
    """The source of a built-in preset (``kiwibeat.presets.ParticlePreset``)."""
    fills = getattr(preset, "texture_fills", None)
    if fills is None:  # not (yet) on the loader: the same preset.json field
        try:
            fills = json.loads((Path(preset.folder) / PRESET_FILE).read_text(encoding="utf-8")).get("texture_fills")
        except (OSError, UnicodeError, ValueError, AttributeError):
            fills = None
    valid = isinstance(fills, dict) and all(_finite(v) and 0 < v <= 1 for v in fills.values())
    return ParticleSource(
        ge_source=Path(preset.ge_source_path).resolve(), bindings=dict(preset.bindings),
        authoring_bounds=tuple(float(v) for v in preset.authoring_bounds) if preset.authoring_bounds else None,
        texture_fills={str(k): float(v) for k, v in fills.items()} if valid and fills else None,
        label=f"preset {preset.id}", origin="preset",
    )


def particle_layer_ids(dsl: Any) -> List[str]:
    """Ids of the Particle Layers in a DSL's layer tree, in tree order."""
    found: List[str] = []

    def walk(layers: Any) -> None:
        for layer in layers if isinstance(layers, list) else []:
            if isinstance(layer, dict):
                if layer.get("type") == "particle" and isinstance(layer.get("id"), str):
                    found.append(layer["id"])
                walk(layer.get("children"))

    walk(dsl.get("layers") if isinstance(dsl, dict) else None)
    return found


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _sources_json(sources: Optional[Sequence[Any]]) -> List[Dict[str, Any]]:
    return [item.to_json() if isinstance(item, ParticleSource) else dict(item) for item in sources or []]


# --- scripts ---------------------------------------------------------------------------

def validate_dsl(dsl: Mapping[str, Any], *, particle_sources: Optional[Sequence[Any]] = None,
                 timeout: float = _DEFAULT_TIMEOUT) -> Dict[str, Any]:
    """design-bridge validation of one DSL: ``{"ok", "errors", "warnings",
    "normalized", "versions"}``; each issue is ``{"code", "path", "layer_id",
    "message"}``. What is validated is the copy ``convert`` converts: each
    Particle Layer's ``particle.shape`` in design-bridge's form (its
    ``parseParticleShape``), listed in ``normalized``; the DSL itself is not
    changed. Numeric strings and repeating bursts without interval are not
    rewritten here (``core.bridge_compat`` does that in Python). With
    ``particle_sources`` (``ParticleSource`` objects or their JSON) a shape
    design-bridge cannot read is replaced by the bound GE system's, as in
    ``convert``; without them it is left out of the validated copy (it is
    read-only context: the GE export takes the emitter from the GE scene)."""
    with tempfile.TemporaryDirectory(prefix="kiwibeat-bridge-") as tmp:
        path = Path(tmp) / "dsl.json"
        path.write_text(json.dumps(dsl, ensure_ascii=False), encoding="utf-8")
        args = [str(path)]
        if particle_sources:
            sources_path = Path(tmp) / "particle_sources.json"
            sources_path.write_text(json.dumps(_sources_json(particle_sources), ensure_ascii=False), encoding="utf-8")
            args += ["--particle-sources", str(sources_path)]
        return _run("validate.mjs", args, timeout=timeout)


def convert(
    dsl_path: Path,
    out_dir: Path,
    *,
    formats: Sequence[str] = ("lottie", "ge"),
    preview: bool = True,
    title: Optional[str] = None,
    asset_map: Optional[Mapping[str, str]] = None,
    particle_sources: Optional[Sequence[Any]] = None,
    timeout: float = _DEFAULT_TIMEOUT,
) -> Dict[str, Any]:
    """Convert a DSL file into ``out_dir`` (``lottie.json``, ``ge.json``,
    ``index.html``). Returns the script's result object; ``ok`` is False when
    the DSL fails design-bridge validation or nothing could be converted.
    ``out_dir`` must be new, empty or one an earlier run wrote (its
    ``.kiwibeat-preview`` marker): any other folder raises ``BridgeError``
    (``out_dir_refused``) and is left untouched.

    ``asset_map`` maps asset URLs in the DSL to local copies of the same
    images; they are embedded in the preview page only.

    ``particle_sources`` (``ParticleSource`` objects or their JSON) are the GE
    particle scenes of the DSL's Particle Layers: GE is produced only when every
    Particle Layer is bound (else ``skipped.ge`` says why); their textures are
    copied into ``assets/`` and embedded in the preview. The result's
    ``particles`` describes the binding (``bridge/convert.mjs``)."""
    args: List[str] = ["--input", str(dsl_path), "--out", str(out_dir), "--formats", ",".join(formats)]
    if not preview:
        args.append("--no-preview")
    if title:
        args += ["--title", title]
    with tempfile.TemporaryDirectory(prefix="kiwibeat-bridge-") as tmp:
        if asset_map:
            map_path = Path(tmp) / "asset_map.json"
            map_path.write_text(json.dumps(dict(asset_map), ensure_ascii=False), encoding="utf-8")
            args += ["--asset-map", str(map_path)]
        if particle_sources:
            sources_path = Path(tmp) / "particle_sources.json"
            sources_path.write_text(json.dumps(_sources_json(particle_sources), ensure_ascii=False), encoding="utf-8")
            args += ["--particle-sources", str(sources_path)]
        return _run("convert.mjs", args, timeout=timeout)


def _run(script: str, args: Sequence[str], *, timeout: float) -> Dict[str, Any]:
    folder = bridge_dir()
    command = [node_binary(), str(folder / script), *args]
    try:
        done = subprocess.run(
            command, cwd=str(folder), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        raise BridgeError(f"bridge script {script} did not finish in {timeout:.0f}s", "timeout") from None
    except OSError as exc:
        raise BridgeError(f"cannot start Node for {script}: {exc}", "node_missing") from None
    result = _last_json_object(done.stdout)
    if result is None:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["no output"]
        raise BridgeError(f"bridge script {script} failed (exit {done.returncode}): {detail[0][:300]}", "internal")
    if done.returncode != 0:
        raise BridgeError(str(result.get("error") or f"bridge script {script} failed"),
                          str(result.get("error_kind") or "internal"))
    return result


def _last_json_object(stdout: str) -> Optional[Dict[str, Any]]:
    for line in reversed((stdout or "").strip().splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None
