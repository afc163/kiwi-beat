"""Particle-enhanced layered generation with DSL-only output."""

from __future__ import annotations

import copy
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from ..deadline import request_budget
from ..core.bridge_compat import apply_bridge_compat
from ..core.errors import LLMSchemaError, RenderError, ValidationError, model_feedback_text, particle_contract_error
from ..core.io_utils import make_run_dir, write_json, write_text
from ..observability import PipelineLog, llm_call_metadata, log_event, logged_stage
from ..core.particle_contract import (
    check_particle_structure,
    is_clampable_particle_error,
    normalize_particle_effects,
    ordinary_projection,
    unsupported_particle_intents,
    validate_and_restore_particle_dsl,
)
from ..core.response_warnings import (
    PARTICLE_STAGE, layer_order_warning, layer_positions_corrected_warning, layout_overlap_warning,
    particle_audit_warnings, unsupported_intent_warning,
)
from ..core.types import AgentInput, AgentOutput, LayerSplitResult, OutputFormat, PipelineName
from ..core.validators.animation_schema import bridge_value_jumps, normalize_animation_schema, validate_animation_schema
from ..core.validators.image_assets import validate_image_assets
from ..core.validators.layer_rotation import apply_rotations, clamp_rotated_layers
from ..core.validators.layout_overlap import (
    LayoutOverlapError, check_layout_overlap, layout_overlap_feedback, needs_check,
)
from ..core.validators.position_recovery import restore_empty_positions
from ..core.validators.source_layer_order import (
    LayerOrderError, bound_source_rows, dissolve_static_groups, restore_source_group_order,
    restore_source_layer_order, separate_text_ref_ids, validate_source_layer_order,
)
from ..core.validators.structure import validate_dsl_structure
from ..core.validators.svg_assets import validate_svg_assets
from ..core.validators.text_layers import missing_text_layer_feedback, missing_text_layer_ids, validate_text_layers
from ..core.validators.user_assets import (
    MAX_FEEDBACK_INDICES, dropped_layer_feedback, dropped_layer_indices, input_layer_coverage,
    validate_user_assets,
)
from ..core.validators.z_order import keep_free_layer_slots, layer_z_snapshot
from ..prompts import retry_text
from .base import PipelineDeps
from .postprocessing import (
    add_svg_namespaces, convert_text_pivots, count_tied_layers, drop_model_svg_layers, finalize_generated_dsl,
    finalize_text_blocks, observe_layer_order, recheck_overlap_warnings, repair_layout_offsets, separate_z_ties,
)
from .with_layer_urls import WithLayerUrlsPipeline, _input_to_dict, _needs_restructuring

logger = logging.getLogger(__name__)


def _ordinary_view(dsl: dict) -> dict:
    """Ordinary roots of *dsl*, sharing its nodes: rewrites reach the returned DSL.

    Particle Layers keep their separate, reduced schema and are left out.
    """
    return {
        "meta": dsl["meta"],
        "layers": [layer for layer in dsl["layers"] if layer.get("type") != "particle"],
    }


def _as_validation_error(exc: Exception) -> ValidationError:
    """A plain ``ValidationError`` with ``exc``'s message, keeping its declared
    ``particle_contract`` and ``model_feedback`` (a wrapped ``ValueError`` may carry them)."""
    error = ValidationError(str(exc), model_feedback=getattr(exc, "model_feedback", None))
    flag = getattr(exc, "particle_contract", None)
    if flag is not None:
        error.particle_contract = flag
    return error


def _correction_feedback(exc: Exception) -> dict:
    if isinstance(exc, LLMSchemaError):
        return {"code": "invalid_json", "message": retry_text.PARTICLE_INVALID_JSON_MESSAGE}
    feedback = {
        "code": "dsl_validation_failed",
        "message": model_feedback_text(exc)[:1500],
        **getattr(exc, "particle_diagnostic", {}),
    }
    if len(json.dumps(feedback, ensure_ascii=False)) > 4000:
        feedback = {"code": feedback["code"], "message": feedback["message"], "details_omitted": True}
    dropped = dropped_layer_indices(exc)
    if dropped:
        # Indices into the prompt's [idx] user-layer list; rendered as prose
        # by _correction_message, kept here for the debug/log diagnostic.
        feedback["missing_layer_count"] = len(dropped)
        feedback["missing_layer_indices"] = dropped
        missing_texts = getattr(exc, "missing_text_ids", None)
        if missing_texts:
            # Dropped caller texts, counted on the same answer.
            feedback["missing_text_layer_ids"] = list(missing_texts)
            feedback["text_layer_count"] = getattr(exc, "text_layer_count", len(missing_texts))
    overlap = layout_overlap_feedback(exc)
    if overlap:
        # Prose like the dropped-layer hint; the JSON keeps only the short message.
        feedback["layout_overlap_feedback"] = overlap
    return feedback


def _correction_message(original: str, feedback: dict) -> str:
    # Serialize diagnostics as data, never append the rejected model output.
    dropped = feedback.get("missing_layer_indices")
    overlap = feedback.get("layout_overlap_feedback")
    data = json.dumps({k: v for k, v in feedback.items()
                       if k not in ("missing_layer_count", "missing_layer_indices", "layout_overlap_feedback",
                                    "missing_text_layer_ids", "text_layer_count")},
                      ensure_ascii=False)
    message = original + retry_text.PARTICLE_RETRY_HEADER + data
    if dropped:
        message += "\n" + dropped_layer_feedback(dropped) + missing_text_layer_feedback(
            feedback.get("missing_text_layer_ids") or [], feedback.get("text_layer_count") or 0)
    if overlap:
        message += "\n" + overlap
    return message


@dataclass
class ParticleContext:
    """Request-level data the per-response steps read (built in ``run()``).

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
    layer_metas: List[LayerSplitResult]
    # Normalized request particle_effects.
    particle_effects: List[dict]
    # The request's preserve_layer_order is kept (see _requested_layer_order).
    order_by_request: bool
    check_overlap: bool


@dataclass
class ParticleFinal:
    """What ``run()`` needs after ``finalize_accepted_dsl``."""

    offset_warnings: List[dict]


class WithParticleEffectsPipeline(WithLayerUrlsPipeline):
    """Generate ordinary and Particle Layers together, returning DSL only."""

    name = PipelineName.WITH_PARTICLE_EFFECTS

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        pipeline_started = time.monotonic()
        # Shared request budget (kiwibeat/deadline.py); the legacy particle_*
        # aliases replace the general budget/reserve when explicitly set.
        # Counted from the real request start when the caller supplies it;
        # future/invalid values are ignored.
        budget = request_budget(deps.config, pipeline_started=pipeline_started, particle=True)
        self._request_budget = budget  # bounds the layer enrichment wait
        particle_effects = normalized_particle_effects(inp)

        run_id = deps.run_id or "with_particles"
        logs: List[str] = PipelineLog(logger, run_id, self.name.value)
        run_dir = None
        if deps.debug:
            run_dir = make_run_dir(deps.config.output_root, label=inp.text[:24] or "with_particles")
        run_dir = deps.configure_sse_debug(inp, run_dir)
        # Before enrichment and the prompt (see _requested_layer_order).
        order_by_request, order_skipped = self._requested_layer_order(inp, deps, run_id)
        self._preserve_order = order_by_request

        with logged_stage(
            logger,
            trace_id=run_id,
            pipeline=self.name.value,
            stage="enrich_layers",
            layer_count=len(inp.layer_urls),
        ):
            layer_metas = self._enrich_layer_metas(inp, deps, logs)

        # Warnings of the request itself, returned with whichever DSL is chosen.
        request_warnings = particle_request_warnings(inp, order_skipped, logs, run_id=run_id,
                                                     pipeline=self.name.value)

        input_dict = _input_to_dict(inp, layer_metas)
        input_dict["particle_effects"] = particle_effects
        if deps.debug and run_dir:
            write_json(run_dir / "input.json", input_dict)

        system_prompt, user_message = build_prompts(deps.prompts, inp, layer_metas, particle_effects,
                                                    preserve_layer_order=order_by_request)
        prompt_text = "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + user_message
        if deps.debug and run_dir:
            write_text(run_dir / "prompt.txt", prompt_text)

        max_attempts = 1 + max(0, deps.config.validation_retries)
        last_error: Exception | None = None
        feedback: dict | None = None
        check_overlap = needs_check(layer_metas)
        ctx = ParticleContext(
            inp=inp, deps=deps, logs=logs, run_id=run_id, run_dir=run_dir, pipeline=self.name.value,
            layer_metas=layer_metas, particle_effects=particle_effects, order_by_request=order_by_request,
            check_overlap=check_overlap,
        )
        # The accepted DSL and the fallbacks failed attempts leave (see ParticleAttempts).
        state = ParticleAttempts(ctx)

        def should_retry(exc: Exception, attempt: int) -> bool:
            nonlocal feedback
            feedback = _correction_feedback(exc)
            now = time.monotonic()
            # Admission for the next model call: at least min_attempt_seconds
            # left before the deadline, which the client also enforces on the
            # running stream. A refused retry leads to the final clamp below.
            allowed = attempt < max_attempts and budget.admits(now)
            log_event(
                logger, "particle_retry_decision", level=logging.WARNING,
                trace_id=run_id, pipeline=self.name.value,
                attempt=attempt, max_attempts=max_attempts,
                decision="retry" if allowed else "stop",
                reason=("validation_feedback" if allowed else
                        "attempts_exhausted" if attempt >= max_attempts else "insufficient_retry_budget"),
                retry_budget_seconds=budget.budget_seconds,
                **budget.log_fields(now),
                hard_deadline_enforced=True,
                diagnostic=feedback,
            )
            return allowed

        for attempt in range(1, max_attempts + 1):
            attempt_started = time.monotonic()
            # Later attempts were admitted by should_retry just before.
            if attempt == 1 and not budget.admits(attempt_started):
                raise budget.refuse_attempt(
                    attempt_started, logger=logger, trace_id=run_id, pipeline=self.name.value,
                    attempt=attempt,
                )
            attempt_message = _correction_message(user_message, feedback) if feedback else user_message
            if feedback and feedback.get("missing_layer_count"):
                logs.append(f"  retry carries dropped-layer feedback: {feedback['missing_layer_count']}/"
                            f"{len(inp.layer_urls)} input layers missing")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="dropped_layers",
                          missing_count=feedback["missing_layer_count"],
                          expected_count=len(inp.layer_urls),
                          missing_indices=feedback["missing_layer_indices"][:MAX_FEEDBACK_INDICES])
            if feedback and feedback.get("layout_overlap_feedback"):
                logs.append("  retry carries layer-overlap feedback")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="layout_overlap")
            if deps.debug and run_dir and feedback:
                write_json(run_dir / f"correction_attempt_{attempt}.json", feedback)
                write_text(run_dir / f"prompt_attempt_{attempt}.txt", attempt_message)
            logs.append(f"[attempt {attempt}/{max_attempts}] generating the particle DSL")
            log_event(
                logger,
                "llm_attempt_start",
                trace_id=run_id,
                pipeline=self.name.value,
                stage="llm_generate",
                attempt=attempt,
                max_attempts=max_attempts,
                system_prompt_chars=len(system_prompt),
                user_message_chars=len(attempt_message),
                deadline_remaining_seconds=round(budget.remaining(attempt_started), 3),
            )
            try:
                model_dsl = deps.llm.generate_dsl(
                    system_prompt,
                    attempt_message,
                    mode_hint=self.name,
                    deadline_monotonic=budget.deadline,
                )
            except Exception as exc:
                last_error = exc
                raw_text = getattr(exc, "raw_text", None)
                if deps.debug and run_dir and isinstance(raw_text, str):
                    write_text(run_dir / f"model_raw_attempt_{attempt}.txt", raw_text)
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
                if isinstance(exc, LLMSchemaError) and should_retry(exc, attempt):
                    continue
                if state.use_overlap_fallback(exc, attempt) or state.use_order_fallback(exc, attempt):
                    break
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
            model_dsl = prepare_candidate(ctx, model_dsl)
            if deps.debug and run_dir:
                write_json(run_dir / f"dsl_attempt_{attempt}.json", model_dsl)
            # Untouched copy for the final clamp pass: text pivot conversion is
            # not idempotent, so it must never re-run on a processed candidate.
            raw_model_dsl = copy.deepcopy(model_dsl)

            # A clamped candidate comes after the retry was already refused.
            clamped = False
            try:
                candidate, audit, overlap_error = validate_candidate(
                    ctx, model_dsl, attempt=attempt, lenient=False,
                )
            except (ValidationError, RenderError, ValueError) as exc:
                last_error = exc
                state.record_failure(exc, raw_model_dsl, attempt)
                if should_retry(exc, attempt):
                    continue
                result = state.give_up(exc, raw_model_dsl, attempt)
                if result is None:  # an earlier answer is returned
                    break
                candidate, audit, overlap_error = result
                clamped = True
            if state.accept(candidate, audit, overlap_error, attempt,
                            retry=lambda error: not clamped and should_retry(error, attempt)):
                break
            last_error = overlap_error

        if state.trusted_dsl is None:
            raise ValidationError(f"particle DSL generation failed: {last_error}")
        trusted_dsl, validation_audit = state.trusted_dsl, state.validation_audit
        overlap_warnings, order_warnings = state.overlap_warnings, state.order_warnings
        final = finalize_accepted_dsl(ctx, trusted_dsl, overlap_warnings=overlap_warnings,
                                      order_warnings=order_warnings)
        offset_warnings = final.offset_warnings

        # Only ordinary image assets are normalized; particle fields stay locked.
        deps.image_resources.normalize_dsl(trusted_dsl)

        if deps.debug and run_dir:
            write_json(run_dir / "dsl.json", trusted_dsl)
            write_json(run_dir / "particle_validation_audit.json", validation_audit)
            write_text(run_dir / "log.txt", "\n".join(logs))
        infinite_bursts = validation_audit.get("infinite_bursts") or []
        if infinite_bursts:
            # cycles 0 is kept verbatim (GE: repeat every interval until the end).
            log_event(logger, "particle_burst_infinite", trace_id=run_id,
                      pipeline=self.name.value, bursts=infinite_bursts)
        log_event(
            logger,
            "particle_dsl_validated",
            trace_id=run_id,
            pipeline=self.name.value,
            particle_effect_count=validation_audit["particle_effect_count"],
            particle_layer_count=validation_audit["particle_layer_count"],
            applied_change_count=len(validation_audit["applied_changes"]),
            restored_read_only_count=len(validation_audit["restored_read_only_fields"]),
            identity_repairs=[item for item in validation_audit["restored_read_only_fields"]
                              if item.get("path") == "id"],
            pipeline_elapsed_ms=round((time.monotonic() - pipeline_started) * 1000, 3),
        )
        return AgentOutput(
            lottie_json="",
            dsl=trusted_dsl,
            pipeline=self.name,
            logs=logs,
            output_format=OutputFormat.IR,
            ge_json="",
            run_id=run_dir.name if run_dir else run_id,
            run_dir=run_dir,
            prompt=prompt_text,
            warnings=result_warnings(request_warnings, validation_audit, overlap_warnings=overlap_warnings,
                                     offset_warnings=offset_warnings, order_warnings=order_warnings),
        )


def normalized_particle_effects(inp: AgentInput) -> List[dict]:
    """The request checks of ``run()`` and its normalized ``particle_effects``
    (``kiwibeat prepare`` / ``check`` too): raises ``ValidationError`` for a
    request without layer images or effects, or with an invalid effect, and
    a particle contract error for any output but IR/DSL."""
    if not inp.layer_urls:
        raise ValidationError("WithParticleEffectsPipeline needs at least 1 layer_url")
    if inp.output_format != OutputFormat.IR:
        raise particle_contract_error("Particle Layers support IR/DSL output only")
    try:
        particle_effects = normalize_particle_effects(inp.particle_effects)
    except ValueError as exc:
        raise _as_validation_error(exc) from exc
    if not particle_effects:
        raise ValidationError("WithParticleEffectsPipeline needs particle_effects")
    return particle_effects


def particle_request_warnings(inp: AgentInput, order_skipped: Optional[str], logs: List[str], *,
                              run_id: str, pipeline: str) -> List[dict]:
    """Warnings of the request itself (returned with whichever DSL is chosen):
    a layer order that cannot be kept (repeated URLs) and timed whole-effect
    stops / fades the contract cannot express (logged)."""
    # The V1 contract has no field for whole-group timed stop/fade. Say so
    # instead of silently producing a DSL that ignores the request.
    unsupported = unsupported_particle_intents(inp.text)
    request_warnings: List[dict] = []
    if order_skipped == "duplicate_urls":
        request_warnings.append(layer_order_warning(stage="request_setup", reason=order_skipped))
    if unsupported:
        request_warnings.append(unsupported_intent_warning(unsupported))
        logs.append(
            "particle limitation: the contract cannot stop or fade a whole particle effect at a set time; "
            "these requests cannot be met and are ignored: "
            + "; ".join(item["text"] for item in unsupported)
        )
        log_event(
            logger, "particle_unsupported_intent", level=logging.WARNING,
            trace_id=run_id, pipeline=pipeline,
            matches=unsupported, effect_on_generation="none",
        )
    return request_warnings


def build_prompts(prompts, inp: AgentInput, layer_metas: Optional[List[LayerSplitResult]],
                  particle_effects: List[dict], *, preserve_layer_order: bool) -> tuple:
    """``(system_prompt, user_message)`` sent to the model (``run()``,
    ``kiwibeat prepare`` / ``enrich``): the with-layers prompt (no auto-plan
    lines), the particle payload and the particle instructions."""
    return prompts.build(
        PipelineName.WITH_PARTICLE_EFFECTS,
        inp.text,
        layer_urls=list(inp.layer_urls),
        layer_metas=layer_metas,
        canvas_size=inp.canvas_size,
        particle_effects=particle_effects,
        duration_hint=inp.duration_hint,
        fps_hint=inp.fps_hint,
        preserve_layer_order=preserve_layer_order,
        text_layers=inp.text_layers,
    )


def retry_feedback_text(exc: Exception) -> str:
    """What a retry after ``exc`` appends to the user message (``run()``
    builds it with ``_correction_message``; ``kiwibeat check`` reports it)."""
    return _correction_message("", _correction_feedback(exc))


def result_warnings(request_warnings: List[dict], audit: dict, *, overlap_warnings: List[dict],
                    offset_warnings: List[dict], order_warnings: List[dict]) -> List[dict]:
    """The caller-facing warnings of the returned DSL, in ``run()``'s order."""
    return (request_warnings + particle_audit_warnings(audit)
            + list(audit.get("svg_warnings") or []) + overlap_warnings + offset_warnings
            + order_warnings)


class ParticleAttempts:
    """What ``run()``'s attempt loop keeps across attempts (``kiwibeat check``
    uses it for one answer): the accepted DSL and its audit, the fallbacks a
    failed attempt leaves (a crowded layout, a broken layer order) and the
    warnings of the DSL that is returned.

    ``give_up`` is the last-attempt behaviour: it runs when no retry follows a
    failed validation (the last attempt, or too little time left for another).
    """

    def __init__(self, ctx: ParticleContext):
        self.ctx = ctx
        self.trusted_dsl: Optional[dict] = None
        self.validation_audit: dict = {}
        # Validated (dsl, audit, overlap error) whose only problem was a piled-up
        # layout; returned with a warning when every later attempt fails or the
        # retry is refused.
        self.overlap_fallback: Optional[tuple] = None
        # layout_overlap_unresolved warning of the returned DSL, if any. Particle
        # warnings come from the returned DSL's own audit, so they always follow
        # the chosen candidate.
        self.overlap_warnings: List[dict] = []
        # (untouched response, attempt, error) of every response that broke
        # preserve_layer_order, earliest first: when no later attempt
        # succeeds, the earliest one that validates without order keeping is
        # returned with a warning, never worse than without the request field
        # (a worse retry never replaces a good earlier answer).
        self.order_fallbacks: List[tuple] = []
        # layer_order_unresolved warning of the returned DSL, if any.
        self.order_warnings: List[dict] = []
        # Error of that response without order keeping, raised instead of the
        # order error when it was the last attempt (as without the field).
        self.unordered_error: Optional[Exception] = None

    def record_failure(self, exc: Exception, raw_model_dsl: dict, attempt: int) -> None:
        """Bookkeeping for a response that failed ``validate_candidate``: the
        input-layer coverage event and log line, the caller texts dropped
        alongside dropped images (``exc.missing_text_ids``, read by the retry
        feedback), and the answer kept for the order fallback."""
        ctx = self.ctx
        inp = ctx.inp
        # Counted on the raw response: validation order is particle
        # contract -> animation -> assets, so a lazy output that dropped
        # layers often fails on the contract first.
        coverage = input_layer_coverage(raw_model_dsl, inp.layer_urls)
        log_event(logger, "attempt_input_layer_coverage", trace_id=ctx.run_id,
                  pipeline=ctx.pipeline, attempt=attempt,
                  error_type=type(exc).__name__, **coverage)
        missing = coverage["missing_count"]
        ctx.logs.append(f"  particle DSL validation failed: {exc}"
                        + (f" (dropped layers {missing}/{len(inp.layer_urls)})" if missing else ""))
        if dropped_layer_indices(exc) and inp.text_layers:
            # The image check runs first: name dropped caller texts too.
            exc.missing_text_ids = missing_text_layer_ids(raw_model_dsl, inp.text_layers)
            exc.text_layer_count = len(inp.text_layers)
        if isinstance(exc, LayerOrderError) and ctx.order_by_request:
            self.order_fallbacks.append((raw_model_dsl, attempt, exc))

    def give_up(self, exc: Exception, raw_model_dsl: dict, attempt: int) -> Optional[tuple]:
        """No retry follows the failed validation of ``raw_model_dsl``: an
        earlier answer is returned (None; ``trusted_dsl`` is set), else this
        one with its numeric particle edits clamped (``(candidate, audit,
        overlap_error)``); else the error that stands is raised."""
        if self.use_overlap_fallback(exc, attempt):
            return None
        # A strictly valid earlier answer beats clamping this one.
        if self.use_order_fallback(exc, attempt):
            return None
        if self.unordered_error is not None:
            # This answer's own error without order keeping, as without the field.
            exc = self.unordered_error
        result, lenient_exc = self.final_clamp(exc, raw_model_dsl, attempt)
        if result is None:
            # After a failed clamp pass a DSL validation error (zero
            # lock, dropped layer, ...) is what still blocks: raise it
            # as is. Anything else (RenderError, bugs) is logged only;
            # the caller keeps the strict error and its error code.
            if isinstance(lenient_exc, ValidationError):
                exc = lenient_exc
            if isinstance(exc, ValidationError):
                raise exc
            raise _as_validation_error(exc) from exc
        return result

    def accept(self, candidate: dict, audit: dict, overlap_error: Optional[LayoutOverlapError], attempt: int,
               *, retry) -> bool:
        """Take a validated answer. A crowded layout is retried when
        ``retry(overlap_error)`` says so (False is returned and the answer is
        kept as the overlap fallback); otherwise it is returned with a warning.
        True: the answer is accepted."""
        ctx = self.ctx
        self.trusted_dsl, self.validation_audit = candidate, audit
        if overlap_error is not None:
            ctx.logs.append(f"  particle DSL validation failed: {overlap_error}")
            if retry(overlap_error):
                self.overlap_fallback = (self.trusted_dsl, self.validation_audit, overlap_error)
                self.trusted_dsl = None
                return False
            # Last attempt / no budget: a crowded layout beats a failed request.
            ctx.logs.append("  layer overlap not resolved within the retries (off-canvas check included); "
                            "returned with the current layout")
            log_event(logger, "layout_overlap_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, attempt=attempt, reason="attempts_exhausted",
                      violations=overlap_error.report.log_fields()["violations"])
            self.overlap_warnings = [layout_overlap_warning(
                overlap_error.report, stage="validate_particle_dsl", reason="attempts_exhausted",
            )]
        self.log_accepted(attempt)
        return True

    def use_overlap_fallback(self, exc: Exception, attempt: int) -> bool:
        ctx = self.ctx
        if self.overlap_fallback is None:
            return False
        self.trusted_dsl, self.validation_audit, fallback_error = self.overlap_fallback
        self.overlap_warnings = [layout_overlap_warning(
            fallback_error.report, stage="validate_particle_dsl", reason="later_attempt_failed",
        )]
        ctx.logs.append(f"  attempt {attempt} failed ({type(exc).__name__}); falling back to the earlier DSL "
                        "whose only problem was overlapping layers")
        log_event(logger, "layout_overlap_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt, reason="later_attempt_failed",
                  error_type=type(exc).__name__)
        return True

    def final_clamp(self, exc: Exception, raw_model_dsl: dict | None, attempt: int) -> tuple:
        """Last resort once retries are over: clamp numeric particle edits.

        Re-validates a fresh copy of the raw response in lenient mode (no
        model call). Returns ``(result, None)`` with the ``validate_candidate``
        result, ``(None, lenient_exc)`` when the lenient pass still fails
        (what blocks after clamping), or ``(None, None)`` when the strict
        error does not qualify. Only a ``ValidationError`` from the lenient
        pass replaces the strict error for the caller (see ``give_up``).
        """
        ctx = self.ctx
        logs, run_id = ctx.logs, ctx.run_id
        if raw_model_dsl is None or not is_clampable_particle_error(exc):
            return None, None
        try:
            try:
                result = validate_candidate(ctx, copy.deepcopy(raw_model_dsl), attempt=attempt, lenient=True)
            except LayerOrderError as order_exc:
                if not ctx.order_by_request:
                    raise
                # As without preserve_layer_order: the clamp is kept, the order is not.
                result = validate_candidate(ctx, copy.deepcopy(raw_model_dsl), attempt=attempt, lenient=True,
                                            keep_order=False)
                self.order_warnings[:] = [layer_order_warning(stage=PARTICLE_STAGE, reason="attempts_exhausted")]
                log_event(logger, "layer_order_unresolved", trace_id=run_id, level=logging.WARNING,
                          pipeline=ctx.pipeline, attempt=attempt, order_attempt=attempt,
                          reason="attempts_exhausted", error_type=type(exc).__name__,
                          order_error=str(order_exc)[:500])
        except Exception as lenient_exc:
            log_event(logger, "particle_final_clamp_failed", trace_id=run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, attempt=attempt,
                      strict_diagnostic=getattr(exc, "particle_diagnostic", None),
                      strict_error=str(exc)[:500],
                      lenient_diagnostic=getattr(lenient_exc, "particle_diagnostic", None),
                      lenient_error_type=type(lenient_exc).__name__,
                      error_type=type(lenient_exc).__name__, error_message=str(lenient_exc))
            return None, lenient_exc
        clamps = [item for item in result[1].get("warnings") or []
                  if item.get("code") == "particle_edit_clamped"]
        logs.append(f"  retries used up; particle value edits clamped to the allowed ranges and returned: "
                    f"{[(item['layer_id'], item['path'], item['applied']) for item in clamps]}")
        log_event(logger, "particle_final_clamp_applied", trace_id=run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt,
                  strict_diagnostic=getattr(exc, "particle_diagnostic", None),
                  strict_error=str(exc)[:500], clamps=clamps)
        return result, None

    def log_accepted(self, attempt: int) -> None:
        ctx = self.ctx
        validation_audit = self.validation_audit
        ctx.logs.append(
            "  particle DSL checks passed: "
            f"effects={validation_audit['particle_effect_count']}, "
            f"layers={validation_audit['particle_layer_count']}, "
            f"changes={len(validation_audit['applied_changes'])}"
        )
        aspect_fixes = [item for item in validation_audit["restored_read_only_fields"]
                        if item.get("reason") == "particle_aspect_restored"]
        for item in aspect_fixes:
            log_event(logger, "particle_aspect_restored", trace_id=ctx.run_id,
                      pipeline=ctx.pipeline, attempt=attempt,
                      layer_id=item["layer_id"], **{"from": item["from"], "to": item["to"]})
        if aspect_fixes:
            ctx.logs.append("  particle area aspect ratio set back to the input value (uniform scale): "
                            f"{[(item['layer_id'], item['from'], item['to']) for item in aspect_fixes]}")

    def use_order_fallback(self, exc: Exception, attempt: int) -> bool:
        """Return the earliest response that broke preserve_layer_order and
        validates without order keeping (strict particle contract), once no
        later attempt can succeed: first one without any downgrade, then
        one whose crowded layout is returned with a warning."""
        crowded = []
        while self.order_fallbacks:
            raw, order_attempt, order_exc = self.order_fallbacks.pop(0)
            result = self._validate_order_fallback(exc, raw, order_attempt, order_exc)
            if result is None:
                continue
            if result[2] is None:
                return self._take_order_fallback(exc, attempt, order_attempt, order_exc, result)
            crowded.append((order_attempt, order_exc, result))
        if crowded:
            return self._take_order_fallback(exc, attempt, *crowded[0])
        return False

    def _validate_order_fallback(self, exc: Exception, raw: dict, order_attempt: int,
                                 order_exc: Exception) -> tuple | None:
        ctx = self.ctx
        try:
            return validate_candidate(ctx, copy.deepcopy(raw), attempt=order_attempt, lenient=False,
                                      keep_order=False)
        except Exception as fallback_exc:
            log_event(logger, "layer_order_fallback_failed", trace_id=ctx.run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, attempt=order_attempt,
                      error_type=type(fallback_exc).__name__, error_message=str(fallback_exc)[:500])
            if exc is order_exc:
                self.unordered_error = fallback_exc
            return None

    def _take_order_fallback(self, exc: Exception, attempt: int, order_attempt: int, order_exc: Exception,
                             result: tuple) -> bool:
        ctx = self.ctx
        candidate, audit, overlap_error = result
        # By the failure kind of the last attempt (``exc``), not by which
        # earlier answer this is.
        reason = "attempts_exhausted" if isinstance(exc, LayerOrderError) else "later_attempt_failed"
        self.trusted_dsl, self.validation_audit = candidate, audit
        self.overlap_warnings = []
        if overlap_error is not None:
            log_event(logger, "layout_overlap_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, attempt=order_attempt, reason="attempts_exhausted",
                      violations=overlap_error.report.log_fields()["violations"])
            self.overlap_warnings = [layout_overlap_warning(
                overlap_error.report, stage="validate_particle_dsl", reason="attempts_exhausted",
            )]
        self.order_warnings[:] = [layer_order_warning(stage=PARTICLE_STAGE, reason=reason)]
        ctx.logs.append(f"  attempt {order_attempt} did not keep the input layer order; returned as without "
                        "preserve_layer_order")
        log_event(logger, "layer_order_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt, order_attempt=order_attempt, reason=reason,
                  error_type=type(exc).__name__, order_error=str(order_exc)[:500])
        self.log_accepted(order_attempt)
        return True


def prepare_candidate(ctx: ParticleContext, model_dsl: dict) -> dict:
    """Deterministic fixes on a fresh model response, before validation.
    Works in place; returns ``model_dsl``."""
    inp, deps, logs = ctx.inp, ctx.deps, ctx.logs
    finalize_generated_dsl(model_dsl, inp, deps, logs)
    # One text shape from here on: the candidate copies the nested text
    # block, so validators and repairs work on what is returned.
    finalize_text_blocks(model_dsl, logs)
    return model_dsl


def validate_candidate(ctx: ParticleContext, model_dsl: dict, *, attempt: int, lenient: bool,
                       keep_order: bool | None = None) -> tuple:
    """Validate one model response; returns ``(dsl, audit, overlap_error)``.

    Opens the ``validate_particle_dsl`` stage. ``keep_order`` (default: the
    request's preserve_layer_order) restores and verifies the layer_urls
    order on the ordinary layers. A crowded layout is returned as
    ``overlap_error``, never raised.
    Not idempotent (text pivots are converted on the candidate): call it
    once per fresh model response, never on an already-processed one.
    """
    inp, deps, logs, run_id = ctx.inp, ctx.deps, ctx.logs, ctx.run_id
    layer_metas, particle_effects = ctx.layer_metas, ctx.particle_effects
    order_by_request, check_overlap = ctx.order_by_request, ctx.check_overlap
    if keep_order is None:
        keep_order = order_by_request
    with logged_stage(
        logger,
        trace_id=run_id,
        pipeline=ctx.pipeline,
        stage="validate_particle_dsl",
        attempt=attempt,
        lenient=lenient or None,
        keep_order=keep_order if order_by_request else None,
    ):
        # First, so the contract, z restore and tie separation never
        # see a layer that is about to go. Carried in the audit, which
        # always follows the returned candidate.
        svg_warnings = drop_model_svg_layers(
            model_dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt,
            stage=PARTICLE_STAGE, user_urls=inp.layer_urls, text_specs=inp.text_layers,
        )
        candidate, audit = validate_and_restore_particle_dsl(
            model_dsl,
            particle_effects=particle_effects,
            canvas_size=inp.canvas_size or (),
            lenient=lenient,
        )
        if svg_warnings:
            audit["svg_warnings"] = svg_warnings
        # The whole tree (Particle Layers included), before any check reads
        # it and before the order step; the contract above checked ids only.
        validate_dsl_structure(candidate)
        # Share ordinary roots so normalization and text repairs reach
        # the returned DSL.
        ordinary_view = _ordinary_view(candidate)
        normalized = normalize_animation_schema(ordinary_view)
        if normalized:
            logs.append(f"  animation curves normalized: {len(normalized)}")
        restored = restore_empty_positions(ordinary_view, layer_metas=layer_metas)
        if restored:
            logs.append(f"  positions restored (no new position animation generated): {restored}")
        jumps = bridge_value_jumps(ordinary_view)
        if jumps:
            log_event(logger, "animation_jumps_bridged", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, changes=jumps)
            logs.append(f"  instant animation resets turned into 1-frame transitions: {len(jumps)}")
        validate_animation_schema(ordinary_view)
        validate_user_assets(
            ordinary_view,
            expected_urls=inp.layer_urls,
            require_all=True,
        )
        text_repairs = validate_text_layers(ordinary_view, inp.text_layers)
        if text_repairs:
            log_event(logger, "text_layers_repaired", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, repairs=text_repairs)
            logs.append(f"  text layer style fields restored: {len(text_repairs)}")
            # An id repair may collide with another layer or re-parent
            # children; Particle Layers themselves are not touched.
            check_particle_structure(candidate)
        # Once per response, before the projection and apply_rotations:
        # model text anchors are written from the box top-left, the
        # origin is the baseline. Particle Layers are not in the view.
        convert_text_pivots(ordinary_view, inp.text_layers, logs, trace_id=run_id,
                            pipeline=ctx.pipeline, attempt=attempt)
        order_report = []
        if keep_order:
            # An image id text_<x> would share a compiled refId with the
            # text x (img_<id> / img_text_<id>): renamed, as before. The
            # order check itself reads layer ids, not refIds.
            renamed = separate_text_ref_ids(candidate)
            if renamed:
                log_event(logger, "layer_ids_renamed", trace_id=run_id, pipeline=ctx.pipeline,
                          attempt=attempt, reason="text_ref_collision", renames=renamed)
                logs.append(f"  image layer ids clashing with text layer references renamed: {renamed}")
            # Restored on the ordinary view (Particle Layers have no
            # source index); Particle Layers keep their place as free layers.
            z_before = layer_z_snapshot(candidate)
            order_report = restore_source_layer_order(ordinary_view, layer_metas)
            log_event(logger, "source_layer_order_restored", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, layers=order_report)
            group_order_report = restore_source_group_order(ordinary_view, order_report)
            if _needs_restructuring(group_order_report):
                # A static pure container is dissolved instead of a retry.
                dissolved = dissolve_static_groups(candidate, order_report)
                for row in dissolved:
                    log_event(logger, "source_group_dissolved", trace_id=run_id,
                              pipeline=ctx.pipeline, attempt=attempt, **row)
                if dissolved:
                    logs.append("  interleaved static groups dissolved (child positions unchanged): "
                                f"{[row['group_id'] for row in dissolved]}")
                    ordinary_view = _ordinary_view(candidate)
                    group_order_report = restore_source_group_order(ordinary_view, order_report)
            if group_order_report:
                log_event(logger, "source_group_order_checked", trace_id=run_id,
                          pipeline=ctx.pipeline, attempt=attempt, groups=group_order_report)
            slot_changes = keep_free_layer_slots(
                candidate, order_report, z_before,
                particle_groups=[[layer["id"] for layer in effect["particle_layers"]]
                                 for effect in particle_effects])
            if slot_changes:
                log_event(logger, "free_layer_slots_kept", trace_id=run_id,
                          pipeline=ctx.pipeline, attempt=attempt, changes=slot_changes)
                logs.append("  layers without a source index moved in z along with the source layers: "
                            f"{len(slot_changes)}")
        # Projected after the repairs, so the checks below see them.
        add_svg_namespaces(candidate, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt)
        ordinary_dsl = ordinary_projection(candidate)
        validate_svg_assets(ordinary_dsl, allow_mixed=True)
        validate_image_assets(ordinary_dsl)
        # With a converter, the ordinary layers must compile (the mature
        # ordinary-layer validator; a RenderError is retried). Its Lottie is
        # not used: particle requests remain DSL-only.
        if deps.converter is not None:
            deps.converter.dsl_to_lottie(
                ordinary_dsl,
                image_asset_mode=deps.config.lottie_image_mode,
                alpha_bleed=deps.config.alpha_bleed,
            )
        # The source order as the renderer paints the ordinary layers, read
        # from the DSL (with or without a converter); ties are read as
        # separate_tied_z will write them.
        if keep_order:
            validate_source_layer_order(ordinary_dsl, order_report, source_layout=False)
            log_event(logger, "source_layer_order_verified", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt,
                      front_to_back=[row["layer_id"] for row in reversed(order_report)])
        overlap_error: LayoutOverlapError | None = None
        if check_overlap:
            # Last, so a fallback DSL has passed every other check.
            try:
                report = check_layout_overlap(ordinary_dsl, layer_metas, inp.text_layers)
            except Exception as exc:  # advisory check: never fail the request on its bugs
                report = None
                log_event(logger, "layout_overlap_check_failed", trace_id=run_id,
                          level=logging.WARNING, pipeline=ctx.pipeline, attempt=attempt,
                          error_type=type(exc).__name__, error_message=str(exc))
            if report is not None:
                log_event(logger, "layout_overlap_checked", trace_id=run_id,
                          pipeline=ctx.pipeline, attempt=attempt, **report.log_fields())
            if report is not None and report.violations:
                overlap_error = LayoutOverlapError(report)
    return candidate, audit, overlap_error


def finalize_accepted_dsl(ctx: ParticleContext, trusted_dsl: dict, *, overlap_warnings: List[dict],
                          order_warnings: List[dict]) -> ParticleFinal:
    """Once on the accepted response, in place: layout-offset repair (with
    the unchanged-particles check), rotation wrappers, tie separation, the
    order re-check, ``observe_layer_order``, ``finalize_text_blocks``.
    Updates ``overlap_warnings`` / ``order_warnings`` in place."""
    inp, deps, logs, run_id = ctx.inp, ctx.deps, ctx.logs, ctx.run_id
    layer_metas, particle_effects = ctx.layer_metas, ctx.particle_effects
    order_by_request, check_overlap = ctx.order_by_request, ctx.check_overlap
    # The returned DSL went through order keeping (not an order fallback).
    order_kept = order_by_request and not order_warnings

    # Layers whose anchor and position the model paired the wrong way (or
    # wrote in canvas coordinates inside a translated group) are shifted
    # onto their layer_positions, and layers written at their image's
    # pixel size are fitted to their box, before the rotation wrappers.
    # Emitters are never moved: the shifts reach trusted_dsl only after the
    # repaired copy passed the ordinary schema and kept every Particle
    # Layer unchanged.
    particles_accepted = copy.deepcopy([layer for layer in trusted_dsl["layers"]
                                        if layer.get("type") == "particle"])

    def check_repaired(repaired: dict) -> None:
        validate_animation_schema(_ordinary_view(repaired))
        check_particle_structure(repaired, particles_accepted)

    corrected = repair_layout_offsets(trusted_dsl, inp, deps, logs, trace_id=run_id,
                                      pipeline=ctx.pipeline, check=check_repaired,
                                      layer_metas=layer_metas)
    offset_warnings = ([layer_positions_corrected_warning(corrected, stage="postprocess")]
                       if corrected else [])
    if corrected and check_overlap:
        recheck_overlap_warnings(overlap_warnings, _ordinary_view(trusted_dsl), layer_metas, inp.text_layers,
                                 trace_id=run_id, pipeline=ctx.pipeline)

    # Caller-supplied initial rotations wrap ordinary image and text layers
    # only; Particle Layers are never matched and must stay top-level and
    # unchanged (wrapper ids still avoid theirs: the rewrite sees all ids).
    particles_before = copy.deepcopy([layer for layer in trusted_dsl["layers"]
                                      if layer.get("type") == "particle"])
    rotation_report = apply_rotations(trusted_dsl, layer_metas, inp.text_layers)
    clamp_report = clamp_rotated_layers(trusted_dsl, layer_metas, rotation_report) if rotation_report else []
    if rotation_report:
        validate_animation_schema(_ordinary_view(trusted_dsl))
        check_particle_structure(trusted_dsl, particles_before)
        log_event(logger, "layer_rotations_applied", trace_id=run_id,
                  pipeline=ctx.pipeline, layers=rotation_report)
        logs.append("  initial layer rotations rewritten as null wrappers: "
                    f"{[row['layer_id'] for row in rotation_report if row.get('wrapped')]}")
        if clamp_report:
            log_event(logger, "layer_rotations_clamped", trace_id=run_id,
                      pipeline=ctx.pipeline, layers=clamp_report)
            logs.append("  rotated layers without start_bbox moved back into the canvas: "
                        f"{[(row['layer_id'], row.get('shift') or row.get('reason')) for row in clamp_report]}")

    # After the unchanged-particles check above: Particle Layers take part
    # (their z orders them against ordinary layers), but the systems of
    # one effect keep their shared position and move as one unit.
    particle_groups = [[layer["id"] for layer in effect["particle_layers"]] for effect in particle_effects]
    tied_before = count_tied_layers(trusted_dsl, particle_groups)
    z_changes = separate_z_ties(trusted_dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline,
                                particle_groups=particle_groups)
    if order_kept:
        # The in-loop order check ran before the wrappers / tie separation:
        # again on the DSL that is returned (no compile). A tie left between
        # siblings that hold sources is reported (the renderer orders it by id).
        try:
            validate_source_layer_order(trusted_dsl, bound_source_rows(trusted_dsl, layer_metas),
                                        source_layout=False, ties="reject")
        except LayerOrderError as exc:
            # Return what we have, as without the request field.
            order_warnings.append(layer_order_warning(stage="postprocess", reason="postprocess_conflict"))
            logs.append(f"  source order check failed after the post-processing; returned as stacked: {exc}")
            log_event(logger, "layer_order_unresolved", trace_id=run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, reason="postprocess_conflict", order_error=str(exc)[:500])
        except Exception as exc:  # verification only: the DSL already passed validation
            log_event(logger, "layer_order_recheck_failed", trace_id=run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, error_type=type(exc).__name__, error_message=str(exc)[:500])
    # Observe-only; before normalize_dsl publishes inline image URLs.
    observe_layer_order(trusted_dsl, inp, trace_id=run_id, pipeline=ctx.pipeline,
                        tied_before=tied_before, particle_groups=particle_groups)

    finalize_text_blocks(trusted_dsl, logs)
    # Last step (core/bridge_compat.py): after every check, the
    # unchanged-particles checks above included (it rewrites particle numbers).
    apply_bridge_compat(trusted_dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    return ParticleFinal(offset_warnings=offset_warnings)
