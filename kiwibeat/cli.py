"""Command line: ``kiwibeat generate --request r.json --out out/`` and the
subcommands in ``kiwibeat.commands``: ``prepare`` / ``check`` (``generate``
split so that a host agent or a person writes the DSL instead of the model),
``enrich``, ``convert``, ``split`` (a reference image -> layer images and
a request file, with a public layer-decomposition API) and ``presets`` (the
built-in particle presets).

The model endpoint and every other setting come from the environment (see
``kiwibeat.config.load_config``). ``generate`` prints exactly one JSON object
on stdout and writes the same object to ``<out>/result.json``:

- success (exit 0): ``{"ok": true, "dsl": "<abs path of out/dsl.json>",
  "pipeline", "run_id", "warnings", "bridge", "context"}``;
- failure (exit 1): ``{"ok": false, "error_code", "error_stage", "retryable",
  "error_message"[, "error_detail", "bridge"]}``.

When design-bridge can run (Node and the bridge's npm packages), the final DSL
is validated with it as ``kiwibeat check`` does: its errors fail the run
(``MODEL_RESULT_INVALID``, with ``bridge.errors``; nothing is written), its
warnings are reported in ``bridge``; otherwise ``bridge`` is ``{"checked":
false, "reason"}`` (``--no-bridge`` skips it). These errors are not sent back
to the model: the run's retries have ended when they are found.

``context`` is ``<out>/context.json``, which ``kiwibeat convert`` reads (it
picks it up next to ``dsl.json``): local copies, in ``<out>/image_copies/``,
of the remote images the DSL uses, downloaded within the request's time
budget. An image without a copy is the ``preview_images_not_saved`` warning;
``context`` is null when the folder holds a ``context.json`` that ``generate``
did not write (kept as it is). For a particle request it also names the
built-in presets the effects came from (``particle_sources``), so ``convert``
finds their Galacean Effects scenes.

Only command-line usage errors exit 2. Logs go to stderr. API keys never
appear in stdout, stderr or ``result.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import context as ctxfile
from .config import load_config
from .core.error_codes import describe_failure
from .core.errors import RouterError
from .commands import check as check_command
from .commands import convert as convert_command
from .commands import enrich as enrich_command
from .commands import prepare as prepare_command
from .commands import presets as presets_command
from .commands import split as split_command
from .deadline import request_budget
from .llm.redaction import body_secrets, header_secrets, key_secrets, redact_url, url_secrets
from .orchestrator import run
from .core.types import PipelineName
from .request import parse_request, particle_effect_presets, particle_effect_sources
from .storage.local import LocalImageStore

_REDACTED = "[REDACTED]"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kiwibeat",
        description="Generate animation DSL with an OpenAI-compatible model, check it, and convert it "
                    "to Lottie / Galacean Effects.",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    commands.required = True

    generate = commands.add_parser(
        "generate",
        help="run one request file and write <out>/dsl.json",
        description=(
            "Run one request (text-only, with layers, with particle effects, or an edit) and write "
            "<out>/dsl.json "
            "and <out>/result.json, plus <out>/context.json and <out>/image_copies/ (local copies "
            "of the remote images, for `kiwibeat convert`). The final DSL is validated with "
            "design-bridge when Node and the bridge packages are installed. The model is configured "
            "with KIWIBEAT_LLM_BASE_URL, KIWIBEAT_LLM_API_KEY and KIWIBEAT_MODEL (or OPENAI_BASE_URL "
            "/ OPENAI_API_KEY)."
        ),
    )
    generate.add_argument("--request", required=True, help="request JSON file")
    generate.add_argument("--out", required=True, help="output folder")
    generate.add_argument("--no-bridge", action="store_true",
                          help="skip the design-bridge validation of the final DSL (Node)")
    generate.add_argument("--debug", action="store_true",
                          help="write intermediate files to <out>/debug")
    generate.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    generate.set_defaults(handler=_generate)
    prepare_command.register(commands)
    enrich_command.register(commands)
    check_command.register(commands)
    convert_command.register(commands)
    split_command.register(commands)
    presets_command.register(commands)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.handler(args)


# --- generate ---------------------------------------------------------------------

def _generate(args: argparse.Namespace) -> int:
    secrets = _secret_values()
    root = logging.getLogger()
    previous_level = root.level
    handler = _configure_logging(args.verbose, secrets)
    try:
        out_dir = Path(args.out).resolve()
        dsl_path = out_dir / "dsl.json"
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            # a failure never leaves a stale result behind
            if dsl_path.exists() or dsl_path.is_symlink():
                dsl_path.unlink()
            ctxfile.clear_generate_context(out_dir)
            result = _generate_dsl(args, out_dir, dsl_path)
        except Exception as exc:  # every failure becomes the failure JSON
            result = _failure(exc)
        _emit(result, out_dir, secrets)
        return 0 if result.get("ok") else 1
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)


def _generate_dsl(args: argparse.Namespace, out_dir: Path, dsl_path: Path) -> Dict[str, Any]:
    request_path = Path(args.request)
    data = _read_request(request_path)
    overrides: Dict[str, Any] = {"output_root": out_dir / "debug"}
    if not os.environ.get("KIWIBEAT_ASSET_DIR", "").strip():
        overrides["asset_dir"] = out_dir / "assets"
    cfg = load_config(overrides)
    # data: images go to the local store (file:// URLs) only when file URLs are allowed;
    # otherwise run() publishes them through the configured uploader, if any.
    store = LocalImageStore(cfg.asset_dir) if cfg.allow_file_urls and cfg.asset_dir is not None else None
    inp = parse_request(data, base_dir=request_path.resolve().parent, asset_store=store,
                        allow_file_urls=cfg.allow_file_urls)
    started = time.monotonic()
    out = run(inp, cfg, debug=bool(args.debug))
    # What `kiwibeat check` runs last; its errors fail the run (the model's retries are over).
    bridge_info, bridge_exc = check_command.bridge_validation(out.dsl, use_bridge=not args.no_bridge)
    if bridge_exc is not None:
        logging.getLogger(__name__).warning("design-bridge rejected the final DSL: %s", bridge_exc)
        return {**_failure(bridge_exc), "bridge": bridge_info}
    dsl_path.write_text(json.dumps(out.dsl, indent=2, ensure_ascii=False), encoding="utf-8")
    warnings = list(out.warnings or [])
    context = _write_context(out_dir, out, cfg, started, warnings, extra=_particle_context(data, inp, out))
    return {
        "ok": True,
        "dsl": str(dsl_path),
        "pipeline": out.pipeline.value,
        "run_id": out.run_id,
        "warnings": warnings,
        "bridge": bridge_info,
        "context": context,
    }


def _particle_context(data: Any, inp: Any, out: Any) -> Optional[Dict[str, Any]]:
    """A particle request's fields of ``<out>/context.json``, as ``kiwibeat
    prepare`` writes them: ``particle_effect_sources`` (per effect, the built-in
    preset it came from or null) and ``particle_sources`` (the preset entries,
    which ``kiwibeat convert`` reads). None for any other request."""
    if out.pipeline != PipelineName.WITH_PARTICLE_EFFECTS:
        return None
    sources = particle_effect_sources(inp.particle_effects, particle_effect_presets(data))
    return {"particle_effect_sources": sources,
            "particle_sources": [dict(item) for item in sources if item["preset"]]}


def _write_context(out_dir: Path, out: Any, cfg: Any, started: float,
                   warnings: List[Dict[str, Any]], *, extra: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """``<out>/context.json`` for ``kiwibeat convert`` (``ctxfile.write_generate_context``),
    downloads within the request's time budget; images left without a copy
    become one ``preview_images_not_saved`` warning. Never fails the run."""
    try:
        deadline: Optional[float] = request_budget(cfg, pipeline_started=started).request_end
    except Exception:  # the run already accepted the budget settings
        deadline = None
    try:
        path, problems = ctxfile.write_generate_context(out_dir, out.dsl, run_id=out.run_id,
                                                        pipeline=out.pipeline.value, deadline=deadline,
                                                        extra=extra)
    except Exception as exc:  # defensive: the DSL is written, the preview copies are extra
        reason = f"the context for kiwibeat convert was not written ({type(exc).__name__})"
        logging.getLogger(__name__).warning("%s in %s", reason, out_dir)
        path, problems = None, [{"url": url, "layer_ids": ids, "reason": reason}
                                for url, ids in ctxfile.remote_image_urls(out.dsl).items()]
    if problems:
        warnings.append(_copies_warning(problems))
    return str(path) if path is not None else None


def _copies_warning(problems: List[Dict[str, Any]]) -> Dict[str, Any]:
    images = [{"url": redact_url(item["url"]), "layer_ids": item["layer_ids"], "reason": item["reason"]}
              for item in problems]
    listed = "; ".join(f"{item['url']} ({item['reason']})" for item in images[:5])
    if len(images) > 5:
        listed += f"; and {len(images) - 5} more"
    return convert_command.masked_urls({   # also a URL an error message quotes in another spelling
        "code": "preview_images_not_saved",
        "stage": "write_context",
        "layer_id": None,
        "path": None,
        "message": (f"{len(images)} remote image(s) of the DSL have no local copy for `kiwibeat convert`, whose "
                    f"preview then loads them from the network (where the Galacean Effects tab may fail on "
                    f"WebGL's CORS rules): {listed}"),
        "count": len(images),
        "images": images,
    })


def _read_request(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RouterError(f"request file not found: {path}") from None
    except (OSError, UnicodeError) as exc:
        raise RouterError(f"cannot read request file {path}: {exc}") from None
    try:
        return json.loads(text)
    except ValueError as exc:
        raise RouterError(f"request file {path} is not valid JSON: {exc}") from None


def _failure(exc: BaseException) -> Dict[str, Any]:
    described = describe_failure(exc)
    result: Dict[str, Any] = {
        "ok": False,
        "error_code": described["error_code"],
        "error_stage": described["error_stage"],
        "retryable": described["retryable"],
        "error_message": str(exc),
    }
    if "error_detail" in described:
        result["error_detail"] = described["error_detail"]
    return result


def _emit(result: Dict[str, Any], out_dir: Path, secrets: Iterable[str]) -> None:
    text = _redact(json.dumps(result, ensure_ascii=False, default=str), secrets)
    try:
        (out_dir / "result.json").write_text(text + "\n", encoding="utf-8")
    except OSError as exc:
        logging.getLogger(__name__).error("cannot write %s: %s", out_dir / "result.json", exc)
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


# --- secrets and logging -----------------------------------------------------------

def _secret_values() -> List[str]:
    """Secrets configured in the environment (never printed): the API keys,
    the userinfo and credential-like query values of the base URLs (main and
    vision endpoint), sensitive KIWIBEAT_LLM_HEADERS values and api_key /
    token in the extra bodies, as the model client sees them
    (``llm/redaction.py``)."""
    secrets: List[str] = []
    for name in ("KIWIBEAT_LLM_API_KEY", "OPENAI_API_KEY", "KIWIBEAT_VISION_API_KEY", "KIWIBEAT_SPLIT_API_KEY"):
        secrets.extend(key_secrets(os.environ.get(name, "").split(",")))
    for name in ("KIWIBEAT_LLM_BASE_URL", "OPENAI_BASE_URL", "KIWIBEAT_VISION_BASE_URL", "KIWIBEAT_SPLIT_BASE_URL"):
        secrets.extend(url_secrets(os.environ.get(name, "")))
    secrets.extend(header_secrets(_json_object_env("KIWIBEAT_LLM_HEADERS")))
    for name in ("KIWIBEAT_LLM_EXTRA_BODY", "KIWIBEAT_VISION_EXTRA_BODY"):
        secrets.extend(body_secrets(_json_object_env(name)))
    # Short values would redact ordinary text; keys are never that short.
    return sorted({secret for secret in secrets if len(secret) >= 8}, key=len, reverse=True)


def _json_object_env(name: str) -> Dict[str, Any]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _redact(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, _REDACTED)
    return text


class _RedactingFormatter(logging.Formatter):
    def __init__(self, secrets: List[str]):
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        self._secrets = secrets

    def format(self, record: logging.LogRecord) -> str:
        return _redact(super().format(record), self._secrets)


def _configure_logging(verbose: bool, secrets: List[str]) -> logging.Handler:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_RedactingFormatter(secrets))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO if verbose else logging.WARNING)
    return handler
