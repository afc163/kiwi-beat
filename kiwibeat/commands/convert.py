"""``kiwibeat convert``: DSL -> Lottie / Galacean Effects and a static preview page.

The conversion runs in Node (``bridge/``, the design-bridge npm packages).
Prints one JSON object on stdout:

- success (exit 0): ``{"ok": true, "lottie", "ge", "preview", "skipped",
  "warnings", "notes"[, "context", "particles", "url"]}`` — paths are absolute; a
  format that could not be produced is missing and explained in ``skipped``;
  ``context`` is the ``context.json`` whose local image copies were embedded in
  the preview; ``particles`` (only for a DSL with Particle Layers) is described
  below;
- failure (exit 1): ``{"ok": false, "error_code", "error_message"[, "errors"]}``
  with ``error_code`` ``INVALID_REQUEST`` (bad input file, or an ``--out``
  folder the bridge did not write), ``CONVERTER_NOT_AVAILABLE`` (Node or the npm
  packages are missing) or ``CONVERSION_FAILED`` (design-bridge rejected the
  DSL; ``errors`` lists why).

The context is ``--context`` (a folder, or its ``context.json``), else the
``context.json`` next to ``--input`` when there is one (``generate`` writes one
next to its ``dsl.json``; a ``prepare`` folder holds one too). Remote URLs in the printed object have their userinfo
and query values masked (``redact_url``); ``lottie.json``, ``ge.json`` and the
players' data inside ``index.html`` keep them whole.

With ``--serve`` the preview folder is then served on 127.0.0.1 until Ctrl-C.

Particle Layers play only in Galacean Effects, and only with the GE particle
scene each one comes from (a particle source, see ``kiwibeat.bridge``). For
every Particle Layer of the DSL the source is, in this order: the first
``--particle-source`` that binds its id; the first item of the context's
``particle_sources`` that binds it (``kiwibeat.context.particle_sources``); the
built-in preset that owns the id (``kiwibeat presets``). GE is produced only
when every Particle Layer has one (else ``skipped.ge`` names the layers and
these three ways); Lottie is always produced and leaves Particle Layers out
(Lottie has no particle system). ``particles`` is ``{"layers", "bound":
[{"layer", "source", "origin"}], "unbound": [{"layer", "reason", "message"}],
"sources": [{"label", "origin", "ge_source", "ge_version", "upgraded_from",
"textures"}], "lottie": "not_rendered", "normalized", "notes"}``.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import bridge
from .. import context as ctxfile
from .. import presets
from ..llm.redaction import REDACTED, redact_url

_FORMATS = ("lottie", "ge")


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "convert",
        help="convert a DSL file to Lottie / Galacean Effects and build a preview page",
        description=(
            "Convert a checked DSL file with design-bridge and write lottie.json, ge.json and "
            "a static preview page (index.html) into --out. Needs Node 20.19+ and `npm install` "
            "run once in the bridge folder. Local copies of remote images are embedded in the preview "
            "page: those listed by --context, else by the context.json next to --input when there is "
            "one (`generate` writes one next to its dsl.json)."
        ),
    )
    parser.add_argument("--input", required=True, help="DSL JSON file (the output of `kiwibeat check` or `generate`)")
    parser.add_argument("--out", required=True,
                        help="output folder: new, empty, or one an earlier convert wrote (it holds a "
                             ".kiwibeat-preview marker); any other folder is refused")
    parser.add_argument("--context", help="folder written by `kiwibeat prepare` or `generate` (or its context.json): "
                                          "its local image copies are embedded in the preview page. Default: the "
                                          "context.json next to --input, when there is one")
    parser.add_argument("--particle-source", action="append", default=[], metavar="PATH",
                        help="GE particle source of the DSL's particle layers: a preset folder (holding "
                             "preset.json) or a JSON file {\"ge_source\", \"bindings\", \"authoring_bounds\"}; "
                             "repeatable. Before the context's particle_sources and the built-in presets")
    parser.add_argument("--formats", default=",".join(_FORMATS),
                        help="comma-separated list of lottie, ge (default: both)")
    parser.add_argument("--no-preview", action="store_true", help="do not write the preview page")
    parser.add_argument("--title", help="preview page title (default: the DSL's meta.name)")
    parser.add_argument("--serve", action="store_true",
                        help="serve the output folder on 127.0.0.1 until interrupted")
    parser.add_argument("--port", type=int, default=0, help="port for --serve (default: any free port)")
    parser.add_argument("--open", action="store_true", help="open the preview in the default browser")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    result = masked_urls(_convert(args))
    if not result.get("ok"):
        _print(result)
        return 1
    server = None
    target = result.get("preview")
    if args.serve:
        server = _server(Path(args.out).resolve(), args.port)
        result["url"] = "http://127.0.0.1:%d/%s" % (server.server_address[1], "index.html" if target else "")
    _print(result)
    if args.open and (result.get("url") or target):
        webbrowser.open(result.get("url") or Path(target).as_uri())
    if server is not None:
        sys.stderr.write("serving %s (Ctrl-C to stop)\n" % result["url"])
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    return 0


def _convert(args: argparse.Namespace) -> Dict[str, Any]:
    formats = [item.strip() for item in str(args.formats).split(",") if item.strip()]
    if not formats or any(item not in _FORMATS for item in formats):
        return _failure("INVALID_REQUEST", "--formats takes a comma-separated list of lottie, ge")
    dsl_path = Path(args.input)
    try:
        dsl = json.loads(dsl_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _failure("INVALID_REQUEST", f"DSL file not found: {dsl_path}")
    except (OSError, UnicodeError, ValueError) as exc:
        return _failure("INVALID_REQUEST", f"cannot read DSL file {dsl_path}: {exc}")
    if not isinstance(dsl, dict):
        return _failure("INVALID_REQUEST", f"DSL file {dsl_path} must contain a JSON object")
    notes: List[str] = []
    context_path: Optional[Path] = None
    context: Optional[Dict[str, Any]] = None
    asset_map: Optional[Dict[str, str]] = None
    try:
        if args.context:
            context_path, context = _read_context(Path(args.context))
            asset_map = _asset_map(context, context_path.parent)
    except ValueError as exc:
        return _failure("INVALID_REQUEST", str(exc))
    if not args.context and (dsl_path.parent / "context.json").is_file():
        # Nobody asked for this one: when it cannot be used, say so and go on without it.
        try:
            context_path, context = _read_context(dsl_path.parent)
            asset_map = _asset_map(context, context_path.parent)
        except ValueError as exc:
            notes.append(f"context.json next to the input not used: {exc}")
    layer_ids = bridge.particle_layer_ids(dsl)
    try:
        chosen, unbound = _particle_sources(args, layer_ids, context, context_path, explicit=bool(args.context),
                                            notes=notes)
    except ValueError as exc:
        return _failure("INVALID_REQUEST", str(exc))
    try:
        done = bridge.convert(
            dsl_path.resolve(), Path(args.out).resolve(), formats=formats,
            preview=not args.no_preview, title=args.title, asset_map=asset_map,
            particle_sources=[source.to_json(layers) for source, layers in chosen],
        )
    except bridge.BridgeError as exc:
        return _failure(_BRIDGE_ERROR_CODES.get(exc.kind, "CONVERSION_FAILED"), str(exc))
    particles = (_particles_result(done.get("particles"), layer_ids, chosen, unbound, Path(args.out).resolve())
                 if layer_ids else None)
    skipped = dict(done.get("skipped") or {})
    if particles and particles["unbound"] and "ge" in skipped:
        skipped["ge"] = _unbound_reason(particles["unbound"])
    if not done.get("ok"):
        errors = (done.get("validation") or {}).get("errors") or []
        failed = _failure("CONVERSION_FAILED", str(done.get("error") or "conversion failed"), errors=errors,
                          skipped=skipped)
        if particles:
            failed["particles"] = particles
        return failed
    files = done.get("files") or {}
    notes = [f"image {row.get('url')}: {row.get('message')}" for row in done.get("asset_problems") or []] + notes
    for key, rows in sorted((done.get("diagnostics") or {}).items()):
        notes.extend(f"{key}: {text}" for text in rows)
    return {
        "ok": True,
        **{key: files[key] for key in ("lottie", "ge", "preview") if files.get(key)},
        "skipped": skipped,
        "warnings": (done.get("validation") or {}).get("warnings") or [],
        "notes": notes,
        **({"context": str(context_path)} if context_path is not None else {}),
        **({"particles": particles} if particles else {}),
    }


# BridgeError kinds -> error codes (anything else: CONVERSION_FAILED).
_BRIDGE_ERROR_CODES = {
    **dict.fromkeys(("node_missing", "node_version", "bridge_missing", "packages_missing"), "CONVERTER_NOT_AVAILABLE"),
    "out_dir_refused": "INVALID_REQUEST",
}


def _read_context(folder: Path) -> Tuple[Path, Dict[str, Any]]:
    """``(context.json, its object)`` from ``<folder>/context.json`` (``folder``
    may also be that file)."""
    if folder.name == "context.json" and folder.is_file():
        folder = folder.parent
    path = folder.resolve() / "context.json"
    try:
        context = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"context file not found: {path}") from None
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"cannot read context file {path}: {exc}") from None
    return path, context if isinstance(context, dict) else {}


def _asset_map(context: Dict[str, Any], folder: Path) -> Dict[str, str]:
    """``{asset url: local image file}``: layers with a ``slot_url`` and a
    ``local_image_path``; relative paths are inside the folder."""
    out: Dict[str, str] = {}
    layers = context.get("layers")
    for row in layers if isinstance(layers, list) else []:
        if not isinstance(row, dict):
            continue
        url, local = row.get("slot_url"), row.get("local_image_path")
        if isinstance(url, str) and isinstance(local, str) and url and local:
            file = Path(local)
            out[url] = str(file if file.is_absolute() else (folder / file).resolve())
    return out


# --- particle sources -------------------------------------------------------------------

_HOW_TO_BIND = ("give one with --particle-source <preset folder or source JSON>, list it under particle_sources "
                "in the context.json (--context), or use the particle layer ids of a built-in preset "
                "(kiwibeat presets)")


def _particle_sources(args: argparse.Namespace, layer_ids: List[str], context: Optional[Dict[str, Any]],
                      context_path: Optional[Path], *, explicit: bool, notes: List[str],
                      ) -> Tuple[List[Tuple[bridge.ParticleSource, List[str]]], List[str]]:
    """``([(source, its layer ids)], unbound layer ids)`` for the DSL's Particle Layers:
    the first ``--particle-source`` binding the id, else the context's first, else the
    built-in preset owning it. ``ValueError`` for a ``--particle-source`` (or, with
    ``--context``, a context item) that cannot be used."""
    given = [bridge.read_particle_source(Path(path)) for path in args.particle_source or []]
    from_context: List[bridge.ParticleSource] = []
    if context is not None and context_path is not None:
        try:
            from_context = ctxfile.particle_sources(context, context_path.parent)
        except ValueError as exc:
            if explicit:
                raise
            notes.append(f"particle_sources of the context.json next to the input not used: {exc}")
    if not layer_ids:
        if given:
            notes.append("--particle-source ignored: the DSL has no particle layer")
        return [], []
    order: List[bridge.ParticleSource] = []
    layers_of: Dict[int, List[str]] = {}
    unbound: List[str] = []
    for layer_id in layer_ids:
        source = next((item for item in [*given, *from_context] if layer_id in item.bindings), None)
        if source is None:
            try:
                preset = presets.preset_for_layer(layer_id)
            except presets.PresetError as exc:  # a broken preset folder: that layer stays unbound
                notes.append(f"built-in presets not usable for particle layer {layer_id}: {exc}")
                preset = None
            source = bridge.particle_source_from_preset(preset) if preset is not None else None
            if source is not None:  # one source per preset, whatever the number of its layers
                source = next((item for item in order if item.origin == "preset" and item.ge_source == source.ge_source),
                              source)
        if source is None:
            unbound.append(layer_id)
            continue
        if id(source) not in layers_of:
            order.append(source)
            layers_of[id(source)] = []
        layers_of[id(source)].append(layer_id)
    for source in given:
        if id(source) not in layers_of:
            notes.append(f"--particle-source {source.label} binds none of the DSL's particle layers "
                         f"({', '.join(layer_ids)}): not used")
    return [(source, layers_of[id(source)]) for source in order], unbound


def _particles_result(node: Optional[Dict[str, Any]], layer_ids: List[str],
                      chosen: List[Tuple[bridge.ParticleSource, List[str]]], unbound: List[str],
                      out_dir: Path) -> Dict[str, Any]:
    """The ``particles`` field: the bridge's report with the origin of every source."""
    node = node or {}
    rows = node.get("sources") or []
    sources = []
    for index, (source, _layers) in enumerate(chosen):
        row = rows[index] if index < len(rows) and isinstance(rows[index], dict) else {}
        sources.append({
            "label": source.label, "origin": source.origin, "ge_source": str(source.ge_source),
            "ge_version": row.get("version"), "upgraded_from": row.get("upgraded_from"),
            "textures": [str(out_dir / relative) for relative in row.get("textures") or []],
            **({"error": row["error"]} if row.get("error") else {}),
        })
    bound = []
    for row in node.get("bound") or []:
        index = row.get("source_index") if isinstance(row, dict) else None
        if isinstance(index, int) and 0 <= index < len(chosen):
            bound.append({"layer": row.get("layer"), "source": chosen[index][0].label,
                          "origin": chosen[index][0].origin, "ge_item": row.get("ge_item")})
    node_unbound = [row for row in node.get("unbound") or [] if isinstance(row, dict)]
    rows_unbound = ([row for row in node_unbound if row.get("reason") != "no_source"]
                    + [{"layer": layer, "reason": "no_source", "message": "no particle source binds this layer"}
                       for layer in unbound])
    known = {row["layer"] for row in rows_unbound}
    rows_unbound += [row for row in node_unbound if row.get("layer") not in known]
    notes = [f"{row.get('code')}: {row.get('message')}" if row.get("code") else str(row.get("message"))
             for row in node.get("diagnostics") or [] if isinstance(row, dict)]
    for row in rows:
        for item in (row.get("diagnostics") or []) if isinstance(row, dict) else []:
            notes.append(f"{row.get('label')}: {item.get('code')}: {item.get('message')}")
    return {
        "layers": node.get("layers") or layer_ids,
        "bound": bound,
        "unbound": rows_unbound,
        "sources": sources,
        "lottie": node.get("lottie"),
        "normalized": node.get("normalized") or [],
        "notes": list(dict.fromkeys(notes)),
    }


def _unbound_reason(rows: List[Dict[str, Any]]) -> str:
    """Why GE was skipped, naming the layers and how to bind them."""
    missing = [str(row.get("layer")) for row in rows if row.get("reason") == "no_source"]
    parts = []
    if missing:
        parts.append(f"no particle source for particle layer{'s' if len(missing) > 1 else ''} {', '.join(missing)}: "
                     + _HOW_TO_BIND)
    parts += [f"particle layer {row.get('layer')}: {row.get('message')}" for row in rows
              if row.get("reason") != "no_source"]
    return "Galacean Effects not produced: " + "; ".join(parts)


# --- remote URLs in what is printed -------------------------------------------------

# A URL in a message; trailing sentence punctuation is not part of it.
_URL_IN_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s\"'<>]*[^\s\"'<>.,;:!?)]")
_MASKED_USERINFO = REDACTED + "@"


def _mask_url(url: str) -> str:
    """``redact_url`` of one URL, also on a URL the bridge already masked (its
    ``[REDACTED]@`` userinfo is not a parseable host part for every Python)."""
    scheme, sep, rest = url.partition("://")
    if sep and rest.startswith(_MASKED_USERINFO):
        masked = redact_url(f"{scheme}://{rest[len(_MASKED_USERINFO):]}")
        return masked.replace("://", "://" + _MASKED_USERINFO, 1)
    return redact_url(url)


def masked_urls(value: Any) -> Any:
    """``value`` with every URL inside its strings masked (userinfo and query values)."""
    if isinstance(value, str):
        return _URL_IN_TEXT.sub(lambda match: _mask_url(match.group(0)), value) if "://" in value else value
    if isinstance(value, dict):
        return {key: masked_urls(item) for key, item in value.items()}
    if isinstance(value, list):
        return [masked_urls(item) for item in value]
    return value


def _failure(code: str, message: str, *, errors: Optional[list] = None,
             skipped: Optional[dict] = None) -> Dict[str, Any]:
    result: Dict[str, Any] = {"ok": False, "error_code": code, "error_message": message}
    if errors:
        result["errors"] = errors
    if skipped:
        result["skipped"] = skipped
    return result


def _print(result: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib signature
        pass


def _server(folder: Path, port: int) -> http.server.ThreadingHTTPServer:
    handler = functools.partial(_QuietHandler, directory=str(folder))
    return http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
