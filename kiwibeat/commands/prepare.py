"""``kiwibeat prepare``: everything ``generate`` does before the model call,
written to a folder, so that a person or a host coding agent can play the
model (write the DSL by hand) and then run ``kiwibeat check``.

Local and deterministic: no model call and no model configuration; the only
network access is downloading the request's own http(s) images and base DSL.

The folder (``--out``) gets ``context.json``, ``system_prompt.md``,
``user_message.md`` (exactly what ``generate`` would send, without the
optional per-layer summaries that ``kiwibeat enrich`` adds), ``base_dsl.json``
for edits, ``images/`` (a local copy of every layer image) and ``previews/``
(what to look at: transparent images composited on a contrasting backdrop).

``context.json``::

    {"version": 1, "pipeline", "code_only", "request": <the normalized request>,
     "canvas": {"width", "height"}, "settings": {...}, "output": "dsl",
     "layer_order": {"preserved", "reason"},             # with_layer_urls, with_particle_effects
     "layers": [{"index", "slot_url", "local_image_path", "preview_image_path",
                 "preview_note", "width", "height", ..., "meta": {...}}],
     "reference_image": {...},                            # from_ref_image
     "edit": {...},                                       # edit_layers (see below)
     "particle_effects": [...], "particle_contract": {...},
     "particle_effect_sources": [...], "particle_sources": [...],   # with_particle_effects
     "request_warnings": [...],                           # edit_layers, with_particle_effects
     "text_layers": [...], "files": {"system_prompt", "user_message", "base_dsl"},
     "enriched": false}

``slot_url`` is the exact string a DSL ``asset.url`` must carry for that
layer; paths are relative to the folder.

A targeted layer edit (``edit_layers``: ``target_layers``,
``replacement_assets``, ``meta_overrides`` or an explicit ``canvas_size`` on
an edit) gets ``base_dsl.json`` = base' as the model sees it (the base
normalized, the meta overrides applied and the layers retimed; the
replacement images are put on after the answer, as in ``generate``) and an
``edit`` object: the resolved targets, the locked layers, the fields a target
may change, the replacements and the overrides. Without an
``edit_instruction`` the edit is code only (``code_only`` true): no prompt is
written and ``kiwibeat check`` completes it without ``--input``.

A particle request (``with_particle_effects``) also records the normalized
``particle_effects`` (what ``check`` restores the Particle Layers from), the
``particle_contract`` (read-only fields, what a Particle Layer may change and
within which bounds), ``particle_effect_sources`` (``{"preset": "<id>" |
null, "layer_ids"}`` per effect; null: given inline) and ``particle_sources``
(the preset entries only, the list ``kiwibeat convert --context`` reads; an
inline effect's GE scene goes to ``convert --particle-source``).

Prints one JSON object on stdout: ``{"ok": true, "context", "pipeline",
"code_only", "layers", "files"}`` (absolute paths), exit 0; or the failure
object of ``generate`` (``ok: false``, ``error_code``, ``error_stage``,
``retryable``, ``error_message``), exit 1.
"""

from __future__ import annotations

import argparse
import base64
import copy
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import context as ctxfile
from ..config import load_config
from ..core import particle_contract as contract
from ..core.errors import ImageResourceError, RouterError
from ..core.local_files import sniff_image
from ..core.response_warnings import layer_order_warning
from ..core.types import AgentInput, PipelineName
from ..observability import PipelineLog
from ..orchestrator import WITH_LAYER_URLS_AUTO_PLAN, setup_request
from ..pipelines import edit_dsl, text_only
from ..pipelines import edit_layers as el
from ..pipelines import with_layer_urls as wlu
from ..pipelines import with_particle_effects as wpe
from ..pipelines.base import PipelineDeps
from ..pipelines.edit_common import iter_layers
from ..pipelines.from_ref_image import text_only_input
from ..pipelines.summary_preview import BACKGROUNDS, preview_from_bytes
from ..prompts.registry import PromptRegistry
from ..request import parse_request, particle_effect_presets, particle_effect_sources
from ..storage.local import LocalImageStore

logger = logging.getLogger(__name__)

_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
_BACKDROP_NAMES = {"dark": "dark grey", "light": "light grey", "mid": "mid grey"}


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "prepare",
        help="write the prompt, local images and context of a request into a folder (no model call)",
        description=(
            "Prepare a request for a host agent (or a person) that writes the DSL itself: parse and "
            "normalize the request like `generate`, copy the layer images, build the previews to look "
            "at, and write system_prompt.md, user_message.md, context.json (and base_dsl.json for "
            "edits) into --out. Needs no model configuration. Then write the DSL and run "
            "`kiwibeat check` (a targeted edit without edit_instruction is code only: run "
            "`kiwibeat check` without --input)."
        ),
    )
    parser.add_argument("--request", required=True, help="request JSON file (same format as `generate`)")
    parser.add_argument("--out", required=True, help="context folder (created; earlier prepare output replaced)")
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    with ctxfile.command_logging(args.verbose):
        try:
            result = prepare(Path(args.request), Path(args.out))
            code = 0
        except Exception as exc:  # every failure becomes the failure JSON
            result = ctxfile.failure(exc)
            code = 1
    ctxfile.emit(result)
    return code


def prepare(request_path: Path, out_dir: Path) -> Dict[str, Any]:
    folder = out_dir.resolve()
    _claim_folder(folder)
    data = ctxfile.read_request(request_path)
    asset_dir = ctxfile.asset_dir(folder)
    cfg = load_config({"asset_dir": asset_dir} if asset_dir is not None else None)
    run_id = "prepare-" + time.strftime("%Y%m%d_%H%M%S")
    # data: images in the request go to the local store, as in `generate`.
    store = LocalImageStore(cfg.asset_dir) if cfg.allow_file_urls and cfg.asset_dir is not None else None
    inp = parse_request(data, base_dir=request_path.resolve().parent, asset_store=store,
                        allow_file_urls=cfg.allow_file_urls)
    inp, pipeline_name, image_resources = setup_request(inp, cfg, run_id=run_id)
    if pipeline_name == PipelineName.FROM_REF_IMAGE and inp.use_ref_splitter:
        raise RouterError(
            "kiwibeat prepare / check do not support from_ref_image with use_ref_splitter requests; run them "
            "with `kiwibeat generate` (or split the picture first with `kiwibeat split` and prepare the "
            "request it writes)"
        )
    if pipeline_name.value not in ctxfile.SUPPORTED_PIPELINES:
        raise RouterError(
            f"kiwibeat prepare / check do not support {pipeline_name.value} requests; run them with "
            "`kiwibeat generate`"
        )

    deps = PipelineDeps(llm=ctxfile.NO_MODEL, prompts=PromptRegistry(cfg), config=cfg, run_id=run_id,
                        image_resources=image_resources, converter=None)
    logs: List[str] = PipelineLog(logger, run_id, pipeline_name.value)
    context: Dict[str, Any] = {
        "version": ctxfile.CONTEXT_VERSION,
        "pipeline": pipeline_name.value,
        # True: nothing to write, `kiwibeat check` completes it without --input.
        "code_only": False,
        "request": None,
        "canvas": None,
        "settings": ctxfile.settings_snapshot(cfg),
        # check writes DSL only; `kiwibeat convert` makes Lottie / GE from it.
        "output": "dsl",
        "layers": [],
        "text_layers": [],
        "files": {
            "system_prompt": ctxfile.SYSTEM_PROMPT_FILE,
            "user_message": ctxfile.USER_MESSAGE_FILE,
            "base_dsl": None,
        },
        "enriched": False,
    }
    images: Dict[str, bytes] = {}
    base: Optional[dict] = None
    prompt: Optional[Tuple[str, str]]
    if pipeline_name == PipelineName.WITH_LAYER_URLS:
        prompt = _with_layer_urls(inp, deps, cfg, context, images)
    elif pipeline_name == PipelineName.WITH_PARTICLE_EFFECTS:
        prompt = _with_particle_effects(inp, deps, cfg, logs, context, images,
                                        presets=particle_effect_presets(data))
    elif pipeline_name == PipelineName.EDIT_DSL:
        system_prompt, user_message, base = _edit_dsl(inp, deps, logs, context, images)
        prompt = (system_prompt, user_message)
    elif pipeline_name == PipelineName.EDIT_LAYERS:
        prompt, base = _edit_layers(inp, deps, logs, context, images)
    elif pipeline_name == PipelineName.FROM_REF_IMAGE:
        prompt = _reference_image(inp, deps, cfg, context, images)
    else:
        prompt = text_only.build_prompts(deps.prompts, inp)
        context["request"] = ctxfile.input_to_json(inp)
        context["canvas"] = ctxfile.canvas_json(inp.canvas_size)

    for relative, raw in images.items():
        ctxfile.write_bytes(folder / relative, raw)
    if prompt is not None:
        ctxfile.write_text_atomic(folder / ctxfile.SYSTEM_PROMPT_FILE, prompt[0])
        ctxfile.write_text_atomic(folder / ctxfile.USER_MESSAGE_FILE, prompt[1])
    else:  # a code-only edit: the model is never asked
        context["files"]["system_prompt"] = context["files"]["user_message"] = None
    if base is not None:
        ctxfile.write_json(folder / ctxfile.BASE_DSL_FILE, base)
        context["files"]["base_dsl"] = ctxfile.BASE_DSL_FILE
    ctxfile.write_json(folder / ctxfile.CONTEXT_FILE, context)  # last: a failed run leaves none
    files = context["files"]
    return {
        "ok": True,
        "context": str(folder / ctxfile.CONTEXT_FILE),
        "pipeline": pipeline_name.value,
        "code_only": context["code_only"],
        "layers": len(context["layers"]),
        "files": {key: (str(folder / value) if value else None) for key, value in files.items()},
    }


# --- pipelines -------------------------------------------------------------------------

def _with_layer_urls(inp: AgentInput, deps: PipelineDeps, cfg: Any, context: Dict[str, Any],
                     images: Dict[str, bytes]) -> Tuple[str, str]:
    """What ``WithLayerUrlsPipeline.run`` does before the model call, minus
    the vision summaries: the order decision, the layer metas, the local
    measurement of every image (``_measure_layer``) and the prompt."""
    order_by_request, order_skipped = wlu.WithLayerUrlsPipeline()._requested_layer_order(inp, deps, deps.run_id)
    metas = _measured_layers(inp, cfg, context, images, order_by_request=order_by_request)
    context["layer_order"] = _layer_order(order_by_request, order_skipped)
    return wlu.build_prompts(
        deps.prompts, inp, metas, auto_plan=WITH_LAYER_URLS_AUTO_PLAN, preserve_source_order=False,
        preserve_layer_order=order_by_request,
    )


def _with_particle_effects(inp: AgentInput, deps: PipelineDeps, cfg: Any, logs: List[str],
                           context: Dict[str, Any], images: Dict[str, bytes], *,
                           presets: List[Optional[str]]) -> Tuple[str, str]:
    """What ``WithParticleEffectsPipeline.run`` does before the model call,
    minus the vision summaries: the request checks and the normalized
    effects, the order decision, the measured layers, the request warnings
    and the prompt (with the particle payload and instructions)."""
    pipeline = PipelineName.WITH_PARTICLE_EFFECTS.value
    effects = wpe.normalized_particle_effects(inp)
    order_by_request, order_skipped = wpe.WithParticleEffectsPipeline()._requested_layer_order(
        inp, deps, deps.run_id)
    metas = _measured_layers(inp, cfg, context, images, order_by_request=order_by_request)
    context["layer_order"] = _layer_order(order_by_request, order_skipped)
    context["request_warnings"] = wpe.particle_request_warnings(inp, order_skipped, logs, run_id=deps.run_id,
                                                                pipeline=pipeline)
    context["particle_effects"] = effects
    context["particle_contract"] = _particle_contract(effects, inp.canvas_size)
    # Per effect: the built-in preset it came from, or None (inline). convert reads
    # particle_sources (the preset ones); an inline effect's GE scene must be
    # given to convert (--particle-source, or added to particle_sources).
    context["particle_effect_sources"] = particle_effect_sources(effects, presets)
    context["particle_sources"] = [dict(item) for item in context["particle_effect_sources"] if item["preset"]]
    return wpe.build_prompts(deps.prompts, inp, metas, effects, preserve_layer_order=order_by_request)


def _measured_layers(inp: AgentInput, cfg: Any, context: Dict[str, Any], images: Dict[str, bytes], *,
                     order_by_request: bool) -> List[Any]:
    """The layer metas of ``inp`` measured locally (``_measure_layer``), one
    context row each (local copy, preview, measured facts, the meta); also
    the request, canvas and text layers of the context."""
    metas = wlu.initial_layer_metas(inp)
    file_kwargs = {} if getattr(cfg, "allow_file_urls", True) else {"allow_file_urls": False}
    count = len(metas)
    for idx, meta in enumerate(metas):
        result = wlu._LayerEnrichResult()
        size = wlu._measure_layer(idx, meta, result, **file_kwargs)
        if size is None or not getattr(size, "content", None):
            raise ImageResourceError(
                f"layer_urls[{idx}] could not be read: {' '.join(line.strip() for line in result.logs)}"
            )
        meta.extra.update(result.extra)
        row = _image_row(idx, meta.url, size.content, ctxfile.image_name(idx, count), images)
        row.update(_layer_facts(meta, keep_order=order_by_request))
        row["meta"] = ctxfile.meta_to_json(meta)
        context["layers"].append(row)
    context["request"] = ctxfile.input_to_json(inp)
    context["canvas"] = ctxfile.canvas_json(inp.canvas_size)
    context["text_layers"] = [dict(spec) for spec in inp.text_layers]
    return metas


def _layer_order(order_by_request: bool, order_skipped: Optional[str]) -> Dict[str, Any]:
    return {
        "preserved": order_by_request,
        "reason": order_skipped,
        "warnings": ([layer_order_warning(stage="request_setup", reason=order_skipped)]
                     if order_skipped == "duplicate_urls" else []),
    }


def _note_base_particle_sources(context: Dict[str, Any], base: Any) -> None:
    """An edit keeps the base's Particle Layers, and ``kiwibeat convert`` needs
    their Galacean Effects scenes again: record the built-in presets that own
    them as ``particle_sources`` (the form convert reads), and list the layers
    that belong to none (their scene must be given to convert with
    ``--particle-source``)."""
    from .. import presets
    from ..bridge import particle_layer_ids

    by_preset: Dict[str, List[str]] = {}
    unknown: List[str] = []
    for layer_id in particle_layer_ids(base):
        preset = presets.preset_for_layer(layer_id)
        if preset is None:
            unknown.append(layer_id)
        else:
            by_preset.setdefault(preset.id, []).append(layer_id)
    if by_preset or unknown:
        context[ctxfile.PARTICLE_SOURCES_KEY] = [
            {"preset": preset_id, "layer_ids": ids} for preset_id, ids in by_preset.items()]
        context["particle_layers_without_source"] = unknown


def _edit_dsl(inp: AgentInput, deps: PipelineDeps, logs: List[str], context: Dict[str, Any],
              images: Dict[str, bytes]) -> Tuple[str, str, dict]:
    """What ``EditDslPipeline.run`` does before the model call: the base
    resolved and normalized (``base_dsl.json``), the effective canvas, the prompt."""
    pipeline = PipelineName.EDIT_DSL.value
    inp, base = edit_dsl.resolve_edit_base(inp, deps, run_id=deps.run_id, pipeline=pipeline)
    ectx = edit_dsl.edit_context(inp, deps, base, logs, run_id=deps.run_id, pipeline=pipeline)
    system_prompt, user_message = edit_dsl.build_prompts(deps.prompts, ectx)
    # The base's own images (locked in an edit): local copies for the
    # preview page and for looking at; a base image that cannot be read is
    # noted, not fatal (generate never reads them).
    by_url = _base_image_urls(base)
    file_kwargs = {} if getattr(deps.config, "allow_file_urls", True) else {"allow_file_urls": False}
    for idx, (url, layer_ids) in enumerate(by_url.items()):
        row, _ = _base_image_row(idx, url, len(by_url), images, file_kwargs)
        row["layer_ids"] = layer_ids
        context["layers"].append(row)
    context["request"] = ctxfile.input_to_json(ectx.inp)
    context["canvas"] = ctxfile.canvas_json(ectx.eff_canvas)
    _note_base_particle_sources(context, ectx.base)
    return system_prompt, user_message, ectx.base


def _edit_layers(inp: AgentInput, deps: PipelineDeps, logs: List[str], context: Dict[str, Any],
                 images: Dict[str, bytes]) -> Tuple[Optional[Tuple[str, str]], dict]:
    """What ``EditLayersPipeline.run`` does before the model call
    (``resolve_edit_scope``): the base normalized, the overrides applied
    (base', ``base_dsl.json``), the targets resolved; the replacement images
    read (local copy, real pixel size); the prompt unless the edit is code
    only. Returns ``(prompt or None, base')``."""
    pipeline = PipelineName.EDIT_LAYERS.value
    meta_before: Dict[str, Any] = {}
    ectx, warnings = el.resolve_edit_scope(inp, deps, logs, run_id=deps.run_id, pipeline=pipeline,
                                           meta_before=meta_before)
    base = ectx.base_prime
    code_only = not el.uses_model(ectx)
    prompt = None if code_only else el.build_prompts(deps.prompts, ectx)
    file_kwargs = {} if getattr(deps.config, "allow_file_urls", True) else {"allow_file_urls": False}
    layers = {layer.get("id"): layer for layer in iter_layers(base.get("layers")) if layer.get("id")}
    replacements = dict(ectx.inp.replacement_assets or {})

    # Every image of base' and every replacement image: a local copy and a
    # preview (convert --context embeds them; the host looks at them).
    by_url = _base_image_urls(base)
    for layer_id, url in replacements.items():
        by_url.setdefault(url, [])
    sizes: Dict[str, Optional[Tuple[int, int]]] = {}
    rows_by_url: Dict[str, Dict[str, Any]] = {}
    for idx, (url, layer_ids) in enumerate(by_url.items()):
        row, size = _base_image_row(idx, url, len(by_url), images, file_kwargs)
        replaced_for = sorted(lid for lid, new_url in replacements.items() if new_url == url)
        row["layer_ids"] = layer_ids
        if replaced_for:
            row["replacement_for"] = replaced_for
        row["target"] = bool((set(layer_ids) | set(replaced_for)) & ectx.target_ids)
        for lid in replaced_for:
            sizes[lid] = (int(size[0]), int(size[1])) if size is not None else None
        rows_by_url[url] = row
        context["layers"].append(row)

    # The replacement as check applies it to base' (generate's code-only
    # result; a model answer that changes the target's width/height gets its
    # anchor rescaled from the answer's size instead).
    applied = copy.deepcopy(base)
    el._apply_replacement_assets(applied, replacements, [], image_sizes=sizes, **file_kwargs)
    applied_layers = {layer.get("id"): layer for layer in iter_layers(applied.get("layers")) if layer.get("id")}
    replacement_rows = []
    for layer_id, url in replacements.items():
        row = rows_by_url[url]
        old = layers.get(layer_id) or {}
        new = applied_layers.get(layer_id) or {}
        replacement_rows.append({
            "layer_id": layer_id,
            "url": url,
            "local_image_path": row.get("local_image_path"),
            "preview_image_path": row.get("preview_image_path"),
            "old_size": [old.get("width"), old.get("height")],
            "new_size": list(sizes[layer_id]) if sizes.get(layer_id) else None,
            "error": row.get("error"),
            "result": {key: copy.deepcopy(new.get(key)) for key in ("name", "width", "height", "anchor", "asset")},
        })

    resolution = el.resolve_target_tokens(base, inp.target_layers) if inp.target_layers else []
    resolved_ids = {lid for row in resolution for lid in row["ids"]}
    particle_guard = ectx.particle_guard
    wrapper_targets = sorted(ectx.target_ids & ectx.wrapper_ids)
    context["code_only"] = code_only
    context["request"] = ctxfile.input_to_json(ectx.inp)
    context["canvas"] = ctxfile.canvas_json(ectx.eff_canvas)
    context["request_warnings"] = warnings
    _note_base_particle_sources(context, base)
    context["edit"] = {
        # "model": the model (or the host) edits the targets; "code_only": base'
        # plus the replacement images, nothing to write.
        "kind": "code_only" if code_only else "model",
        "instruction": ectx.instruction,
        "target_resolution": resolution,
        "target_ids": sorted(ectx.target_ids),
        # Resolved, but Particle Layers are never edited (see request_warnings).
        "ignored_particle_targets": sorted(resolved_ids - ectx.target_ids),
        "locked_layer_ids": [lid for lid in layers if lid not in ectx.target_ids],
        "editable": _edit_rules(ectx, wrapper_targets),
        "replacements": replacement_rows,
        "meta_overrides": _override_record(inp, ectx, meta_before, base),
        "particle_base": particle_guard is not None,
        "notes": [
            "base_dsl.json is base': the base normalized, with the meta overrides applied (layers retimed for "
            "a new duration). Write the whole DSL from it; check copies only the target layers' editable "
            "fields back onto base' (every other layer, the layer tree and meta stay as in base_dsl.json).",
            "Replacement images are applied by check after the answer, as generate does: leave the asset of "
            "a replaced layer as it is in base_dsl.json; its width/height become the new image's size and its "
            "anchor is rescaled by new size / the answer's width and height.",
        ] if not code_only else [
            "The model is not asked (no edit_instruction, or every target was a Particle Layer): the edit is "
            "code only (base' plus the replacement images). Run `kiwibeat check --context <folder> --output "
            "final.json` without --input.",
        ],
    }
    return prompt, base


def _edit_rules(ectx: Any, wrapper_targets: List[str]) -> Dict[str, Any]:
    """What a target layer may change, as ``_splice`` and the edit checks
    read it (``kiwibeat check`` enforces exactly this)."""
    return {
        "target_fields": list(el._EDITABLE_FIELDS),
        "text_target_fields": list(el._TEXT_FIELDS),
        "meta_fields": ["name"],
        "locked_fields": ["id", "parent", "children", "type"],
        "locked_meta": ["duration", "fps", "loop", "width", "height"],
        "asset": {
            "llm_svg": ("the answer's svg is taken" if ectx.allow_svg
                        else "kept from base' (a redrawn svg is put back, with an svg_assets_restored warning)"),
            "user": "must stay as in base' (any change is an error); images change through replacement_assets",
            "retrieved": "must stay as in base' (any change is an error)",
            "replaced": "set from replacement_assets; width/height and anchor follow the new image",
        },
        "particle_wrapper_targets": {"ids": wrapper_targets, "fields": ["position z"]},
        "time_bounds": [0, ectx.duration],
        "rules": [
            "every target layer must be in the answer, at any depth",
            "time_range and animation times of the targets stay within [0, meta.duration]",
            "an anchor animation is allowed only where base' already animates that layer's anchor",
            "layers the answer adds, and every change outside the target layers, are dropped",
        ],
    }


def _override_record(inp: AgentInput, ectx: Any, meta_before: Dict[str, Any], base: dict) -> Dict[str, Any]:
    """The global changes ``resolve_edit_scope`` applied to the base (``inp``
    is the request before the scope gave it the effective canvas)."""
    keys = ("duration", "fps", "loop", "width", "height")
    after = base.get("meta") or {}
    before_duration, after_duration = meta_before.get("duration"), after.get("duration")
    factor = None
    if (isinstance(before_duration, (int, float)) and isinstance(after_duration, (int, float))
            and before_duration > 0 and after_duration != before_duration):
        factor = float(after_duration) / float(before_duration)
    return {
        "requested": dict(ectx.inp.meta_overrides or {}),
        # effective_canvas: the request's explicit canvas, else the base's, else the default.
        "canvas_from": ("request" if inp.canvas_size_explicit and inp.canvas_size else
                        "base" if _positive(meta_before.get("width")) and _positive(meta_before.get("height"))
                        else "default"),
        "before": {key: meta_before.get(key) for key in keys},
        "after": {key: after.get(key) for key in keys},
        # Every layer's time_range and keyframe times were multiplied by this
        # (Particle Layers and their wrappers excepted).
        "retime_factor": factor,
    }


def _positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _reference_image(inp: AgentInput, deps: PipelineDeps, cfg: Any, context: Dict[str, Any],
                     images: Dict[str, bytes]) -> Tuple[str, str]:
    """A reference image without the splitter runs as text-only with the
    whole image attached to the user message."""
    forwarded = text_only_input(inp)
    file_kwargs = {} if getattr(cfg, "allow_file_urls", True) else {"allow_file_urls": False}
    try:
        size = wlu._read_image_size(forwarded.ref_image_url, **file_kwargs)
    except Exception as exc:
        raise ImageResourceError(f"ref_image_url could not be read: {type(exc).__name__}: {exc}") from exc
    row = _image_row(0, forwarded.ref_image_url, size.content, "reference", images)
    row.pop("index")
    row["note"] = "generate attaches this image to the user message; look at it as the reference"
    context["reference_image"] = row
    context["request"] = ctxfile.input_to_json(forwarded)
    context["canvas"] = ctxfile.canvas_json(forwarded.canvas_size)
    return text_only.build_prompts(deps.prompts, forwarded)


# --- particles -------------------------------------------------------------------------

def _particle_contract(effects: List[dict], canvas: Any) -> Dict[str, Any]:
    """What ``validate_and_restore_particle_dsl`` lets an answer change on a
    Particle Layer, as data: the read-only fields (restored from
    ``particle_effects``), the writable ones and, per layer, their bounds."""
    width, height = (float(canvas[0]), float(canvas[1]))
    return {
        "read_only": ["id", "type", "name", "description", "particle.shape"],
        "writable": ["width", "height", "position", "particle.options.maxCount",
                     "particle.options.startLifetime", "particle.emission.rateOverTime",
                     "particle.emission.bursts"],
        "layer_keys": sorted(contract.MODEL_LAYER_KEYS),
        "rules": [
            "every Particle Layer of particle_effects appears exactly once, at the top level of layers, with its id",
            "read-only fields are restored from particle_effects whatever the answer says; other keys are dropped",
            "no ordinary layer has a Particle Layer as parent; layer ids are unique",
            "a GE value keeps its tag and shape ([0, v] or [4, [min, max]]); a value of 0 stays 0",
            "each edited number stays within edit_factor x its source value",
            "bursts keep their number and keys; time/interval/cycles change only as a whole schedule "
            "(see the bursts entries)",
            "width/height whose ratio drifts from the source by more than aspect_ratio_tolerance are "
            "rescaled uniformly to the source ratio",
        ],
        "edit_factor": [contract.MIN_EDIT_FACTOR, contract.MAX_EDIT_FACTOR],
        "max_particle_count": contract.MAX_PARTICLE_COUNT,
        "max_burst_cycles": contract.MAX_BURST_CYCLES,
        "max_burst_events": contract.MAX_BURST_EVENTS,
        "runtime_max_count": contract.MAX_RUNTIME_PARTICLES,
        "aspect_ratio_tolerance": contract.ASPECT_RATIO_TOLERANCE,
        # `kiwibeat check --final` clamps these into their bounds instead of failing.
        "clamped_on_final": sorted(contract.CLAMPABLE_DIAGNOSTIC_CODES),
        "layers": [_particle_layer_bounds(layer, width, height)
                   for effect in effects for layer in effect["particle_layers"]],
    }


def _particle_layer_bounds(layer: Dict[str, Any], width: float, height: float) -> Dict[str, Any]:
    source_w, source_h = float(layer["width"]), float(layer["height"])
    position = [float(value) for value in layer["position"]["value"]]
    particle = layer["particle"]
    options, emission = particle["options"], particle["emission"]
    max_count = int(float(options["maxCount"]))
    low, high = contract._integer_edit_bounds(max_count, contract.MAX_PARTICLE_COUNT)
    bounds: Dict[str, Any] = {
        "id": layer["id"],
        "width": {"source": layer["width"], "max": max(width * 4, source_w)},
        "height": {"source": layer["height"], "max": max(height * 4, source_h)},
        "position": {
            "source": layer["position"]["value"], "static": True,
            "x": [min(-width * 4, position[0]), max(width * 8, position[0])],
            "y": [min(-height * 4, position[1]), max(height * 8, position[1])],
        },
        "particle.options.maxCount": {
            "source": options["maxCount"], "range": [low, high],
            "note": "never an error: clamped into range, raised to the capacity the emission needs (at most "
                    f"max({contract.MAX_PARTICLE_COUNT}, source)), capped at {contract.MAX_RUNTIME_PARTICLES}",
        },
        "particle.options.startLifetime": _expression_bounds(options["startLifetime"], positive=True),
        "particle.emission.rateOverTime": _expression_bounds(emission["rateOverTime"], positive=False),
    }
    if "bursts" in emission:
        bursts = []
        for burst in emission["bursts"]:
            entry: Dict[str, Any] = {"source": copy.deepcopy(burst)}
            if "count" in burst:
                count = float(burst["count"])
                entry["count"] = ([0, 0] if count <= 0 else
                                  list(contract._integer_edit_bounds(int(count), contract.MAX_PARTICLE_COUNT)))
            entry["schedule"] = (
                "time/interval/cycles: an edited schedule must fire within meta.duration, its effective rounds "
                f"stay within [{contract.MIN_EDIT_FACTOR}, {contract.MAX_EDIT_FACTOR}] x the source's (at least 1), "
                f"finite cycles at most max({contract.MAX_BURST_CYCLES}, source cycles), and every round fits "
                "the duration; a source burst that never fires cannot be activated"
            )
            bursts.append(entry)
        bounds["particle.emission.bursts"] = bursts
    return bounds


def _expression_bounds(value: Any, *, positive: bool) -> Dict[str, Any]:
    """Allowed values of a GE number ``[tag, value]`` (tag 0) or ``[tag, [min,
    max]]`` (tag 4): each within the edit factor of its source, 0 locked."""
    tag, numbers = contract._expression(value, field="source", positive=positive)
    ranges = [[0, 0] if number <= 0 else [number * contract.MIN_EDIT_FACTOR, number * contract.MAX_EDIT_FACTOR]
              for number in numbers]
    return {"source": copy.deepcopy(value), "tag": tag, "ranges": ranges}


# --- images ----------------------------------------------------------------------------

def _base_image_urls(base: dict) -> Dict[str, List[str]]:
    """``{url: [layer ids]}`` of the caller / retrieved images of an edit base, in tree order."""
    by_url: Dict[str, List[str]] = {}
    for layer in iter_layers(base.get("layers")):
        asset = layer.get("asset")
        if (isinstance(asset, dict) and asset.get("source") in ("user", "retrieved")
                and isinstance(asset.get("url"), str) and asset["url"]):
            by_url.setdefault(asset["url"], []).append(str(layer.get("id")))
    return by_url


def _base_image_row(idx: int, url: str, count: int, images: Dict[str, bytes],
                    file_kwargs: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Any]]:
    """The row of one image an edit names (a local copy and a preview), and
    its size; an image that cannot be read is a row with an ``error``
    (``generate`` does not read the base's images)."""
    try:
        size = wlu._read_image_size(url, **file_kwargs)
    except Exception as exc:
        return {
            "index": idx, "slot_url": url, "local_image_path": None,
            "preview_image_path": None, "error": f"{type(exc).__name__}: {exc}"[:300],
        }, None
    row = _image_row(idx, url, size.content, ctxfile.image_name(idx, count), images)
    row["width"], row["height"] = int(size[0]), int(size[1])
    return row, size


def _image_row(index: int, url: str, content: bytes, name: str, images: Dict[str, bytes]) -> Dict[str, Any]:
    """Local copy + preview of one image (queued in ``images``) and its context row."""
    extension = _EXTENSIONS[sniff_image(content)]
    local = f"{ctxfile.IMAGES_DIR}/{name}.{extension}"
    images[local] = content
    row: Dict[str, Any] = {"index": index, "slot_url": url, "local_image_path": local,
                           "preview_image_path": local}
    try:
        # The vision summary's preview: transparent artwork on a contrasting
        # backdrop, cropped to its visible pixels (None for opaque images).
        preview = preview_from_bytes(content)
    except Exception as exc:  # as in generate: the original image is used instead
        logger.warning("preview of %s failed, the original image is used: %s", local, exc)
        preview = None
    if preview is not None:
        header, _, encoded = preview.data_url.partition(",")
        ext = "jpg" if preview.image_format == "jpeg" else "png"
        path = f"{ctxfile.PREVIEWS_DIR}/{name}.{ext}"
        images[path] = base64.b64decode(encoded)
        row.update(
            preview_image_path=path,
            preview_note=(
                f"Shown on a solid {_BACKDROP_NAMES[preview.background]} backdrop "
                f"({BACKGROUNDS[preview.background][0]}) so transparent areas are visible; the backdrop "
                "is not part of the asset. Cropped to the visible pixels plus a margin: "
                f"crop box [x, y, w, h] = {preview.crop_box} of the original image."
            ),
            preview_background=preview.background_hex,
            preview_crop_box=list(preview.crop_box),
        )
    return row


def _layer_facts(meta: Any, *, keep_order: bool) -> Dict[str, Any]:
    """Readable copies of the measured facts in ``meta.extra`` (the prompt
    shows the same values)."""
    extra = meta.extra or {}
    facts: Dict[str, Any] = {
        "width": extra.get("image_width"),
        "height": extra.get("image_height"),
        "aspect_ratio": extra.get("aspect_ratio"),
        "opaque_bbox": extra.get("alpha_bbox"),
        "start_bbox": list(meta.bbox) if meta.bbox else None,
    }
    if extra.get("rotation"):
        facts["rotation"] = extra["rotation"]
        if extra.get("rotated_bbox"):
            facts["rotated_bbox"] = extra["rotated_bbox"]
        if extra.get("rotated_size"):
            facts["rotated_size"] = extra["rotated_size"]
    if keep_order:
        facts["source_z"] = extra.get("idx")
    if extra.get("summary"):
        facts["summary"] = extra["summary"]
    return facts


# --- the folder ------------------------------------------------------------------------

_OWN_FILES = (ctxfile.CONTEXT_FILE, ctxfile.SYSTEM_PROMPT_FILE, ctxfile.USER_MESSAGE_FILE, ctxfile.BASE_DSL_FILE)
_OWN_DIRS = (ctxfile.IMAGES_DIR, ctxfile.PREVIEWS_DIR)


def _claim_folder(folder: Path) -> None:
    """Create ``folder`` or take over a folder prepare wrote before: its
    earlier output (not ``assets/``, which later DSLs may reference, and not
    files others put there) is removed first. Any other non-empty folder is
    refused, so a wrong ``--out`` never loses data."""
    if folder.exists() and not folder.is_dir():
        raise RouterError(f"--out {folder} exists and is not a folder")
    # Only the marker identifies an earlier prepare output: a context.json alone is not
    # enough (other commands and people write files of that name too).
    if folder.is_dir() and any(folder.iterdir()) and not (folder / ctxfile.MARKER_FILE).is_file():
        raise RouterError(
            f"--out {folder} is a non-empty folder that kiwibeat prepare did not write "
            f"(no {ctxfile.MARKER_FILE} marker); choose an empty or new folder"
        )
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ctxfile.MARKER_FILE).write_text(
        "Written by `kiwibeat prepare`; a new prepare run replaces its files here.\n", encoding="utf-8")
    for name in _OWN_FILES:
        path = folder / name
        if path.is_file() or path.is_symlink():
            path.unlink()
    for name in _OWN_DIRS:
        path = folder / name
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
