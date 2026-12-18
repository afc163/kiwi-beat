"""Whole-DSL editing: anchored natural-language edit of an existing DSL.

Takes a base DSL (inline ``base_dsl`` or loaded from ``parent_run_id``) plus an
``edit_instruction``, asks the LLM for a minimally-changed full DSL, then:
  - per-layer asset policy: external images (source=user/retrieved) are
    deterministically restored from base (anti-fabrication); ``llm_svg`` layers
    are restored from base as well and SVG layers the LLM adds are dropped
    (with KIWIBEAT_ALLOW_LLM_SVG=1 ``llm_svg`` layers accept the LLM's new svg,
    so instructions that change a shape or look take effect, while the other
    fields (source/format/url/prompt) stay locked to the base),
  - inherits the base canvas unless the caller passed one explicitly,
  - validates + round-trips like the other pipelines,
  - records ``parent_run_id`` for the version chain.
"""
from __future__ import annotations

import copy
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..deadline import request_budget
from ..core.bridge_compat import apply_bridge_compat
from ..core.errors import EditError, LLMSchemaError, ValidationError
from ..core.io_utils import make_run_dir, write_json, write_text
from ..observability import PipelineLog, llm_call_metadata, log_event, logged_stage
from ..core.types import AgentInput, AgentOutput, PipelineName
from ..core.validators.animation_schema import (
    anchor_motion_warnings,
    bridge_value_jumps,
    normalize_animation_schema,
    validate_animation_schema,
)
from ..core.validators.image_assets import validate_image_assets
from ..core.validators.llm_svg_guard import (
    base_svg_assets, is_svg_layer, svg_asset_key, svg_layer_ids, text_sizes,
)
from ..core.validators.particle_edit_guard import (
    ParticleEditGuard,
    has_particle_layers,
    ordinary_layer_ids,
    particle_free_projection,
)
from ..core.validators.position_recovery import restore_empty_positions
from ..core.validators.structure import validate_dsl_structure
from ..core.validators.svg_assets import validate_svg_assets
from .base import PipelineDeps
from .edit_common import (
    effective_canvas,
    iter_layers,
    particle_base_input,
    prepare_edit_base,
    resolve_base,
)
from .postprocessing import (
    add_svg_namespaces,
    drop_model_svg_layers,
    finalize_generated_dsl,
    finalize_text_blocks,
    report_svg_assets_restored,
    separate_z_ties,
    without_layer_asset_sources,
    write_output_artifacts,
)

logger = logging.getLogger(__name__)


@dataclass
class EditDslContext:
    """Request-level data the per-response steps read (built in ``run()``):
    the resolved base and what was derived from it.

    ``deps`` serves ``config``, ``converter``, ``image_resources`` and
    ``debug``; the per-response functions never touch ``deps.llm`` or
    ``deps.prompts``.
    """

    inp: AgentInput
    deps: PipelineDeps
    logs: List[str]
    run_id: str
    run_dir: Optional[Path]
    pipeline: str
    base: dict
    # None for a particle-free base.
    particle_guard: Optional[ParticleEditGuard]
    # KIWIBEAT_ALLOW_LLM_SVG.
    allow_svg: bool
    base_svg_ids: set
    base_svgs: Dict[str, Dict[str, Any]]
    base_texts: Dict[str, Optional[float]]
    base_ids: set
    base_image_urls: set
    eff_canvas: Tuple[int, int]


@dataclass
class EditDslFinal:
    """What ``run()`` needs after ``finalize_accepted_dsl``."""

    lottie: Optional[dict]  # None: no converter, nothing compiled
    conversion_started: float


class EditDslPipeline:
    """EDIT_DSL: apply a natural-language tweak on top of an existing DSL."""

    name = PipelineName.EDIT_DSL

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        budget = request_budget(deps.config, pipeline_started=time.monotonic())
        run_id = deps.run_id or "edit_dsl"
        logs: List[str] = PipelineLog(logger, run_id, self.name.value)
        debug = deps.debug

        instruction = (inp.edit_instruction or "").strip()
        if not instruction:
            raise EditError("an edit needs a non-empty edit_instruction")

        _log_user_intent(inp, logs)

        inp, base = resolve_edit_base(inp, deps, run_id=run_id, pipeline=self.name.value)
        ctx = edit_context(inp, deps, base, logs, run_id=run_id, pipeline=self.name.value)
        inp, particle_guard, eff_canvas = ctx.inp, ctx.particle_guard, ctx.eff_canvas
        particle_warnings: List[dict] = []
        svg_warnings: List[dict] = []

        run_dir = None
        if debug:
            run_dir = make_run_dir(deps.config.output_root, label=instruction[:24] or "edit")
            write_json(run_dir / "input.json", _input_to_dict(inp, base))
        run_dir = deps.configure_sse_debug(inp, run_dir)
        ctx.run_dir = run_dir

        log_event(
            logger,
            "edit_instruction_resolved",
            trace_id=run_id,
            pipeline=self.name.value,
            edit_instruction=instruction,
            parent_run_id=inp.parent_run_id,
            canvas_size=list(eff_canvas),
        )

        system_prompt, user_message = build_prompts(deps.prompts, ctx)
        prompt_text = "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + user_message
        if debug and run_dir:
            write_text(run_dir / "prompt.txt", prompt_text)

        max_attempts = 1 + max(0, deps.config.validation_retries)
        last_error: Optional[Exception] = None
        edited: Optional[dict] = None
        for attempt in range(1, max_attempts + 1):
            now = time.monotonic()
            if not budget.admits(now):
                # Too little time left for a model call (kiwibeat/deadline.py):
                # an earlier attempt's error stays the result, else timeout.
                timeout_exc = budget.refuse_attempt(
                    now, logger=logger, trace_id=run_id, pipeline=self.name.value,
                    attempt=attempt, last_error=last_error,
                )
                logs.append(f"[attempt {attempt}/{max_attempts}] too little time left, no model call: {timeout_exc}")
                raise last_error if last_error is not None else timeout_exc
            logs.append(f"[attempt {attempt}/{max_attempts}] LLM editing…")
            attempt_started = time.monotonic()
            log_event(
                logger,
                "llm_attempt_start",
                trace_id=run_id,
                pipeline=self.name.value,
                stage="llm_generate",
                attempt=attempt,
                max_attempts=max_attempts,
                system_prompt_chars=len(system_prompt),
                user_message_chars=len(user_message),
            )
            try:
                edited = deps.llm.generate_dsl(
                    system_prompt, user_message, mode_hint=self.name,
                    deadline_monotonic=budget.deadline,
                )
            except Exception as exc:
                last_error = exc
                logs.append(f"  LLM edit failed: {type(exc).__name__}: {exc}")
                try:
                    if not getattr(exc, "stage", None):
                        setattr(exc, "stage", "llm_generate")
                except Exception:
                    pass
                log_event(
                    logger,
                    "llm_attempt_failed",
                    trace_id=run_id,
                    level=logging.WARNING,
                    pipeline=self.name.value,
                    stage="llm_generate",
                    attempt=attempt,
                    max_attempts=max_attempts,
                    elapsed_ms=round((time.monotonic() - attempt_started) * 1000, 3),
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    llm=llm_call_metadata(deps.llm),
                )
                if attempt < max_attempts and isinstance(exc, LLMSchemaError):
                    continue
                raise

            log_event(
                logger,
                "llm_attempt_succeeded",
                trace_id=run_id,
                pipeline=self.name.value,
                stage="llm_generate",
                attempt=attempt,
                max_attempts=max_attempts,
                elapsed_ms=round((time.monotonic() - attempt_started) * 1000, 3),
                llm=llm_call_metadata(deps.llm),
            )

            with logged_stage(
                logger,
                trace_id=run_id,
                pipeline=self.name.value,
                stage="postprocess_dsl",
                attempt=attempt,
            ):
                edited, restored_rows, places = prepare_candidate(ctx, edited)

            if debug and run_dir:
                write_json(run_dir / f"dsl_attempt_{attempt}.json", edited)

            try:
                with logged_stage(
                    logger,
                    trace_id=run_id,
                    pipeline=self.name.value,
                    stage="validate_dsl",
                    attempt=attempt,
                ):
                    svg_warnings, particle_warnings = validate_candidate(ctx, edited, attempt, restored_rows, places)
            except ValidationError as exc:
                last_error = exc
                logs.append(f"  validation failed: {exc}")
                if attempt < max_attempts:
                    continue
                raise
            logs.append("  asset checks passed")
            break
        assert edited is not None  # for type narrowing
        final = finalize_accepted_dsl(ctx, edited)
        lottie, conversion_started = final.lottie, final.conversion_started

        _log_edit_diff(base, edited, logs)

        with logged_stage(
            logger,
            trace_id=run_id,
            pipeline=self.name.value,
            stage="write_output_artifacts",
            output_format=inp.output_format.value,
        ):
            lottie_text, ge_text = write_output_artifacts(
                run_dir=run_dir,
                dsl=edited,
                lottie=lottie,
                inp=inp,
                logs=logs,
                image_resources=deps.image_resources,
                image_asset_mode=deps.config.lottie_image_mode,
                converter=deps.converter,
            )
        budget.log_conversion(logger, trace_id=run_id, pipeline=self.name.value,
                              started=conversion_started, now=time.monotonic())
        if debug and run_dir:
            write_text(run_dir / "log.txt", "\n".join(logs))

        return AgentOutput(
            lottie_json="" if particle_guard is not None else lottie_text,
            dsl=edited,
            pipeline=self.name,
            logs=logs,
            output_format=inp.output_format,
            ge_json=ge_text,
            run_id=run_dir.name if run_dir else run_id,
            run_dir=run_dir,
            parent_run_id=inp.parent_run_id or "",
            prompt=prompt_text,
            warnings=particle_warnings + svg_warnings,
        )


def resolve_edit_base(inp: AgentInput, deps: PipelineDeps, *, run_id: str, pipeline: str) -> Tuple[AgentInput, dict]:
    """``(inp, base)``: the base DSL resolved (``resolve_base``) and
    normalized as the model sees it (``prepare_edit_base``: embedded images
    published, nested text blocks flattened, size checked). A particle base
    narrows ``inp`` to DSL output (``particle_base_input``)."""
    with logged_stage(
        logger, trace_id=run_id, pipeline=pipeline, stage="resolve_base",
    ):
        base = resolve_base(
            inp, deps.config, run_id=run_id, pipeline=pipeline,
        )
        # A particle base edits to DSL only (rejects explicit Lottie/GE).
        inp = particle_base_input(inp, base)
    with logged_stage(logger, trace_id=run_id, pipeline=pipeline, stage="image_resources"):
        prepare_edit_base(base, deps.image_resources, deps.config.max_base_dsl_chars, run_id=run_id)
    return inp, base


def edit_context(inp: AgentInput, deps: PipelineDeps, base: dict, logs: List[str], *, run_id: str,
                 pipeline: str, run_dir: Optional[Path] = None) -> EditDslContext:
    """The per-request context for a normalized ``base`` (from
    ``resolve_edit_base``): what the edit checks derive from the base, and
    ``inp`` with the effective canvas (inherited from the base unless the
    caller gave one; an input that already carries it is unchanged)."""
    # Particle Layers (and their wrappers) are read-only in an edit; None
    # for a particle-free base, which then runs exactly as before.
    particle_guard = ParticleEditGuard(base) if has_particle_layers(base) else None
    # Without KIWIBEAT_ALLOW_LLM_SVG the base's own SVG layers stay (assets
    # restored, never redrawn); SVG layers the model adds are dropped
    # unless a solid rect, and so are its glyph stand-in texts.
    allow_svg = bool(getattr(deps.config, "allow_llm_svg", False))
    base_svg_ids = svg_layer_ids(base)
    base_svgs = base_svg_assets(base)
    base_texts = text_sizes(base)
    base_ids = {layer["id"] for layer in iter_layers(base.get("layers")) if isinstance(layer.get("id"), str)}
    base_image_urls = {layer["asset"]["url"] for layer in iter_layers(base.get("layers"))
                       if isinstance(layer.get("asset"), dict) and isinstance(layer["asset"].get("url"), str)
                       and layer["asset"].get("source") in ("user", "retrieved")}

    # Only overwrite the canvas when the caller asked explicitly,
    # otherwise inherit the base DSL's canvas (don't silently force 400x400).
    eff_canvas = effective_canvas(inp, base, logs)
    inp = replace(inp, canvas_size=eff_canvas, canvas_size_explicit=True)
    return EditDslContext(
        inp=inp, deps=deps, logs=logs, run_id=run_id, run_dir=run_dir, pipeline=pipeline,
        base=base, particle_guard=particle_guard, allow_svg=allow_svg, base_svg_ids=base_svg_ids,
        base_svgs=base_svgs, base_texts=base_texts, base_ids=base_ids, base_image_urls=base_image_urls,
        eff_canvas=eff_canvas,
    )


def build_prompts(prompts, ctx: EditDslContext) -> Tuple[str, str]:
    """``(system_prompt, user_message)`` sent to the model for an edit
    context (``run()`` and ``kiwibeat prepare``)."""
    return prompts.build(
        PipelineName.EDIT_DSL,
        base_dsl=ctx.base,
        edit_instruction=(ctx.inp.edit_instruction or "").strip(),
        canvas_size=ctx.eff_canvas,
    )


def prepare_candidate(ctx: EditDslContext, edited: dict) -> Tuple[dict, List[Dict[str, Any]], Dict[str, tuple]]:
    """Asset restore and deterministic fixes on a fresh model response,
    before validation (the body of the ``postprocess_dsl`` stage). Works in
    place; returns ``(edited, restored_rows, places)`` for ``validate_candidate``."""
    inp, deps, logs, base, allow_svg = ctx.inp, ctx.deps, ctx.logs, ctx.base, ctx.allow_svg
    # Assets are owned by base; an anchored edit cannot swap pixels.
    restored_rows = _restore_assets_from_base(edited, base, logs, allow_redraw=allow_svg)
    if not allow_svg:
        restored_rows += _revert_drawn_base_layers(edited, base)
    finalize_generated_dsl(edited, inp, deps, logs, resolve_images=False)
    # Where every drawing sat before the guard takes new ones out (to detect swaps).
    places = {} if allow_svg else _layer_places(edited)
    return edited, restored_rows, places


def validate_candidate(ctx: EditDslContext, edited: dict, attempt: int, restored_rows: List[Dict[str, Any]],
                       places: Dict[str, tuple]) -> Tuple[List[dict], List[dict]]:
    """Checks and repairs of one prepared response, in place (the body of the
    ``validate_dsl`` stage). Raises ``ValidationError``; returns
    ``(svg_warnings, particle_warnings)`` (the latter ``[]`` for a
    particle-free base). Extends ``restored_rows`` in place."""
    deps, logs, run_id, base = ctx.deps, ctx.logs, ctx.run_id, ctx.base
    particle_guard, allow_svg = ctx.particle_guard, ctx.allow_svg
    base_svg_ids, base_svgs, base_texts = ctx.base_svg_ids, ctx.base_svgs, ctx.base_texts
    base_ids, base_image_urls = ctx.base_ids, ctx.base_image_urls
    particle_warnings: List[dict] = []
    # New drawings go before anything else looks at the layers.
    drop_warnings = drop_model_svg_layers(
        edited, deps, logs, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt,
        user_urls=base_image_urls, keep_ids=base_svg_ids, base_svg_assets=base_svgs,
        keep_text_ids=base_ids, protect_ids=base_ids, base_text_sizes=base_texts,
    )
    if not allow_svg:
        restored_rows += _reinsert_swapped_base_svgs(edited, base, drop_warnings, places)
    svg_warnings = report_svg_assets_restored(
        restored_rows, logs, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt,
    ) + drop_warnings
    # First, so every check below sees the base particle pairs;
    # a moved/renamed/new particle raises here and retries.
    scope: Dict[str, Any] = {}
    if particle_guard is not None:
        particle_warnings = particle_guard.restore(edited)
        if particle_warnings:
            log_event(logger, "particle_edit_restored", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt,
                      layers=[(w["layer_id"], w["reason"]) for w in particle_warnings])
            logs.append("  Particle Layers restored from the base: "
                        f"{[(w['layer_id'], w['reason']) for w in particle_warnings]}")
        # Ordinary-layer validators never see Particle Layers.
        scope = {"layer_ids": ordinary_layer_ids(edited)}
    # The whole tree as returned (base particle pairs restored above).
    validate_dsl_structure(edited)
    _validate_external_asset_identity(edited, base)
    normalized = normalize_animation_schema(edited, **scope)
    if normalized:
        logs.append(f"  animation curves normalized: {len(normalized)}")
    restored = restore_empty_positions(edited, base_dsl=base, **scope)
    if restored:
        logs.append(f"  positions restored (no new position animation generated): {restored}")
    jumps = bridge_value_jumps(edited, **scope)
    if jumps:
        log_event(logger, "animation_jumps_bridged", trace_id=run_id,
                  pipeline=ctx.pipeline, attempt=attempt, changes=jumps)
        logs.append(f"  instant animation resets turned into 1-frame transitions: {len(jumps)}")
    # An anchor animation is an error unless the base layer had one; those
    # stay, with a warning (returned with the SVG warnings).
    validate_animation_schema(edited, anchor_base=base, **scope)
    svg_warnings += anchor_motion_warnings(edited, stage="validate_dsl", **scope)
    # retrieved assets are filtered out before SVG validation (the SVG
    # validator only understands llm_svg / user).
    add_svg_namespaces(edited, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt)
    validate_svg_assets(without_layer_asset_sources(edited, {"retrieved"}), allow_mixed=True)
    validate_image_assets(edited)
    return svg_warnings, particle_warnings


def finalize_accepted_dsl(ctx: EditDslContext, edited: dict) -> EditDslFinal:
    """Once on the accepted response: tie separation, ``finalize_text_blocks``,
    then the compile and its log line. Works in place on ``edited``."""
    deps, logs, run_id, particle_guard = ctx.deps, ctx.logs, ctx.run_id, ctx.particle_guard
    # Tied sibling z get distinct values before the compile. Particle
    # Layers stay as in the base (locked); their wrappers' z may move,
    # which the particle guard allows.
    separate_z_ties(edited, deps, logs, trace_id=run_id, pipeline=ctx.pipeline,
                    locked_ids={layer.get("id") for layer in iter_layers(edited.get("layers"))
                                if layer.get("type") == "particle" and isinstance(layer.get("id"), str)})
    finalize_text_blocks(edited, logs)

    conversion_started = time.monotonic()
    if deps.converter is None:  # no converter: DSL only, nothing to compile
        # Last step (core/bridge_compat.py), after every check.
        apply_bridge_compat(edited, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
        return EditDslFinal(lottie=None, conversion_started=conversion_started)
    with logged_stage(
        logger, trace_id=run_id, pipeline=ctx.pipeline, stage="dsl_to_lottie",
    ):
        # A particle base compiles its ordinary layers only, as a check:
        # the output is DSL-only (Lottie/GE cannot carry the particles).
        comp, lottie = deps.converter.dsl_to_lottie(
            particle_free_projection(edited)[0] if particle_guard is not None else edited,
            image_asset_mode=deps.config.lottie_image_mode,
            alpha_bleed=deps.config.alpha_bleed,
        )
    logs.append(
        f"DSL → IR → Lottie ok (layers={len(lottie.get('layers', []))}, "
        f"w={lottie.get('w')}, h={lottie.get('h')})"
    )
    apply_bridge_compat(edited, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    return EditDslFinal(lottie=lottie, conversion_started=conversion_started)


def _validate_external_asset_identity(edited: dict, base: dict) -> None:
    """Bind external images to base IDs without banning new SVG/group layers."""
    base_by_id: Dict[str, dict] = {}
    for layer in iter_layers(base.get("layers")):
        lid = layer.get("id")
        if not isinstance(lid, str) or not lid or lid in base_by_id:
            raise ValidationError("the base DSL's layer ids must be non-empty, unique strings",
                                  model_feedback="基底 DSL 的 Layer id 必须是非空且唯一的字符串")
        base_by_id[lid] = layer
    external = {
        lid: layer for lid, layer in base_by_id.items()
        if isinstance(layer.get("asset"), dict)
        and layer["asset"].get("source") in ("user", "retrieved")
    }
    allowed_urls = {
        layer["asset"]["url"] for layer in external.values()
        if isinstance(layer["asset"].get("url"), str) and layer["asset"]["url"]
    }
    seen = set()
    for layer in iter_layers(edited.get("layers")):
        lid = layer.get("id")
        if not isinstance(lid, str) or not lid or lid in seen:
            raise ValidationError("the edited DSL's layer ids must be non-empty, unique strings",
                                  model_feedback="编辑结果的 Layer id 必须是非空且唯一的字符串")
        seen.add(lid)
        asset = layer.get("asset")
        if not isinstance(asset, dict) or asset.get("source") not in ("user", "retrieved"):
            continue
        url = asset.get("url")
        if not isinstance(url, str) or not url or url not in allowed_urls:
            raise ValidationError(f"layer {lid} references an external image URL that is not from the input",
                                  model_feedback=f"图层 {lid} 引用了非输入来源的外部图片 URL")
        if lid not in external:
            raise ValidationError(f"external image layer {lid} must keep its original layer id (no renumbering)",
                                  model_feedback=f"外部图片层 {lid} 必须保留原始 Layer id，不得重新编号")
        if layer.get("type") != external[lid].get("type"):
            raise ValidationError(f"external image layer {lid} must keep its original layer type",
                                  model_feedback=f"外部图片层 {lid} 必须保留原始 Layer type")


def _restore_assets_from_base(
    edited: dict, base: dict, logs: List[str], *, allow_redraw: bool = True,
) -> List[Dict[str, Any]]:
    """Asset policy for an anchored edit:
      - external images (source=user/retrieved): HARD-LOCK to base (deterministic
        restore by id). LLM never gets to swap pixels or invent URLs.
      - llm_svg: accept the LLM's new svg if any (so an instruction that
        changes a drawing's shape really changes it), but keep source=llm_svg /
        format=svg and the base prompt, so the LLM cannot turn the source into
        ``user`` to fake an input image. Without ``allow_redraw``
        (KIWIBEAT_ALLOW_LLM_SVG off) the base asset is restored instead, like
        an external image.
      - layers without an asset in base: leave whatever the LLM emitted alone
        (won't typically have an asset either).

    Returns ``[{"layer_id", "name", "action": "restored"}]`` of the base SVG
    layers (as ``svg_layer_ids`` reads them) whose redrawn drawing was put
    back (only without ``allow_redraw``).
    """
    base_by_id: Dict[str, dict] = {}
    base_layers: Dict[str, dict] = {}
    for layer in iter_layers(base.get("layers")):
        lid = layer.get("id")
        asset = layer.get("asset")
        if lid and isinstance(asset, dict):
            base_by_id[lid] = asset
            base_layers.setdefault(lid, layer)

    restored: List[str] = []
    redrawn: List[str] = []
    svg_kept: List[Dict[str, Any]] = []
    for layer in iter_layers(edited.get("layers")):
        lid = layer.get("id")
        if lid not in base_by_id:
            continue
        base_asset = base_by_id[lid]
        base_source = base_asset.get("source")

        if base_source in ("user", "retrieved"):
            # External images are hard-locked: an LLM change of url / source never counts.
            if layer.get("asset") != base_asset:
                restored.append(str(lid))
            layer["asset"] = copy.deepcopy(base_asset)
            continue

        if not allow_redraw and is_svg_layer(base_layers[lid]):
            # The model may animate a base SVG, never redraw it; an echo
            # that only re-quotes or re-spaces it is no redraw. Read as
            # svg_layer_ids does: a base without asset.source counts.
            new_key = svg_asset_key(layer.get("asset"))
            if new_key is not None and new_key != svg_asset_key(base_asset):
                svg_kept.append({"layer_id": lid, "name": layer.get("name"), "action": "restored"})
            layer["asset"] = copy.deepcopy(base_asset)
            continue

        if base_source == "llm_svg":
            ed_asset = layer.get("asset")
            new_svg = ed_asset.get("svg") if isinstance(ed_asset, dict) else None
            if not allow_redraw:
                layer["asset"] = copy.deepcopy(base_asset)
            elif isinstance(new_svg, str) and new_svg.strip() and new_svg != base_asset.get("svg"):
                # The new svg is taken; source/format/url/prompt stay locked to the base.
                layer["asset"] = {
                    "source": "llm_svg",
                    "format": "svg",
                    "url": "",
                    "svg": new_svg,
                    "prompt": base_asset.get("prompt", ""),
                }
                redrawn.append(str(lid))
            else:
                layer["asset"] = copy.deepcopy(base_asset)
            continue

        # Unknown source → fall back to base (safest).
        layer["asset"] = copy.deepcopy(base_asset)

    if restored:
        logs.append(f"  assets restored (external images are locked): {sorted(set(restored))}")
    if redrawn:
        logs.append(f"  assets redrawn (llm_svg): {sorted(set(redrawn))}")
    return svg_kept


def _revert_drawn_base_layers(edited: dict, base: dict) -> List[Dict[str, Any]]:
    """A base layer that was not SVG but comes back as one (same id) is put
    back to its base version as a whole: the model wrote its size,
    anchor, transforms and timing for the drawing, not for that layer. Only
    its children and ``parent`` stay the model's. Returns ``action="reverted"`` rows."""
    base_by_id = {layer["id"]: layer for layer in iter_layers(base.get("layers")) if isinstance(layer.get("id"), str)}
    rows: List[Dict[str, Any]] = []
    for layer in iter_layers(edited.get("layers")):
        lid = layer.get("id")
        if not isinstance(lid, str) or lid not in base_by_id:
            continue
        base_layer = base_by_id[lid]
        if is_svg_layer(base_layer) or not is_svg_layer(layer):
            continue
        kept = {key: layer[key] for key in ("parent", "children") if key in layer}
        layer.clear()
        for key, value in base_layer.items():
            if key in ("parent", "children"):
                if key in kept:
                    layer[key] = kept.pop(key)
            else:
                layer[key] = copy.deepcopy(value)
        layer.update(kept)
        rows.append({"layer_id": lid, "name": layer.get("name"), "action": "reverted"})
    return rows


def _initial_xy(layer: dict) -> Optional[tuple]:
    """Initial x/y of the layer's position (static value or first keyframe)."""
    prop = layer.get("position")
    if not isinstance(prop, dict):
        return None
    curves = prop.get("animation")
    point = (curves[0].get("start") if prop.get("a") and isinstance(curves, list) and curves
             and isinstance(curves[0], dict) else prop.get("value"))
    if (isinstance(point, list) and len(point) >= 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in point[:2])):
        return float(point[0]), float(point[1])
    return None


def _layer_places(dsl: dict) -> Dict[str, tuple]:
    """id -> (transform parent id or None, initial x/y or None) of every layer
    (a ``parent`` naming a layer wins over the nesting)."""
    places: Dict[str, tuple] = {}

    def visit(layers: Any, parent_id: Optional[str]) -> None:
        for layer in layers if isinstance(layers, list) else []:
            if not isinstance(layer, dict):
                continue
            lid = layer.get("id")
            if isinstance(lid, str) and lid not in places:
                explicit = layer.get("parent")
                places[lid] = (explicit if isinstance(explicit, str) else parent_id, _initial_xy(layer))
            visit(layer.get("children"), lid if isinstance(lid, str) else parent_id)

    visit(dsl.get("layers"), None)
    return places


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fit_duration(root: dict, duration: Any) -> bool:
    """Clip a reinserted subtree to ``[0, duration]`` in place: ``time_range``
    ends and animation segments after the end are cut; a property whose
    segments all start after the end holds its first value. False (the
    subtree may be half-changed) when it cannot be cut cleanly: a layer
    starting at or after the end, a segment across the end, unreadable times."""
    if not _number(duration) or duration <= 0:
        return True
    eps = 1e-6
    for layer in iter_layers([root]):
        time_range = layer.get("time_range")
        if isinstance(time_range, list) and len(time_range) == 2 and all(_number(v) for v in time_range):
            if time_range[0] >= duration - eps:
                return False
            if time_range[1] > duration + eps:
                layer["time_range"] = [time_range[0], duration]
        for name in ("position", "rotation", "scale", "anchor", "opacity"):
            prop = layer.get(name)
            curves = prop.get("animation") if isinstance(prop, dict) and prop.get("a") is True else None
            if not isinstance(curves, list) or not curves:
                continue
            kept = []
            for curve in curves:
                times = curve.get("t") if isinstance(curve, dict) else None
                if not (isinstance(times, list) and len(times) == 2 and all(_number(v) for v in times)):
                    return False
                if times[1] <= duration + eps:
                    kept.append(curve)
                elif times[0] < duration - eps:
                    return False            # a segment across the new end
            if len(kept) == len(curves):
                continue
            if kept:
                prop["animation"] = kept
                continue
            first = curves[0].get("start")
            if name == "opacity" and isinstance(first, list) and len(first) == 1:
                first = first[0]
            layer[name] = {"a": False, "value": first}
    return True


def _reinsert_swapped_base_svgs(edited: dict, base: dict, drop_warnings: List[dict],
                                places: Optional[Dict[str, tuple]] = None) -> List[Dict[str, Any]]:
    """The model swapped a base SVG layer for a new drawing that was removed:
    the base layer goes back at its base place.

    A swap is a removed (or grouped) new drawing that had the base
    layer's transform parent and started within its footprint (|dx| <= its
    width, |dy| <= its height from its initial position; ``places`` from
    ``_layer_places`` before the guard ran). A base SVG layer deleted
    otherwise stays deleted (a legitimate delete, even beside an unrelated
    new drawing), and one present under another id or as a copy
    (``svg_asset_key``) is not missing. The copy never gets ``"parent":
    None`` at the root. It is not put back, and reported so, when its
    base group is gone from the edit (``parent_missing``) or it cannot
    be clipped to the edited ``meta.duration`` (``duration``).
    Returns ``action="reinserted"`` / ``"not_reinserted"`` (+ ``reason``) rows.
    """
    places = places or {}
    drawings = [places[row["layer_id"]] for warning in drop_warnings if warning.get("code") == "svg_layers_removed"
                for row in warning.get("layers") or []
                if row.get("action") in ("removed", "grouped") and row.get("layer_id") in places]
    if not drawings:
        return []
    present_ids = {layer.get("id") for layer in iter_layers(edited.get("layers")) if isinstance(layer.get("id"), str)}
    present_svgs = {key for key in (svg_asset_key(layer.get("asset")) for layer in iter_layers(edited.get("layers"))
                                    if is_svg_layer(layer)) if key is not None}
    by_id = {layer["id"]: layer for layer in iter_layers(edited.get("layers")) if isinstance(layer.get("id"), str)}
    base_places = _layer_places(base)
    duration = (edited.get("meta") or {}).get("duration") if isinstance(edited.get("meta"), dict) else None
    rows: List[Dict[str, Any]] = []

    def swapped(layer: dict) -> bool:
        parent, start = base_places.get(layer["id"], (None, None))
        width, height = layer.get("width"), layer.get("height")
        if start is None or not (_number(width) and _number(height)):
            return False
        return any(place[0] == parent and place[1] is not None
                   and abs(place[1][0] - start[0]) <= width and abs(place[1][1] - start[1]) <= height
                   for place in drawings)

    def strip_present(layer: dict) -> dict:
        children = [strip_present(child) for child in layer.get("children") or []
                    if isinstance(child, dict) and child.get("id") not in present_ids]
        if "children" in layer:
            layer["children"] = children
        return layer

    def visit(layers: Any, parent_id: Any) -> None:
        for index, layer in enumerate(layers if isinstance(layers, list) else []):
            if not isinstance(layer, dict):
                continue
            lid = layer.get("id")
            key = svg_asset_key(layer.get("asset"))
            missing = (is_svg_layer(layer) and isinstance(lid, str) and lid not in present_ids
                       and (key is None or key not in present_svgs))
            if not missing:
                visit(layer.get("children"), lid)
                continue
            if not swapped(layer):
                continue
            holder = by_id.get(parent_id) if isinstance(parent_id, str) else None
            if isinstance(parent_id, str) and holder is None:
                rows.append({"layer_id": lid, "name": layer.get("name"), "action": "not_reinserted",
                             "reason": "parent_missing"})
                continue
            copy_ = strip_present(copy.deepcopy(layer))
            if not _fit_duration(copy_, duration):
                rows.append({"layer_id": lid, "name": layer.get("name"), "action": "not_reinserted",
                             "reason": "duration"})
                continue
            if holder is not None:
                copy_["parent"] = parent_id
            else:
                copy_.pop("parent", None)
            siblings = holder.setdefault("children", []) if holder is not None else edited.setdefault("layers", [])
            siblings.insert(min(index, len(siblings)), copy_)
            for inserted in iter_layers([copy_]):
                if isinstance(inserted.get("id"), str):
                    present_ids.add(inserted["id"])
                    by_id[inserted["id"]] = inserted
            rows.append({"layer_id": lid, "name": layer.get("name"), "action": "reinserted"})

    visit(base.get("layers"), None)
    return rows


def _layer_sig(layer: Dict[str, Any]) -> Dict[str, Any]:
    """Layer fields excluding ``children`` (so a parent isn't flagged 'changed'
    merely because a descendant changed)."""
    return {k: v for k, v in layer.items() if k != "children"}


def _log_edit_diff(base: dict, edited: dict, logs: List[str]) -> None:
    """Informational only: record which layers/meta fields changed."""
    base_map = {l.get("id"): _layer_sig(l) for l in iter_layers(base.get("layers")) if l.get("id")}
    edited_map = {l.get("id"): _layer_sig(l) for l in iter_layers(edited.get("layers")) if l.get("id")}
    base_ids, edited_ids = set(base_map), set(edited_map)
    added = sorted(edited_ids - base_ids)
    removed = sorted(base_ids - edited_ids)
    changed = sorted(i for i in (base_ids & edited_ids) if base_map[i] != edited_map[i])

    base_meta, edited_meta = base.get("meta") or {}, edited.get("meta") or {}
    meta_changed = sorted(
        k for k in set(base_meta) | set(edited_meta) if base_meta.get(k) != edited_meta.get(k)
    )
    logs.append(
        f"  edit diff: changed layers={changed or 'none'}, added={added or 'none'}, "
        f"removed={removed or 'none'}, changed meta fields={meta_changed or 'none'}"
    )


def _input_to_dict(inp: AgentInput, base: dict) -> dict:
    return {
        "text": inp.text,
        "edit_instruction": inp.edit_instruction,
        "parent_run_id": inp.parent_run_id,
        "regenerate": inp.regenerate,
        "canvas_size": list(inp.canvas_size) if inp.canvas_size else None,
        "canvas_size_explicit": inp.canvas_size_explicit,
        "output_format": inp.output_format.value,
        "base_dsl": base,
    }


def _log_user_intent(inp: AgentInput, logs: List[str]) -> None:
    base_name = ""
    if isinstance(inp.base_dsl, dict):
        base_name = (inp.base_dsl.get("meta") or {}).get("name", "")
    elif isinstance(inp.base_dsl, str):
        base_name = f"<URL: {inp.base_dsl[:80]}>"
    if base_name:
        logs.append(f"base animation: {base_name}")
    if inp.parent_run_id:
        logs.append(f"parent run: {inp.parent_run_id}")
    if inp.edit_instruction:
        logs.append(f"edit instruction: {inp.edit_instruction}")
    if inp.regenerate:
        logs.append("mode: redo (regenerate)")
