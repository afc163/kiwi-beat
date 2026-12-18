"""Targeted layer editing: edit only the named layers, hard-lock the rest.

Flow:
  1. resolve base (deep copy), verify layer ids are globally unique
  2. apply GLOBAL overrides in code → base' (canvas / fps / loop; duration change
     proportionally retimes all layers — no clipping, no LLM)
  3. resolve target ids (id first, then name → all matches)
  4. if there is an edit_instruction → LLM edits, then we SPLICE only the target
     layers' whitelisted fields back onto base' (non-target layers stay byte-for-byte
     == base'); else (replacement / global only) → skip the LLM entirely
  5. apply structured image replacements, validate, round-trip, persist + version chain

The non-target hard-lock is structural (splice from base'), not prompt-based.
"""
from __future__ import annotations

import copy
import logging
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ..deadline import request_budget
from ..core.bridge_compat import apply_bridge_compat
from ..core.errors import EditError, LLMSchemaError, ValidationError
from ..core.io_utils import make_run_dir, write_json, write_text
from ..observability import PipelineLog, llm_call_metadata, log_event, logged_stage
from ..core.response_warnings import particle_edit_ignored_warning
from ..core.types import AgentInput, AgentOutput, PipelineName
from ..core.validators.animation_schema import (
    anchor_motion_warnings,
    bridge_value_jumps,
    normalize_animation_schema,
    validate_animation_schema,
)
from ..core.validators.image_assets import validate_image_assets
from ..core.validators.llm_svg_guard import check_text_sizes, is_svg_layer, svg_asset_key, text_sizes
from ..core.validators.particle_edit_guard import (
    ParticleEditGuard,
    has_particle_layers,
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
    add_svg_namespaces, finalize_text_blocks, report_svg_assets_restored, separate_z_ties,
    without_layer_asset_sources, write_output_artifacts,
)

logger = logging.getLogger(__name__)

# Fields the LLM may change on a TARGET layer. id/parent/children/type are never
# copied (topology + identity locked); duration/fps/loop/canvas locked globally.
# ``name`` is editable: once a target's meaning changed (its description did),
# its name may follow (non-target layers are spliced unchanged, ids stay stable).
_EDITABLE_FIELDS = (
    "name",
    "position", "rotation", "scale", "anchor", "opacity",
    "time_range", "width", "height", "description",
)
# Flat text fields (the LLM emits these directly on text layers). Anything else
# on an edited layer (e.g. a stray ``line_height``) is not copied, i.e. ignored.
_TEXT_FIELDS = (
    "content", "font", "size", "color", "align", "letter_spacing", "text",
)
_ANIM_PROPS = ("position", "rotation", "scale", "anchor", "opacity")
_EPS = 1e-6
# Name suffix of a layer whose image was replaced (replacement_assets). Names
# written by earlier versions carry the legacy suffix; both are recognised.
_REPLACED_SUFFIX = "·replaced"
_LEGACY_REPLACED_SUFFIX = "·已换图"


@dataclass
class EditLayersContext:
    """Request-level data the per-response steps read (built in ``run()``):
    base' and the resolved targets.

    ``deps`` serves ``config``, ``converter``, ``image_resources`` and
    ``debug``; the per-response functions never touch ``deps.llm`` or
    ``deps.prompts``.
    """

    inp: AgentInput
    deps: PipelineDeps
    logs: List[str]
    # deps.run_id or "edit_layers".
    run_id: str
    run_dir: Optional[Path]
    pipeline: str
    # The stripped edit_instruction ("" when none).
    instruction: str
    base_prime: dict
    target_ids: Set[str]
    duration: float
    # None for a particle-free base.
    particle_guard: Optional[ParticleEditGuard]
    # KIWIBEAT_ALLOW_LLM_SVG.
    allow_svg: bool
    # Particle wrapper ids (empty for a particle-free base).
    wrapper_ids: Set[str]
    eff_canvas: Tuple[int, int]
    # Pixel sizes of the replacement images, measured beforehand (``kiwibeat
    # prepare``): {layer id: (width, height), or None when the image could not
    # be read}. None (``run()``): each size is read from its URL when applied.
    replacement_sizes: Optional[Dict[str, Optional[Tuple[int, int]]]] = None


@dataclass
class EditLayersFinal:
    """What ``run()`` needs after ``finalize_accepted_dsl``."""

    lottie: Optional[dict]  # None: no converter, nothing compiled
    conversion_started: float


class EditLayersPipeline:
    """EDIT_LAYERS: change only the targeted layers; everything else == base'."""

    name = PipelineName.EDIT_LAYERS

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        budget = request_budget(deps.config, pipeline_started=time.monotonic())
        run_id = deps.run_id or "edit_layers"
        logs: List[str] = PipelineLog(logger, run_id, self.name.value)
        debug = deps.debug

        _log_user_intent(inp, logs)

        # 1.-3. base', the resolved targets (and their warnings)
        ctx, warnings = resolve_edit_scope(inp, deps, logs, run_id=run_id, pipeline=self.name.value)
        inp, base_prime, target_ids = ctx.inp, ctx.base_prime, ctx.target_ids
        instruction, duration, eff_canvas = ctx.instruction, ctx.duration, ctx.eff_canvas
        particle_guard = ctx.particle_guard

        run_dir = None
        if debug:
            label = instruction[:24] or (next(iter(target_ids), "") if target_ids else "edit_layers")
            run_dir = make_run_dir(deps.config.output_root, label=label or "edit_layers")
            write_json(run_dir / "input.json", _input_to_dict(inp, base_prime, sorted(target_ids)))
        run_dir = deps.configure_sse_debug(inp, run_dir)

        log_event(
            logger,
            "edit_scope_resolved",
            trace_id=run_id,
            pipeline=self.name.value,
            edit_instruction=instruction,
            target_ids=sorted(target_ids),
            duration=duration,
            canvas_size=list(eff_canvas),
            replacement_asset_urls=dict(inp.replacement_assets),
        )

        ctx.run_dir = run_dir
        prompt_text = ""
        if uses_model(ctx):
            result, prompt_text, wrapper_warnings = self._run_llm_edit(ctx, budget=budget)
            warnings += wrapper_warnings
        else:
            result = apply_code_only_edit(ctx)

        final = finalize_accepted_dsl(ctx, result)
        lottie, conversion_started = final.lottie, final.conversion_started

        with logged_stage(
            logger,
            trace_id=run_id,
            pipeline=self.name.value,
            stage="write_output_artifacts",
            output_format=inp.output_format.value,
        ):
            lottie_text, ge_text = write_output_artifacts(
                run_dir=run_dir, dsl=result, lottie=lottie, inp=inp, logs=logs,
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
            dsl=result,
            pipeline=self.name,
            logs=logs,
            output_format=inp.output_format,
            ge_json=ge_text,
            run_id=run_dir.name if run_dir else run_id,
            run_dir=run_dir,
            parent_run_id=inp.parent_run_id or "",
            prompt=prompt_text,
            warnings=warnings,
        )

    def _run_llm_edit(self, ctx: EditLayersContext, *, budget):
        deps, run_dir, logs = ctx.deps, ctx.run_dir, ctx.logs
        debug = deps.debug
        system_prompt, user_message = build_prompts(deps.prompts, ctx)
        prompt_text = "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + user_message
        if debug and run_dir:
            write_text(run_dir / "prompt.txt", prompt_text)

        max_attempts = 1 + max(0, deps.config.validation_retries)
        result: Optional[dict] = None
        last_error: Optional[Exception] = None
        for attempt in range(1, max_attempts + 1):
            now = time.monotonic()
            if not budget.admits(now):
                # Too little time left for a model call (kiwibeat/deadline.py):
                # an earlier attempt's error stays the result, else timeout.
                timeout_exc = budget.refuse_attempt(
                    now, logger=logger, trace_id=deps.run_id or "edit_layers", pipeline=self.name.value,
                    attempt=attempt, last_error=last_error,
                )
                logs.append(f"[attempt {attempt}/{max_attempts}] too little time left, no model call: {timeout_exc}")
                raise last_error if last_error is not None else timeout_exc
            logs.append(f"[attempt {attempt}/{max_attempts}] LLM targeted edit…")
            attempt_started = time.monotonic()
            log_event(
                logger,
                "llm_attempt_start",
                trace_id=deps.run_id or "edit_layers",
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
                logs.append(f"  LLM call failed: {type(exc).__name__}: {exc}")
                try:
                    if not getattr(exc, "stage", None):
                        setattr(exc, "stage", "llm_generate")
                except Exception:
                    pass
                log_event(
                    logger,
                    "llm_attempt_failed",
                    trace_id=deps.run_id or "edit_layers",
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
                trace_id=deps.run_id or "edit_layers",
                pipeline=self.name.value,
                stage="llm_generate",
                attempt=attempt,
                max_attempts=max_attempts,
                elapsed_ms=round((time.monotonic() - attempt_started) * 1000, 3),
                llm=llm_call_metadata(deps.llm),
            )
            edited = prepare_candidate(ctx, edited)

            if debug and run_dir:
                write_json(run_dir / f"dsl_attempt_{attempt}.json", edited)

            try:
                candidate, checked_warnings = validate_candidate(ctx, edited, attempt)
            except ValidationError as exc:
                last_error = exc
                logs.append(f"  validation failed: {exc}")
                if attempt < max_attempts:
                    continue
                raise
            result = candidate
            break

        assert result is not None
        return result, prompt_text, checked_warnings


def resolve_edit_scope(inp: AgentInput, deps: PipelineDeps, logs: List[str], *, run_id: str,
                       pipeline: str, meta_before: Optional[Dict[str, Any]] = None,
                       ) -> Tuple[EditLayersContext, List[dict]]:
    """Everything ``run()`` does before the model is asked (``kiwibeat
    prepare`` too): the base resolved and normalized, the global overrides
    applied (base'), the targets resolved. Returns ``(ctx, warnings)``:
    ``ctx.run_dir`` is None, ``warnings`` are the request's own
    (``particle_edit_ignored`` for Particle Layer targets). Raises
    ``EditError`` (and what ``resolve_base`` raises). ``meta_before``, when
    given, receives a copy of the normalized base's ``meta`` before the
    overrides."""
    # 1. base + uniqueness
    with logged_stage(
        logger, trace_id=run_id, pipeline=pipeline, stage="resolve_base",
    ):
        base = resolve_base(
            inp, deps.config, run_id=run_id, pipeline=pipeline,
        )
        _validate_unique_ids(base)
        # A particle base edits to DSL only (rejects explicit Lottie/GE).
        inp = particle_base_input(inp, base)
    with logged_stage(logger, trace_id=run_id, pipeline=pipeline, stage="image_resources"):
        prepare_edit_base(base, deps.image_resources, deps.config.max_base_dsl_chars, run_id=run_id)
    # Particle Layers and their wrappers are never edited; None for a
    # particle-free base, which then runs exactly as before.
    particle_guard = ParticleEditGuard(base) if has_particle_layers(base) else None
    protected_ids = particle_guard.protected_ids if particle_guard is not None else set()
    warnings: List[dict] = []

    # 2. global overrides → base' (in place on the deep copy)
    eff_canvas = effective_canvas(inp, base, logs)
    if meta_before is not None and isinstance(base.get("meta"), dict):
        meta_before.update(copy.deepcopy(base["meta"]))
    _apply_global_overrides(base, inp, eff_canvas, logs, skip_ids=protected_ids)
    base_prime = base

    # 3. resolve targets
    try:
        target_ids = _resolve_target_ids(base_prime, inp.target_layers)
    except EditError as exc:
        try:
            setattr(exc, "stage", "resolve_targets")
        except Exception:
            pass
        log_event(
            logger,
            "target_resolution_failed",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline,
            stage="resolve_targets",
            requested_targets=list(inp.target_layers),
            available_layer_count=sum(1 for _ in iter_layers(base_prime.get("layers"))),
            candidates=_target_candidates(base_prime, inp.target_layers),
            error_message=str(exc),
        )
        raise
    log_event(
        logger,
        "target_resolution_succeeded",
        trace_id=run_id,
        pipeline=pipeline,
        stage="resolve_targets",
        requested_targets=list(inp.target_layers),
        resolved_target_ids=sorted(target_ids),
    )
    had_targets = bool(target_ids)
    if particle_guard is not None:
        # A name can hit both a wrapper and its same-named particle: the
        # particle is dropped from the targets (its wrapper may stay, z only).
        particle_hits = sorted(target_ids & set(particle_guard.particles))
        if particle_hits:
            target_ids -= set(particle_hits)
            warnings += [particle_edit_ignored_warning(pid, stage="resolve_targets", reason="target_layers",
                                                       wrapper_id=particle_guard.wrapper_of.get(pid))
                         for pid in particle_hits]
            log_event(logger, "particle_targets_ignored", trace_id=run_id, pipeline=pipeline,
                      stage="resolve_targets", particle_ids=particle_hits,
                      remaining_target_ids=sorted(target_ids))
            logs.append(f"  Particle Layers are never edited, removed from the targets: {particle_hits}")
    _validate_replacement_keys(inp.replacement_assets, target_ids, protected_ids)

    instruction = (inp.edit_instruction or "").strip()
    # An instruction without targets would never reach the LLM and be ignored
    # silently: the caller must pick targets. (The code-only path of
    # meta_overrides / replacement_assets without an instruction stays allowed.)
    # Targets that were Particle Layers only (empty once removed) do count as
    # picked: no model call, base' is returned with a warning.
    if instruction and not had_targets:
        raise EditError(
            "a targeted edit has an edit_instruction but no target layers: pick the layers to change; "
            "for a global meta or image replacement change only, send it without the instruction"
        )
    inp = replace(inp, canvas_size=eff_canvas, canvas_size_explicit=True)
    ctx = edit_layers_context(inp, deps, base_prime, target_ids, logs, run_id=run_id, pipeline=pipeline,
                              particle_guard=particle_guard)
    return ctx, warnings


def edit_layers_context(inp: AgentInput, deps: PipelineDeps, base_prime: dict, target_ids: Set[str],
                        logs: List[str], *, run_id: str, pipeline: str,
                        particle_guard: Optional[ParticleEditGuard], run_dir: Optional[Path] = None,
                        replacement_sizes: Optional[Dict[str, Optional[Tuple[int, int]]]] = None,
                        ) -> EditLayersContext:
    """The per-request context on base' (``resolve_edit_scope``; ``kiwibeat
    check`` rebuilds it from ``base_dsl.json`` and the resolved targets).
    ``inp`` already carries the effective canvas."""
    return EditLayersContext(
        inp=inp, deps=deps, logs=logs, run_id=run_id, run_dir=run_dir, pipeline=pipeline,
        instruction=(inp.edit_instruction or "").strip(), base_prime=base_prime, target_ids=set(target_ids),
        duration=float(base_prime.get("meta", {}).get("duration") or 0.0),
        particle_guard=particle_guard, eff_canvas=tuple(inp.canvas_size),
        # Without KIWIBEAT_ALLOW_LLM_SVG an llm_svg target is never redrawn.
        allow_svg=bool(getattr(deps.config, "allow_llm_svg", False)),
        # A targeted particle wrapper keeps only the model's position z; the
        # rest comes from base' (which also keeps its timing out of the check).
        wrapper_ids=set(particle_guard.wrappers) if particle_guard is not None else set(),
        replacement_sizes=replacement_sizes,
    )


def uses_model(ctx: EditLayersContext) -> bool:
    """Whether the model is asked: an instruction and targets left to edit.
    Otherwise the edit is code only (``apply_code_only_edit``)."""
    return bool(ctx.instruction and ctx.target_ids)


def build_prompts(prompts, ctx: EditLayersContext) -> Tuple[str, str]:
    """``(system_prompt, user_message)`` sent to the model for an edit
    context (``run()`` and ``kiwibeat prepare``)."""
    return prompts.build(
        PipelineName.EDIT_LAYERS,
        base_dsl=ctx.base_prime,
        edit_instruction=ctx.instruction,
        target_ids=sorted(ctx.target_ids),
        canvas_size=ctx.eff_canvas,
        replacement_assets=ctx.inp.replacement_assets or None,
    )


def prepare_candidate(ctx: EditLayersContext, dsl: dict) -> dict:
    """Nothing runs between the model call and the validation here: returns
    ``dsl`` unchanged (the same three steps as the other pipelines)."""
    return dsl


def validate_candidate(ctx: EditLayersContext, edited: dict, attempt: int) -> Tuple[dict, List[dict]]:
    """Check one model response and splice its targets onto base' (opens the
    ``validate_dsl`` stage). Raises ``ValidationError``; returns
    ``(candidate, wrapper_warnings + svg_warnings)``."""
    inp, logs, run_id, base_prime = ctx.inp, ctx.logs, ctx.run_id, ctx.base_prime
    target_ids, duration, particle_guard = ctx.target_ids, ctx.duration, ctx.particle_guard
    allow_svg, wrapper_ids = ctx.allow_svg, ctx.wrapper_ids
    wrapper_warnings: List[dict] = []
    with logged_stage(
        logger,
        trace_id=run_id,
        pipeline=ctx.pipeline,
        stage="validate_dsl",
        attempt=attempt,
    ):
        _require_targets_present(edited, target_ids)
        _validate_target_asset_policy(edited, base_prime, target_ids, inp.replacement_assets)
        normalized = normalize_animation_schema(edited, layer_ids=target_ids)
        if normalized:
            logs.append(f"  animation curves normalized: {len(normalized)}")
        restored = restore_empty_positions(
            edited, base_dsl=base_prime, layer_ids=target_ids,
        )
        if restored:
            logs.append(f"  positions restored (no new position animation generated): {restored}")
        jumps = bridge_value_jumps(edited, layer_ids=target_ids)
        if jumps:
            log_event(logger, "animation_jumps_bridged", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, changes=jumps)
            logs.append(f"  instant animation resets turned into 1-frame transitions: {len(jumps)}")
        # An anchor animation is an error unless the base' layer had one.
        validate_animation_schema(edited, layer_ids=target_ids, anchor_base=base_prime)
        _validate_target_timing(edited, target_ids - wrapper_ids if wrapper_ids else target_ids, duration)
        # Only targets are spliced in: a layer the model adds never
        # reaches the result, so only redrawn llm_svg targets remain.
        svg_kept: List[Dict[str, Any]] = []
        candidate = _splice(base_prime, edited, target_ids, logs,
                            allow_svg_redraw=allow_svg, svg_kept=svg_kept)
        if particle_guard is not None:
            wrapper_warnings = particle_guard.restore_wrapper_targets(candidate, edited, target_ids)
            if wrapper_warnings:
                logs.append("  particle wrapper groups keep only their position z, the rest restored from base': "
                            f"{sorted(set(target_ids) & wrapper_ids)}")
        _splice_meta_name(candidate, edited, logs)
        _apply_replacement_assets(candidate, inp.replacement_assets, logs, **_replacement_kwargs(ctx))
        # The spliced result: the model's target fields on base' (time_range,
        # width and height are what the model can break here).
        validate_dsl_structure(candidate)
        add_svg_namespaces(candidate, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt)
        validate_svg_assets(without_layer_asset_sources(candidate, {"retrieved"}), allow_mixed=True)
        validate_image_assets(candidate)
        _validate_result_assets(candidate, base_prime, inp.replacement_assets)
        if not allow_svg:
            # A target text enlarged past the canvas long side
            # retries; base' text already that large and not
            # grown does not.
            check_text_sizes(candidate, base_text_sizes=text_sizes(base_prime))
    logs.append(f"  targeted edit checks passed ({len(target_ids)} layers changed)")
    # A replaced target's asset comes from replacement_assets anyway.
    svg_warnings = report_svg_assets_restored(
        [row for row in svg_kept if row["layer_id"] not in (inp.replacement_assets or ())], logs,
        trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt,
    )
    # Anchor animations the result kept from base' (design-bridge plays them static).
    return candidate, wrapper_warnings + svg_warnings + anchor_motion_warnings(candidate, stage="validate_dsl")


def apply_code_only_edit(ctx: EditLayersContext) -> dict:
    """The no-model branch: a deep copy of base' with the structured image
    replacements, checked in its own ``validate_dsl`` stage
    (``llm_skipped=True``). Returns the result DSL."""
    inp, logs, run_id = ctx.inp, ctx.logs, ctx.run_id
    base_prime, instruction = ctx.base_prime, ctx.instruction
    # No instruction → no LLM. Just global rebuild (+ structured replacement).
    if instruction:
        logs.append("targets are Particle Layers only → LLM skipped, base' returned")
    else:
        logs.append("no edit instruction → LLM skipped, code-only rebuild + image replacement")
    result = copy.deepcopy(base_prime)
    _apply_replacement_assets(result, inp.replacement_assets, logs, **_replacement_kwargs(ctx))
    # The final checks of the LLM path: SVG safety, image assets, user asset shape and anti-fabrication.
    with logged_stage(
        logger,
        trace_id=run_id,
        pipeline=ctx.pipeline,
        stage="validate_dsl",
        llm_skipped=True,
    ):
        # No model answer here: base' SVGs get the same namespace repair as in
        # the model path, so the stricter check below never rejects a base the
        # model path would accept.
        add_svg_namespaces(result, trace_id=run_id, pipeline=ctx.pipeline)
        validate_svg_assets(without_layer_asset_sources(result, {"retrieved"}), allow_mixed=True)
        validate_image_assets(result)
        _validate_result_assets(result, base_prime, inp.replacement_assets)
    return result


def finalize_accepted_dsl(ctx: EditLayersContext, result: dict) -> EditLayersFinal:
    """Common tail of both branches: tie separation, ``finalize_text_blocks``,
    then the compile and its log line. Works in place on ``result``."""
    deps, logs, run_id = ctx.deps, ctx.logs, ctx.run_id
    target_ids, particle_guard = ctx.target_ids, ctx.particle_guard
    # Tied sibling z get distinct values before the compile; only targets
    # may move (every other layer stays == base').
    separate_z_ties(result, deps, logs, trace_id=run_id, pipeline=ctx.pipeline,
                    locked_ids={layer.get("id") for layer in iter_layers(result.get("layers"))
                                if isinstance(layer.get("id"), str)} - target_ids)
    finalize_text_blocks(result, logs)

    # round-trip
    conversion_started = time.monotonic()
    if deps.converter is None:  # no converter: DSL only, nothing to compile
        # Last step (core/bridge_compat.py), after every check.
        apply_bridge_compat(result, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
        return EditLayersFinal(lottie=None, conversion_started=conversion_started)
    with logged_stage(
        logger, trace_id=run_id, pipeline=ctx.pipeline, stage="dsl_to_lottie",
    ):
        # A particle base compiles its ordinary layers only, as a check:
        # the output is DSL-only (Lottie/GE cannot carry the particles).
        comp, lottie = deps.converter.dsl_to_lottie(
            particle_free_projection(result)[0] if particle_guard is not None else result,
            image_asset_mode=deps.config.lottie_image_mode,
            alpha_bleed=deps.config.alpha_bleed,
        )
    logs.append(
        f"DSL → IR → Lottie ok (layers={len(lottie.get('layers', []))}, "
        f"w={lottie.get('w')}, h={lottie.get('h')})"
    )
    apply_bridge_compat(result, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    return EditLayersFinal(lottie=lottie, conversion_started=conversion_started)


# --------------------------------------------------------------------- helpers


def _validate_unique_ids(base: dict) -> None:
    ids = [l.get("id") for l in iter_layers(base.get("layers")) if l.get("id")]
    seen: Set[str] = set()
    dups: Set[str] = set()
    for x in ids:
        if x in seen:
            dups.add(x)
        seen.add(x)
    if dups:
        raise EditError(f"duplicate layer ids in the base DSL: {sorted(dups)}; a targeted edit needs unique ids")


def _apply_global_overrides(
    base: dict, inp: AgentInput, eff_canvas, logs: List[str], *, skip_ids: Set[str] = frozenset(),
) -> None:
    """Deterministically apply canvas / fps / loop / duration to base (in place).
    duration change proportionally retimes every layer so nothing gets clipped,
    except ``skip_ids`` (Particle Layers and their wrappers stay as in base)."""
    meta = base.setdefault("meta", {})
    meta["width"], meta["height"] = int(eff_canvas[0]), int(eff_canvas[1])

    ov = inp.meta_overrides or {}
    if not isinstance(ov, dict):
        raise EditError("meta_overrides must be an object")
    unknown = set(ov) - {"duration", "fps", "loop"}
    if unknown:
        raise EditError(f"unknown meta_overrides fields: {sorted(unknown)}; allowed: duration/fps/loop")

    if "fps" in ov:
        fps = ov["fps"]
        if not isinstance(fps, (int, float)) or isinstance(fps, bool) or fps <= 0:
            raise EditError("meta_overrides.fps must be a positive number")
        meta["fps"] = int(fps)
    if "loop" in ov:
        if not isinstance(ov["loop"], bool):
            raise EditError("meta_overrides.loop must be a boolean")
        meta["loop"] = ov["loop"]
    if "duration" in ov:
        d_new = ov["duration"]
        if not isinstance(d_new, (int, float)) or isinstance(d_new, bool) or d_new <= 0:
            raise EditError("meta_overrides.duration must be a positive number")
        d_old = meta.get("duration")
        if not isinstance(d_old, (int, float)) or d_old <= 0:
            raise EditError("the base meta.duration is invalid (<= 0), so the layers cannot be retimed")
        meta["duration"] = float(d_new)
        f = float(d_new) / float(d_old)
        if abs(f - 1.0) > _EPS:
            _retime_all_layers(base, f, skip_ids=skip_ids)
            logs.append(f"  global retime: duration {d_old}→{d_new} (×{f:.4f})")
            if skip_ids:
                logs.append(f"  Particle Layers and their wrapper groups are not retimed: {sorted(skip_ids)}")


def _retime_all_layers(base: dict, f: float, *, skip_ids: Set[str] = frozenset()) -> None:
    for layer in iter_layers(base.get("layers")):
        if layer.get("id") in skip_ids:
            continue
        tr = layer.get("time_range")
        if isinstance(tr, list):
            layer["time_range"] = [round(v * f, 6) if isinstance(v, (int, float)) else v for v in tr]
        for prop in _ANIM_PROPS:
            p = layer.get(prop)
            if isinstance(p, dict) and p.get("a") and isinstance(p.get("animation"), list):
                for seg in p["animation"]:
                    t = seg.get("t")
                    if isinstance(t, list):
                        seg["t"] = [round(v * f, 6) if isinstance(v, (int, float)) else v for v in t]


def _resolve_target_ids(base: dict, target_layers: List[str]) -> Set[str]:
    """By id first, by name only when no id matches (every match is taken); a
    token that matches nothing raises ``EditError``."""
    if not target_layers:
        return set()
    resolved: Set[str] = set()
    for row in resolve_target_tokens(base, target_layers):
        resolved.update(row["ids"])
    if not resolved:
        raise EditError("target_layers resolved to no layer")
    return resolved


def resolve_target_tokens(base: dict, target_layers: List[str]) -> List[Dict[str, Any]]:
    """How each non-empty ``target_layers`` token resolves, in request order:
    ``{"requested", "matched_by": "id" | "name", "ids"}`` (the rule of
    ``_resolve_target_ids``); a token that matches nothing raises ``EditError``."""
    layers = list(iter_layers(base.get("layers")))
    ids = {l["id"] for l in layers if l.get("id")}
    rows: List[Dict[str, Any]] = []
    for raw in target_layers:
        token = str(raw).strip()
        if not token:
            continue
        if token in ids:
            rows.append({"requested": token, "matched_by": "id", "ids": [token]})
            continue
        name_hits = [l["id"] for l in layers if l.get("name") == token and l.get("id")]
        if name_hits:
            rows.append({"requested": token, "matched_by": "name", "ids": name_hits})
            continue
        raise EditError(f"target layer {token!r} is not in the base (neither an id nor a name)")
    return rows


def _target_candidates(
    base: dict,
    target_layers: List[str],
    *,
    limit: int = 20,
) -> List[Dict[str, str]]:
    """Return diagnostic-only near matches without changing resolution rules."""
    tokens = [str(item).strip().casefold() for item in target_layers if str(item).strip()]
    ranked: List[tuple[int, str, str, str]] = []
    for layer in iter_layers(base.get("layers")):
        layer_id = str(layer.get("id") or "")
        name = str(layer.get("name") or "")
        for token in tokens:
            for field_name, value in (("id", layer_id), ("name", name)):
                folded = value.casefold()
                if not folded:
                    continue
                if folded == token:
                    rank, reason = 0, f"casefold_{field_name}"
                elif folded.endswith(token) or token.endswith(folded):
                    rank, reason = 1, f"suffix_{field_name}"
                elif token in folded or folded in token:
                    rank, reason = 2, f"contains_{field_name}"
                else:
                    continue
                ranked.append((rank, layer_id, name, reason))
                break
    unique: List[Dict[str, str]] = []
    seen = set()
    for _, layer_id, name, reason in sorted(ranked):
        key = (layer_id, name)
        if key in seen:
            continue
        seen.add(key)
        unique.append({"id": layer_id, "name": name, "reason": reason})
        if len(unique) >= limit:
            break
    return unique


def _validate_replacement_keys(
    replacement_assets: Dict[str, str], target_ids: Set[str], protected_ids: Set[str] = frozenset(),
) -> None:
    if not replacement_assets:
        return
    particle_keys = sorted(k for k in replacement_assets if k in protected_ids)
    if particle_keys:
        raise EditError(f"replacement_assets cannot replace Particle Layers or their wrapper groups: {particle_keys}")
    bad = [k for k in replacement_assets if k not in target_ids]
    if bad:
        raise EditError(f"replacement_assets keys must be resolved target layer ids; invalid: {sorted(bad)}")
    for k, url in replacement_assets.items():
        if not isinstance(url, str) or not url.strip():
            raise EditError(f"replacement_assets[{k!r}] needs a non-empty url")


def _require_targets_present(edited: dict, target_ids: Set[str]) -> None:
    edited_ids = {l.get("id") for l in iter_layers(edited.get("layers"))}
    missing = sorted(t for t in target_ids if t not in edited_ids)
    if missing:
        raise ValidationError(f"the LLM output lacks the target layers {missing}",
                              model_feedback=f"LLM 输出缺少目标图层 {missing}")


def _validate_target_asset_policy(
    edited: dict, base_prime: dict, target_ids: Set[str], replacement_assets: Dict[str, str],
) -> None:
    """External-image targets must NOT be touched by the LLM (swap via replacement only);
    llm_svg targets must keep source=llm_svg."""
    base_by_id = {l["id"]: l for l in iter_layers(base_prime.get("layers")) if l.get("id")}
    edited_by_id = {l["id"]: l for l in iter_layers(edited.get("layers")) if l.get("id")}
    for lid in target_ids:
        if lid in replacement_assets:
            continue  # asset set structurally; LLM asset ignored
        base_layer = base_by_id.get(lid, {})
        ed = edited_by_id.get(lid)
        if ed is None:
            continue
        base_asset = base_layer.get("asset")
        ed_asset = ed.get("asset")
        base_source = base_asset.get("source") if isinstance(base_asset, dict) else None
        if base_source in ("user", "retrieved"):
            if ed_asset != base_asset:
                raise ValidationError(
                    f"target layer {lid} is an external image (source={base_source}); the model cannot change "
                    "its asset (images are replaced through replacement_assets)",
                    model_feedback=(f"目标图层 {lid} 是外部图片(source={base_source}),不能由模型改其 asset;"
                                    "换图请用 replacement_assets 提供 URL"),
                )
        elif base_source == "llm_svg":
            if isinstance(ed_asset, dict) and ed_asset.get("source") not in (None, "llm_svg"):
                raise ValidationError(
                    f"target layer {lid} is llm_svg; its source cannot become {ed_asset.get('source')!r} "
                    "(images are replaced through replacement_assets)",
                    model_feedback=(f"目标图层 {lid} 是 llm_svg,不能把 source 改成 {ed_asset.get('source')!r};"
                                    "换图请用 replacement_assets"),
                )


def _validate_target_timing(edited: dict, target_ids: Set[str], duration: float) -> None:
    if duration <= 0:
        return
    hi = duration + _EPS
    edited_by_id = {l["id"]: l for l in iter_layers(edited.get("layers")) if l.get("id")}
    for lid in target_ids:
        layer = edited_by_id.get(lid)
        if not layer:
            continue
        tr = layer.get("time_range")
        if isinstance(tr, list) and len(tr) >= 2:
            start, end = tr[0], tr[1]
            if isinstance(start, (int, float)) and (start < -_EPS or start > hi):
                raise ValidationError(f"target layer {lid}: time_range start {start} is outside [0,{duration}]",
                                      model_feedback=f"目标图层 {lid} 的 time_range 起点 {start} 超出 [0,{duration}]")
            # end<=0 means "to end" → allowed
            if isinstance(end, (int, float)) and end > hi:
                raise ValidationError(f"target layer {lid}: time_range end {end} is outside [0,{duration}]",
                                      model_feedback=f"目标图层 {lid} 的 time_range 终点 {end} 超出 [0,{duration}]")
        for prop in _ANIM_PROPS:
            p = layer.get(prop)
            if isinstance(p, dict) and p.get("a") and isinstance(p.get("animation"), list):
                for seg in p["animation"]:
                    t = seg.get("t")
                    if isinstance(t, list) and len(t) >= 2:
                        if any(isinstance(v, (int, float)) and (v < -_EPS or v > hi) for v in t):
                            raise ValidationError(
                                f"target layer {lid}: {prop} animation time {t} is outside [0,{duration}]",
                                model_feedback=f"目标图层 {lid} 的 {prop} 动画时间 {t} 超出 [0,{duration}]",
                            )


def _splice(base_prime: dict, edited: dict, target_ids: Set[str], logs: List[str], *,
            allow_svg_redraw: bool = True, svg_kept: Optional[List[Dict[str, Any]]] = None) -> dict:
    """Build result from base' deep copy; only target layers get whitelist fields
    (and llm_svg asset) copied from edited. Everything else stays == base'.

    Without ``allow_svg_redraw`` an llm_svg target keeps its base' asset; the
    targets whose svg the model redrew are appended to ``svg_kept``."""
    result = copy.deepcopy(base_prime)
    edited_by_id = {l["id"]: l for l in iter_layers(edited.get("layers")) if l.get("id")}
    changed: List[str] = []
    for layer in iter_layers(result.get("layers")):
        lid = layer.get("id")
        if lid not in target_ids:
            continue
        ed = edited_by_id.get(lid)
        if ed is None:
            continue
        for field_name in _EDITABLE_FIELDS:
            if field_name in ed:
                layer[field_name] = copy.deepcopy(ed[field_name])
        if layer.get("type") == "text":
            for field_name in _TEXT_FIELDS:
                if field_name in ed:
                    layer[field_name] = copy.deepcopy(ed[field_name])
        if allow_svg_redraw:
            _splice_asset(layer, ed)
        elif _redraws_svg(layer, ed) and svg_kept is not None:
            svg_kept.append({"layer_id": lid, "name": layer.get("name"), "action": "restored"})
        changed.append(str(lid))
    if changed:
        logs.append(f"  splice: target layers {sorted(changed)} copied in (all other layers == base')")
    return result


def _splice_asset(layer: dict, ed: dict) -> None:
    """Asset for a target layer (replacement handled separately, afterwards):
    llm_svg → take edited svg (keep source/format); user/retrieved → keep base'."""
    base_asset = layer.get("asset")
    if not isinstance(base_asset, dict):
        return
    if base_asset.get("source") == "llm_svg":
        ed_asset = ed.get("asset")
        if isinstance(ed_asset, dict) and ed_asset.get("svg"):
            layer["asset"] = {
                "source": "llm_svg",
                "format": "svg",
                "url": "",
                "svg": ed_asset["svg"],
                "prompt": ed_asset.get("prompt") or base_asset.get("prompt", ""),
            }
    # user/retrieved without replacement: keep base' asset (do nothing)


def _redraws_svg(layer: dict, ed: dict) -> bool:
    """The model gave an SVG target a different drawing than base' has.

    SVG as ``svg_layer_ids`` reads it: a base' layer without
    ``asset.source`` counts; caller/retrieved images never do. An echo that
    only re-quotes or re-spaces the base svg is no redraw."""
    base_asset = layer.get("asset")
    if (not isinstance(base_asset, dict) or not is_svg_layer(layer)
            or base_asset.get("source") in ("user", "retrieved")):
        return False
    new_key = svg_asset_key(ed.get("asset"))
    return new_key is not None and new_key != svg_asset_key(base_asset)


def _splice_meta_name(result: dict, edited: dict, logs: List[str]) -> None:
    """Take the LLM's meta.name when it changed it (duration/fps/loop/canvas stay
    locked in code). An empty, non-string or unchanged name keeps the base name."""
    ed_meta = edited.get("meta")
    if not isinstance(ed_meta, dict):
        return
    new_name = ed_meta.get("name")
    if not isinstance(new_name, str):
        return
    new_name = new_name.strip()
    if not new_name:
        return
    meta = result.setdefault("meta", {})
    old_name = meta.get("name")
    if new_name == old_name:
        return
    meta["name"] = new_name
    logs.append(f"  meta.name updated: {old_name!r} → {new_name!r}")


def _file_url_kwargs(config) -> Dict[str, Any]:
    """``allow_file_urls=False`` only when the config turns file URLs off, so
    the reader's call shape is unchanged otherwise."""
    return {} if getattr(config, "allow_file_urls", True) else {"allow_file_urls": False}


def _replacement_kwargs(ctx: EditLayersContext) -> Dict[str, Any]:
    """``_apply_replacement_assets`` options of ``ctx``: the file URL setting,
    and the measured sizes only when there are some (``run()`` keeps the
    reader's call shape)."""
    kwargs = _file_url_kwargs(ctx.deps.config)
    if ctx.replacement_sizes is not None:
        kwargs["image_sizes"] = ctx.replacement_sizes
    return kwargs


def _apply_replacement_assets(
    result: dict, replacement_assets: Dict[str, str], logs: List[str], *, allow_file_urls: bool = True,
    image_sizes: Optional[Dict[str, Optional[Tuple[int, int]]]] = None,
) -> None:
    """Put each replacement image on its layer (in place). ``image_sizes``:
    pixel sizes measured beforehand by layer id (None: not readable then);
    without an entry the size is read from the URL."""
    if not replacement_assets:
        return
    applied: List[str] = []
    for layer in iter_layers(result.get("layers")):
        lid = layer.get("id")
        if lid not in replacement_assets:
            continue
        new_url = replacement_assets[lid]
        layer["asset"] = {
            "source": "user",
            "url": new_url,
            "format": "",
            "prompt": "",
        }
        # Read the new image's pixel size and align layer width/height/anchor
        # with it. Otherwise Lottie crops the image to asset w/h (cutting what
        # sticks out of the old layer box) and GE stretches the sprite to the
        # layer w/h (a squashed image).
        new_w = new_h = None
        if image_sizes is not None and lid in image_sizes:
            measured = image_sizes[lid]
            if measured:
                new_w, new_h = int(measured[0]), int(measured[1])
            else:
                logs.append(f"  image replacement {lid}: the new image could not be read when its size was "
                            "measured; layer size kept (the image may be cropped or squashed)")
        else:
            try:
                from ..core.image_meta import fetch_image_size
                new_w, new_h = fetch_image_size(
                    new_url, **({} if allow_file_urls else {"allow_file_urls": False}))
            except Exception as exc:
                logs.append(f"  image replacement {lid}: cannot read the new image size ({exc}); layer size kept "
                            "(the image may be cropped or squashed)")
        if new_w and new_h:
            old_w = int(layer.get("width") or 0)
            old_h = int(layer.get("height") or 0)
            layer["asset"]["width"] = new_w
            layer["asset"]["height"] = new_h
            if old_w > 0 and old_h > 0 and (new_w != old_w or new_h != old_h):
                _scale_anchor(layer, new_w / old_w, new_h / old_h)
            layer["width"] = new_w
            layer["height"] = new_h

        # The name shows at once (in a layer list, in later edits) that this
        # layer's image was replaced.
        old_name = layer.get("name") or lid
        if _REPLACED_SUFFIX not in old_name and _LEGACY_REPLACED_SUFFIX not in old_name:
            layer["name"] = f"{old_name}{_REPLACED_SUFFIX}"
        desc = layer.get("description")
        if not isinstance(desc, dict):
            desc = {"self": "", "composite": ""}
            layer["description"] = desc
        desc["self"] = "image replaced by the user"

        applied.append(str(lid))
    if applied:
        logs.append(f"  image replacement: layers {sorted(applied)} now use the given URLs")


def _scale_anchor(layer: dict, sx: float, sy: float) -> None:
    """Scale ``layer.anchor`` by (sx, sy), static or animated; z unchanged."""
    a = layer.get("anchor")
    if not isinstance(a, dict):
        return

    def _scale(v):
        if not isinstance(v, list) or len(v) < 2:
            return v
        z = v[2] if len(v) > 2 else 0
        return [round(float(v[0]) * sx, 3), round(float(v[1]) * sy, 3), z]

    if not a.get("a"):
        a["value"] = _scale(a.get("value") or [0, 0, 0])
    else:
        for curve in (a.get("animation") or []):
            for k in ("start", "end"):
                if curve.get(k) is not None:
                    curve[k] = _scale(curve[k])


def _validate_result_assets(result: dict, base_prime: dict, replacement_assets: Dict[str, str]) -> None:
    """Anti-fabrication + shape: every source=user url must come from base or replacement,
    and user assets must have url / no svg / empty format."""
    allowed: Set[str] = set(replacement_assets.values())
    for layer in iter_layers(base_prime.get("layers")):
        a = layer.get("asset")
        if isinstance(a, dict) and a.get("source") == "user" and a.get("url"):
            allowed.add(a["url"])
    for layer in iter_layers(result.get("layers")):
        a = layer.get("asset")
        if not isinstance(a, dict) or a.get("source") != "user":
            continue
        url = a.get("url")
        if not isinstance(url, str) or not url:
            raise ValidationError(f"layer {layer.get('id')}: its source=user asset has no url",
                                  model_feedback=f"图层 {layer.get('id')} 的 source=user asset 缺少 url")
        if a.get("svg"):
            raise ValidationError(f"layer {layer.get('id')}: its source=user asset must not hold svg",
                                  model_feedback=f"图层 {layer.get('id')} 的 source=user asset 不应含 svg")
        if a.get("format"):
            raise ValidationError(f"layer {layer.get('id')}: the format of its source=user asset must be empty",
                                  model_feedback=f"图层 {layer.get('id')} 的 source=user asset 的 format 应为空")
        if url not in allowed:
            raise ValidationError(
                f"layer {layer.get('id')} has a url that is not from the input (likely fabricated): {url}",
                model_feedback=f"图层 {layer.get('id')} 出现非输入来源的 url(疑似伪造): {url}",
            )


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
    if inp.target_layers:
        logs.append(f"target layers: {inp.target_layers}")
    if inp.replacement_assets:
        logs.append(f"image replacements: {list(inp.replacement_assets.keys())}")
    if inp.meta_overrides:
        logs.append(f"global overrides: {inp.meta_overrides}")


def _input_to_dict(inp: AgentInput, base_prime: dict, target_ids: List[str]) -> dict:
    return {
        "edit_instruction": inp.edit_instruction,
        "target_layers": list(inp.target_layers),
        "resolved_target_ids": target_ids,
        "replacement_assets": dict(inp.replacement_assets),
        "meta_overrides": inp.meta_overrides,
        "parent_run_id": inp.parent_run_id,
        "canvas_size": list(inp.canvas_size) if inp.canvas_size else None,
        "output_format": inp.output_format.value,
        "base_dsl": base_prime,
    }
