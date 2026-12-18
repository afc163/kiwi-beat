"""Pipeline that consumes user-supplied layer URLs.

Single & multi URL share the same flow — the only behavior difference is
``require_all=True`` on user-asset validation (multi must consume all URLs;
single also requires it but the practical effect is identical).

Used directly for single and multiple layer URLs; reused internally by
from_ref_image after the splitter populates ``inp.layer_urls``.
"""

from __future__ import annotations

import copy
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import List, Optional

from ..config import DEFAULT_LAYER_ENRICH_WORKERS
from ..deadline import RequestBudget, ResponseWatchdog, clamp_timeout, request_budget
from ..core.bridge_compat import apply_bridge_compat
from ..core.errors import LLMDeadlineExceeded, LLMSchemaError, ValidationError, model_feedback_text
from ..core.io_utils import make_run_dir, write_json, write_text
from ..core.local_files import MAX_LOCAL_IMAGE_BYTES, is_file_url, read_file_url
from ..observability import PipelineLog, llm_call_metadata, log_event, logged_stage
from ..core.response_warnings import (
    animation_missing_warning, layer_order_warning, layer_positions_corrected_warning, layout_overlap_warning,
)
from ..core.types import AgentInput, AgentOutput, LayerSplitResult, PipelineName
from ..core.validators.animation_schema import bridge_value_jumps, normalize_animation_schema, validate_animation_schema
from ..core.validators.hidden_wait import normalize_hidden_wait_resets
from ..core.validators.layer_rotation import apply_rotations, clamp_rotated_layers, rotated_bounds
from ..core.validators.motion import NoMotionError, no_motion_feedback, validate_has_motion
from ..core.validators.layout_overlap import (
    LayoutOverlapError, alpha_bbox, check_layout_overlap, layout_overlap_feedback, needs_check, violation_text,
)
from ..core.validators.text_layers import missing_text_layer_feedback, missing_text_layer_ids, validate_text_layers
from ..core.validators.image_assets import validate_image_assets
from ..core.validators.position_recovery import restore_empty_positions
from ..core.validators.source_layer_order import (
    LayerOrderError, bound_source_rows, dissolve_static_groups, restore_source_group_order,
    restore_source_layer_order, separate_text_ref_ids, validate_source_layer_order,
)
from ..core.validators.source_layout import restore_source_anchor_positions
from ..core.validators.structure import validate_dsl_structure
from ..core.validators.svg_assets import validate_svg_assets
from ..core.validators.user_assets import (
    MAX_FEEDBACK_INDICES, dropped_layer_feedback, dropped_layer_indices, input_layer_coverage,
    validate_user_assets,
)
from ..core.validators.z_order import keep_free_layer_slots, layer_z_snapshot
from ..prompts import retry_text
from ..prompts.layer_summary import DETAILED_SYSTEM, DETAILED_USER, SHORT_SYSTEM, SHORT_USER
from .base import PipelineDeps
from .postprocessing import (
    add_svg_namespaces, convert_text_pivots, count_tied_layers, drop_model_svg_layers, finalize_generated_dsl,
    finalize_text_blocks, observe_layer_order, recheck_overlap_warnings, repair_layout_offsets, separate_z_ties,
    write_output_artifacts,
)
from .summary_preview import SummaryPreview, preview_from_bytes, prompt_note

logger = logging.getLogger(__name__)


def _needs_restructuring(group_order_report: List[dict]) -> bool:
    """``restore_source_group_order`` found interleaved groups (no z edit orders them)."""
    return any(row.get("reason") == "group_order_requires_restructuring" and row.get("groups")
               for row in group_order_report)


@dataclass
class LayerUrlsContext:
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
    # Layers of a splitter that preserves the source layout (its layout rules apply).
    preserve_source_layout: bool
    # Source order restored and verified (source layout, or a kept preserve_layer_order).
    preserve_order: bool
    check_overlap: bool
    max_attempts: int


@dataclass
class LayerUrlsFinal:
    """What ``run()`` needs after ``finalize_accepted_dsl``."""

    lottie: Optional[dict]  # None: no converter, nothing compiled
    reused_compile: bool
    conversion_started: float


class WithLayerUrlsPipeline:
    """AgentInput.layer_urls != [], no ref image."""

    name = PipelineName.WITH_LAYER_URLS
    # Request budget of the running ``run()``; bounds the layer enrichment wait
    # (an attribute, not a parameter, so ``_enrich_layer_metas`` stubs keep
    # their signature). None (direct callers): enrichment is not bounded.
    _request_budget: Optional[RequestBudget] = None

    def __init__(
        self,
        layer_metas: Optional[List[LayerSplitResult]] = None,
        auto_plan: bool = False,
        *,
        preserve_source_order: bool = False,
        transcribe_text: bool = False,
    ) -> None:
        # from_ref_image sets these to forward splitter metadata into the prompt.
        self._layer_metas = layer_metas
        self._auto_plan = auto_plan
        # preserve_source_order: layers of a splitter that preserves the
        # source layout. Its layout rules (consistency check, hidden-wait
        # repair, anchor restore, prompt lines) apply to them only; order
        # keeping is also requested by preserve_layer_order
        # (``_preserve_order``, decided per run).
        self._preserve_source_layout = preserve_source_order
        self._preserve_order = preserve_source_order
        # transcribe_text: given layer_metas still get detailed summaries
        # (text baked into the images is transcribed).
        self._transcribe_text = transcribe_text

    def _requested_layer_order(self, inp: AgentInput, deps: PipelineDeps, trace_id: str) -> tuple:
        """``(keep, reason)`` for a request's ``preserve_layer_order``.

        Decided before enrichment and the prompt, so ``source_z`` is never
        promised for an order that post-processing will not keep. ``reason``
        says why a requested order is not kept (``disabled_by_config``,
        ``duplicate_urls``), else None.
        """
        if self._preserve_source_layout or not inp.preserve_layer_order:
            return False, None
        reason = None
        if not getattr(deps.config, "preserve_layer_order", True):
            reason = "disabled_by_config"
        elif len(set(inp.layer_urls)) != len(inp.layer_urls):
            reason = "duplicate_urls"
        if reason is not None:
            log_event(logger, "layer_order_not_preserved", trace_id=trace_id, pipeline=self.name.value,
                      reason=reason, layer_count=len(inp.layer_urls),
                      distinct_url_count=len(set(inp.layer_urls)))
            return False, reason
        return True, None

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        pipeline_started = time.monotonic()
        if not inp.layer_urls:
            raise ValidationError("WithLayerUrlsPipeline needs at least 1 layer_url")
        budget = request_budget(deps.config, pipeline_started=pipeline_started)
        self._request_budget = budget
        if self._preserve_source_layout and (
            [m.url for m in (self._layer_metas or [])] != list(inp.layer_urls)
            or len(set(inp.layer_urls)) != len(inp.layer_urls)
        ):
            raise ValidationError("the source layer order needs one layer meta per layer URL and no repeated URL")

        run_id = deps.run_id or "with_layers"
        order_by_request, order_skipped = self._requested_layer_order(inp, deps, run_id)
        self._preserve_order = self._preserve_source_layout or order_by_request
        # Warnings of the request itself, returned with whichever DSL is chosen.
        request_warnings: List[dict] = []
        if order_skipped == "duplicate_urls":
            request_warnings.append(layer_order_warning(stage="request_setup", reason=order_skipped))
        logs: List[str] = PipelineLog(logger, run_id, self.name.value)
        debug = deps.debug
        run_dir = None
        if debug:
            run_dir = make_run_dir(deps.config.output_root, label=inp.text[:24] or "with_layers")
        run_dir = deps.configure_sse_debug(inp, run_dir)

        with logged_stage(
            logger, trace_id=run_id, pipeline=self.name.value, stage="enrich_layers",
            layer_count=len(inp.layer_urls),
        ):
            enrich_started = time.monotonic()
            layer_metas = self._enrich_layer_metas(inp, deps, logs)
            enrich_elapsed_ms = round((time.monotonic() - enrich_started) * 1000, 3)

        input_dict = _input_to_dict(inp, layer_metas)
        if debug and run_dir:
            write_json(run_dir / "input.json", input_dict)

        system_prompt, user_message = build_prompts(
            deps.prompts, inp, layer_metas, auto_plan=self._auto_plan,
            preserve_source_order=self._preserve_source_layout, preserve_layer_order=order_by_request,
        )
        prompt_text = "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + user_message
        if debug and run_dir:
            write_text(run_dir / "prompt.txt", prompt_text)

        max_attempts = 1 + max(0, deps.config.validation_retries)
        last_error: Exception | None = None
        dsl: dict | None = None
        compiled = None
        check_overlap = needs_check(layer_metas, self._preserve_source_layout)
        ctx = LayerUrlsContext(
            inp=inp, deps=deps, logs=logs, run_id=run_id, run_dir=run_dir, pipeline=self.name.value,
            layer_metas=layer_metas, preserve_source_layout=self._preserve_source_layout,
            preserve_order=self._preserve_order, check_overlap=check_overlap, max_attempts=max_attempts,
        )
        # Caller-facing warnings of the DSL that is finally returned.
        warnings: List[dict] = []
        # Answers of failed attempts that may still be returned (overlap,
        # order and motion fallbacks; see AttemptFallbacks).
        fallbacks = AttemptFallbacks(ctx, order_by_request=order_by_request)

        def use_fallback(exc: Exception, attempt: int) -> bool:
            nonlocal dsl, warnings, compiled
            chosen = fallbacks.take(exc, attempt, last_error)
            if chosen is None:
                return False
            dsl, warnings, compiled = chosen
            return True

        for attempt in range(1, max_attempts + 1):
            compiled = None
            now = time.monotonic()
            if not budget.admits(now):
                # Too little time left for a model call: never start one that
                # would be cut at the deadline. An earlier attempt's outcome
                # is handled as at the end of the retries.
                timeout_exc = budget.refuse_attempt(
                    now, logger=logger, trace_id=run_id, pipeline=self.name.value,
                    attempt=attempt, last_error=last_error, enrich_elapsed_ms=enrich_elapsed_ms,
                )
                logs.append(f"[attempt {attempt}/{max_attempts}] too little time left, no model call: {timeout_exc}")
                if last_error is None:
                    raise timeout_exc
                if use_fallback(timeout_exc, attempt):
                    break
                raise fallbacks.unordered_error or last_error
            feedback = retry_feedback(ctx, last_error)
            attempt_message = user_message + feedback.text
            dropped, missing_texts = feedback.dropped, feedback.missing_texts
            overlap_text, motion_text, error_text = feedback.overlap, feedback.motion, feedback.error
            source_layout_feedback = feedback.source_layout
            if dropped:
                logs.append(f"  retry carries dropped-layer feedback: {len(dropped)}/{len(inp.layer_urls)} "
                            "input layers missing")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="dropped_layers", missing_count=len(dropped),
                          expected_count=len(inp.layer_urls), missing_indices=dropped[:MAX_FEEDBACK_INDICES],
                          **({"missing_text_count": len(missing_texts)} if missing_texts else {}))
            if motion_text:
                logs.append("  retry carries no-motion feedback")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="no_motion", layer_count=last_error.layer_count)
            if error_text:
                logs.append("  retry carries the previous validation error")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="validation_error", error_type=type(last_error).__name__)
            if overlap_text:
                logs.append("  retry carries layer-overlap feedback")
                log_event(logger, "retry_feedback_added", trace_id=run_id, pipeline=self.name.value,
                          attempt=attempt, reason="layout_overlap",
                          violation_count=len(last_error.report.violations))
            if (source_layout_feedback or dropped or overlap_text or motion_text or error_text) \
                    and debug and run_dir:
                write_text(run_dir / f"prompt_attempt_{attempt}.txt",
                           "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + attempt_message)
            logs.append(f"[attempt {attempt}/{max_attempts}] calling the LLM…")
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
                user_message_chars=len(attempt_message),
                deadline_remaining_seconds=round(budget.remaining(now), 3),
            )
            try:
                dsl = deps.llm.generate_dsl(
                    system_prompt, attempt_message, mode_hint=self.name,
                    deadline_monotonic=budget.deadline,
                )
            except Exception as exc:
                last_error = exc
                logs.append(f"  LLM call failed: {type(exc).__name__}: {exc}")
                raw_text = getattr(exc, "raw_text", None)
                if debug and run_dir and isinstance(raw_text, str):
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
                if attempt < max_attempts and isinstance(exc, LLMSchemaError):
                    continue
                if use_fallback(exc, attempt):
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

            with logged_stage(
                logger,
                trace_id=run_id,
                pipeline=self.name.value,
                stage="postprocess_dsl",
                attempt=attempt,
            ):
                dsl = prepare_candidate(ctx, dsl)

            if debug and run_dir:
                write_json(run_dir / f"dsl_attempt_{attempt}.json", dsl)

            # Untouched copy: a response that breaks only the requested order is
            # validated again without order keeping when nothing better comes.
            pristine = copy.deepcopy(dsl) if order_by_request else None
            found: List[dict] = []
            try:
                with logged_stage(
                    logger,
                    trace_id=run_id,
                    pipeline=self.name.value,
                    stage="validate_dsl",
                    attempt=attempt,
                ):
                    checked = validate_candidate(ctx, dsl, attempt, keep_order=self._preserve_order, found=found)
            except ValidationError as exc:
                last_error = exc
                note_failed_attempt(ctx, exc, dsl, attempt)
                fallbacks.record(exc, dsl, found, pristine, attempt)
                if attempt < max_attempts:
                    continue
                if use_fallback(exc, attempt):
                    break
                if fallbacks.unordered_error is not None:
                    raise fallbacks.unordered_error from exc
                raise
            compiled, warnings = checked, found
            logs.append("  animation schema + user_assets + svg_assets checks passed")
            break
        assert dsl is not None  # for type narrowing
        final = finalize_accepted_dsl(ctx, dsl, warnings=warnings, compiled=compiled)
        lottie, reused_compile = final.lottie, final.reused_compile
        conversion_started = final.conversion_started

        with logged_stage(
            logger,
            trace_id=run_id,
            pipeline=self.name.value,
            stage="write_output_artifacts",
            output_format=inp.output_format.value,
        ):
            lottie_text, ge_text = write_output_artifacts(
                run_dir=run_dir,
                dsl=dsl,
                lottie=lottie,
                inp=inp,
                logs=logs,
                image_resources=deps.image_resources,
                image_asset_mode=deps.config.lottie_image_mode,
                converter=deps.converter,
            )
        budget.log_conversion(logger, trace_id=run_id, pipeline=self.name.value,
                              started=conversion_started, now=time.monotonic(), reused_validation_compile=reused_compile)
        if debug and run_dir:
            write_text(run_dir / "log.txt", "\n".join(logs))

        lottie_json = lottie_text

        return AgentOutput(
            lottie_json=lottie_json,
            dsl=dsl,
            pipeline=self.name,
            logs=logs,
            output_format=inp.output_format,
            ge_json=ge_text,
            run_id=run_dir.name if run_dir else run_id,
            run_dir=run_dir,
            prompt=prompt_text,
            warnings=request_warnings + warnings,
        )

    def _check_layout_overlap(
        self,
        dsl: dict,
        layer_metas: List[LayerSplitResult],
        inp: AgentInput,
        logs: List[str],
        run_id: str,
        *,
        attempt: int,
        max_attempts: int,
    ) -> Optional[dict]:
        """Delegates to the module-level ``_check_layout_overlap`` (same name)."""
        return _check_layout_overlap(dsl, layer_metas, inp, logs, run_id, self.name.value,
                                     attempt=attempt, max_attempts=max_attempts)

    def _enrich_layer_metas(
        self,
        inp: AgentInput,
        deps: PipelineDeps,
        logs: List[str],
    ) -> List[LayerSplitResult]:
        metas = initial_layer_metas(inp, self._layer_metas)

        # Per-layer I/O (image GET + vision summary) runs in a bounded pool;
        # results are applied below strictly in index order so extra keys,
        # log lines and events match the sequential loop.
        detailed = self._layer_metas is None or self._transcribe_text
        configured = getattr(getattr(deps, "config", None), "layer_enrich_workers", None)
        max_workers = min(len(metas), int(configured or DEFAULT_LAYER_ENRICH_WORKERS))
        # Under a request budget, enrichment must leave min_attempt_seconds
        # for the first model call (the admission threshold); past that the
        # request fails as GENERATION_TIMEOUT instead of waiting on hung I/O.
        # Each layer's download and vision call are also bounded by that
        # instant, so a worker abandoned by the wait below still exits then.
        budget = self._request_budget
        layer_deadline = budget.enrichment_deadline if budget is not None else None
        enrich_started = time.monotonic()
        if max_workers <= 1:
            results = []
            for idx, meta in enumerate(metas):
                if budget is not None and not budget.admits(time.monotonic()):
                    raise self._enrichment_timeout(
                        deps, budget, done=idx, total=len(metas), started=enrich_started,
                        workers=1,
                    )
                results.append(_enrich_one_layer(
                    deps, idx, meta, detailed=detailed, deadline_monotonic=layer_deadline,
                ))
        else:
            pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="layer-enrich")
            try:
                futures = [
                    pool.submit(
                        _enrich_one_layer, deps, idx, meta, detailed=detailed,
                        deadline_monotonic=layer_deadline,
                    )
                    for idx, meta in enumerate(metas)
                ]
                timeout = None
                if layer_deadline is not None:
                    timeout = max(0.0, layer_deadline - time.monotonic())
                done, pending = wait(futures, timeout=timeout)
                if pending:
                    raise self._enrichment_timeout(
                        deps, budget, done=len(done), total=len(futures), started=enrich_started,
                        workers=max_workers,
                    )
                results = [future.result() for future in futures]
            finally:
                # Never block on a hung worker (the ``with`` form would): queued
                # layers are cancelled, running ones end in the background.
                pool.shutdown(wait=False, cancel_futures=True)

        for idx, (meta, result) in enumerate(zip(metas, results)):
            meta.extra.update(result.extra)
            logs.extend(result.logs)
            log_event(
                logger,
                "layer_enrichment_completed",
                trace_id=deps.run_id,
                pipeline=self.name.value,
                layer_index=idx,
                layer_url=meta.url,
                image_width=meta.extra.get("image_width"),
                image_height=meta.extra.get("image_height"),
                alpha_bbox=meta.extra.get("alpha_bbox"),
                start_bbox=list(meta.bbox) if meta.bbox else None,
                has_start_bbox=meta.bbox is not None,
                rotation=meta.extra.get("rotation"),
                preserve_source_order=self._preserve_order,
                source_index=meta.extra.get("source_index"),
                source_z=idx if self._preserve_order else None,
                summary_chars=len(meta.extra.get("summary") or ""),
                summary_truncated=bool(result.summary_status.get("truncated")),
                summary_bg=result.summary_status.get("summary_bg"),
                summary_image_fallback=bool(result.summary_status.get("image_fallback")),
                llm=result.llm_meta,
            )
        return metas

    def _enrichment_timeout(
        self,
        deps: PipelineDeps,
        budget: RequestBudget,
        *,
        done: int,
        total: int,
        started: float,
        workers: int,
    ) -> LLMDeadlineExceeded:
        """Log ``layer_enrichment_timeout``; return the error to raise (same
        error as an admission refusal, so it maps to GENERATION_TIMEOUT)."""
        now = time.monotonic()
        log_event(
            logger, "layer_enrichment_timeout", trace_id=deps.run_id, level=logging.WARNING,
            pipeline=self.name.value, stage="enrich_layers",
            done_count=done, total_count=total, workers=workers,
            enrich_elapsed_ms=round((now - started) * 1000, 3),
            **budget.log_fields(now),
        )
        return LLMDeadlineExceeded(
            f"layer enrichment did not finish within the request budget ({done}/{total} layers done, "
            f"{max(0.0, budget.remaining(now)):.1f}s left, less than the "
            f"{budget.min_attempt_seconds:.0f}s kept for the generation; budget {budget.budget_seconds:.0f}s)",
            reason="admission",
            budget_seconds=budget.budget_seconds,
        )


def prepare_candidate(ctx: LayerUrlsContext, dsl: dict) -> dict:
    """Deterministic fixes on a fresh model response, before validation (the
    body of the ``postprocess_dsl`` stage). Works in place; returns ``dsl``."""
    inp, deps, logs = ctx.inp, ctx.deps, ctx.logs
    finalize_generated_dsl(dsl, inp, deps, logs)
    # One text shape from here on: validators and repairs read and
    # write the nested text block that is returned.
    finalize_text_blocks(dsl, logs)
    return dsl


def validate_candidate(ctx: LayerUrlsContext, dsl: dict, attempt: int, *, keep_order: bool,
                       found: List[dict], final: bool = False, strict_overlap: bool = False):
    """Validate one model response in place; returns None (the slot of a
    compile ``finalize_accepted_dsl`` could reuse: none is made here, the
    order check reads the DSL itself).

    ``keep_order`` restores and verifies the source order. SVG-removal
    and overlap warnings are appended to ``found``; ``final`` reports a crowded
    layout as a warning even while retries remain (the response is being
    returned); ``strict_overlap`` raises it even on the last attempt.
    A ``LayoutOverlapError`` / ``NoMotionError`` carries the repaired
    response (``candidate``) and ``list(found)`` (``candidate_warnings``).
    Not idempotent (text pivots): once per fresh response.
    """
    inp, deps, logs, run_id, run_dir = ctx.inp, ctx.deps, ctx.logs, ctx.run_id, ctx.run_dir
    layer_metas, debug = ctx.layer_metas, deps.debug
    check_overlap, max_attempts = ctx.check_overlap, ctx.max_attempts
    compiled = None
    # First, so no check, z restore or tie separation sees a layer
    # that is about to go.
    found.extend(drop_model_svg_layers(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline,
                                       attempt=attempt, user_urls=inp.layer_urls,
                                       text_specs=inp.text_layers))
    # Next, before any check reads the tree and before the order step: a
    # duplicate or missing id, a dangling or cyclic parent, a bad type is this
    # answer's own error (named as such, not as a dropped layer), never an
    # order problem an order fallback could accept without the order.
    validate_dsl_structure(dsl)
    normalized = normalize_animation_schema(dsl)
    if normalized:
        logs.append(f"  animation curves normalized: {len(normalized)}")
    restored = restore_empty_positions(dsl, layer_metas=layer_metas)
    if restored:
        logs.append(f"  positions restored (no new position animation generated): {restored}")
    # 1) user-asset URL slot must be exactly correct
    validate_user_assets(
        dsl,
        expected_urls=inp.layer_urls,
        require_all=True,
    )
    text_repairs = validate_text_layers(dsl, inp.text_layers)
    if text_repairs:
        log_event(logger, "text_layers_repaired", trace_id=run_id,
                  pipeline=ctx.pipeline, attempt=attempt, repairs=text_repairs)
        logs.append(f"  text layer style fields restored: {len(text_repairs)}")
        # An id repair may collide with another layer's id.
        validate_dsl_structure(dsl)
    # Once per response, before apply_rotations: model text anchors
    # are written from the box top-left, the origin is the baseline.
    convert_text_pivots(dsl, inp.text_layers, logs, trace_id=run_id,
                        pipeline=ctx.pipeline, attempt=attempt)
    order_report = []
    z_before = None
    if keep_order:
        if not ctx.preserve_source_layout:
            # An image id text_<x> would share a compiled refId with the
            # text x (img_<id> / img_text_<id>): renamed, as before. The
            # order check itself reads layer ids, not refIds.
            renamed = separate_text_ref_ids(dsl)
            if renamed:
                log_event(logger, "layer_ids_renamed", trace_id=run_id, pipeline=ctx.pipeline,
                          attempt=attempt, reason="text_ref_collision", renames=renamed)
                logs.append(f"  image layer ids clashing with text layer references renamed: {renamed}")
            z_before = layer_z_snapshot(dsl)
        order_report = restore_source_layer_order(dsl, layer_metas, source_layout=ctx.preserve_source_layout)
        log_event(
            logger, "source_layer_order_restored", trace_id=run_id,
            pipeline=ctx.pipeline, attempt=attempt, layers=order_report,
        )
    if ctx.preserve_source_layout:
        hidden_report = normalize_hidden_wait_resets(dsl)
        if hidden_report:
            log_event(logger, "hidden_wait_resets_normalized", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, changes=hidden_report)
            logs.append(f"  hidden wait segments made continuous (visible animation unchanged): {len(hidden_report)}")
        if debug and run_dir:
            write_json(run_dir / f"hidden_wait_attempt_{attempt}.json", hidden_report)
    jumps = bridge_value_jumps(dsl)
    if jumps:
        log_event(logger, "animation_jumps_bridged", trace_id=run_id,
                  pipeline=ctx.pipeline, attempt=attempt, changes=jumps)
        logs.append(f"  instant animation resets turned into 1-frame transitions: {len(jumps)}")
    validate_animation_schema(dsl)
    if keep_order:
        group_order_report = restore_source_group_order(dsl, order_report)
        if not ctx.preserve_source_layout and _needs_restructuring(group_order_report):
            # A static pure container is dissolved instead of a retry.
            dissolved = dissolve_static_groups(dsl, order_report)
            for row in dissolved:
                log_event(logger, "source_group_dissolved", trace_id=run_id, pipeline=ctx.pipeline,
                          attempt=attempt, **row)
            if dissolved:
                logs.append("  interleaved static groups dissolved (child positions unchanged): "
                            f"{[row['group_id'] for row in dissolved]}")
                group_order_report = restore_source_group_order(dsl, order_report)
        if group_order_report:
            log_event(logger, "source_group_order_checked", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, groups=group_order_report)
        if debug and run_dir:
            write_json(run_dir / f"source_group_order_attempt_{attempt}.json", group_order_report)
    if z_before is not None:
        slot_changes = keep_free_layer_slots(dsl, order_report, z_before)
        if slot_changes:
            log_event(logger, "free_layer_slots_kept", trace_id=run_id,
                      pipeline=ctx.pipeline, attempt=attempt, changes=slot_changes)
            logs.append(f"  layers without a source index moved in z along with the source layers: {len(slot_changes)}")
    if ctx.preserve_source_layout:
        layout_report = restore_source_anchor_positions(dsl, layer_metas)
        validate_animation_schema(dsl)
        log_event(
            logger, "source_anchor_positions_checked", trace_id=run_id,
            pipeline=ctx.pipeline, attempt=attempt, layers=layout_report,
            restored_count=sum(row["restored"] for row in layout_report),
        )
        if debug and run_dir:
            write_json(run_dir / f"source_layout_attempt_{attempt}.json", layout_report)
        corrected_ids = [row["layer_id"] for row in layout_report if row["restored"]]
        if corrected_ids:
            logs.append(f"  source layout anchor/position pairing corrected (relative motion kept): {corrected_ids}")
    # 2) any source=llm_svg layers also need to pass SVG safety/format check
    add_svg_namespaces(dsl, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt)
    validate_svg_assets(dsl, allow_mixed=True)
    validate_image_assets(dsl)
    # The source order as the renderer paints this DSL (no compile, with
    # or without a converter); ties are read as separate_tied_z will write them.
    if keep_order:
        validate_source_layer_order(dsl, order_report, source_layout=ctx.preserve_source_layout)
        log_event(
            logger, "source_layer_order_verified", trace_id=run_id,
            pipeline=ctx.pipeline, attempt=attempt,
            front_to_back=[row["layer_id"] for row in reversed(order_report)],
        )
        logs.append("  source order restored and verified on the DSL paint order")
    try:
        if check_overlap:
            # Last, so a fallback DSL has passed every other check.
            overlap_warning = _check_layout_overlap(
                dsl, layer_metas, inp, logs, run_id, ctx.pipeline, attempt=attempt,
                max_attempts=attempt if final else attempt + 1 if strict_overlap else max_attempts,
            )
            if overlap_warning is not None:
                found.append(overlap_warning)
        if deps.config.motion_check:
            # Last, so a still fallback has passed every other check.
            validate_has_motion(dsl)
    except (LayoutOverlapError, NoMotionError) as exc:
        # Raised after every other check and repair passed: the repaired
        # response and its warnings so far travel with the error.
        exc.candidate = dsl
        exc.candidate_warnings = list(found)
        raise
    return compiled


def finalize_accepted_dsl(ctx: LayerUrlsContext, dsl: dict, *, warnings: List[dict],
                          compiled: Optional[tuple]) -> LayerUrlsFinal:
    """Once on the accepted response, in place: layout-offset repair,
    rotation wrappers, tie separation, the source order re-check on the DSL,
    the compile (``compiled`` from the validation is reused while still
    valid) with its log line, ``observe_layer_order``. Appends to ``warnings``."""
    inp, deps, logs, run_id = ctx.inp, ctx.deps, ctx.logs, ctx.run_id
    layer_metas, check_overlap = ctx.layer_metas, ctx.check_overlap
    # The returned DSL went through order keeping (an order fallback
    # carries layer_order_unresolved).
    order_kept = ctx.preserve_order and not any(
        item.get("code") == "layer_order_unresolved" for item in warnings)

    # Layers whose anchor and position the model paired the wrong way (or
    # wrote in canvas coordinates inside a translated group) are shifted
    # onto their layer_positions, and layers written at their image's
    # pixel size are fitted to their box (KIWIBEAT_LAYOUT_OFFSET_MODE). Before
    # the rotation wrappers; a compile from inside the loop predates the
    # shifts, and an overlap warning is re-derived from the moved layout.
    corrected = repair_layout_offsets(dsl, inp, deps, logs, trace_id=run_id, pipeline=ctx.pipeline,
                                      layer_metas=layer_metas)
    if corrected:
        compiled = None
        warnings.append(layer_positions_corrected_warning(corrected, stage="postprocess"))
        if check_overlap:
            recheck_overlap_warnings(warnings, dsl, layer_metas, inp.text_layers,
                                     trace_id=run_id, pipeline=ctx.pipeline)

    # Last rewrite: caller-supplied initial rotations become null wrappers.
    # Everything above already validated the plain layers; an order-check
    # compile from inside the loop predates the wrappers, so redo it.
    rotation_report = apply_rotations(dsl, layer_metas, inp.text_layers)
    if rotation_report:
        clamp_report = clamp_rotated_layers(dsl, layer_metas, rotation_report)
        validate_animation_schema(dsl)
        compiled = None
        log_event(logger, "layer_rotations_applied", trace_id=run_id,
                  pipeline=ctx.pipeline, layers=rotation_report)
        logs.append("  initial layer rotations rewritten as null wrappers: "
                    f"{[row['layer_id'] for row in rotation_report if row.get('wrapped')]}")
        if clamp_report:
            log_event(logger, "layer_rotations_clamped", trace_id=run_id,
                      pipeline=ctx.pipeline, layers=clamp_report)
            moved = [f"{row['layer_id']}{row['shift']}" for row in clamp_report if row.get("shifted")]
            skipped = [f"{row['layer_id']}:{row['reason']}" for row in clamp_report if not row.get("shifted")]
            logs.append(f"  rotated layers without start_bbox moved back into the canvas: shifted {moved}"
                         + (f", not handled {skipped}" if skipped else ""))

    # Tied sibling z get distinct values in today's order (after the
    # wrappers, which carry the stacking); a compile from inside the loop
    # predates the new values, so redo it.
    tied_before = count_tied_layers(dsl)
    z_changes = separate_z_ties(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    if z_changes:
        compiled = None

    # Idempotent safety net (the block was added right after parsing); it
    # does not change the IR, so a compile from inside the loop stays valid.
    finalize_text_blocks(dsl, logs)

    # The source order on the DSL that is returned (after the offset repair,
    # the rotation wrappers and the tie separation), read from the DSL itself
    # (with or without a converter); a tie left between siblings that hold
    # sources is reported, since the renderer orders it by id.
    if ctx.preserve_source_layout:
        if z_changes:
            # As without the z separation: the in-loop check covers the rest.
            validate_source_layer_order(dsl, bound_source_rows(dsl, layer_metas), ties="reject")
    elif order_kept:
        try:
            validate_source_layer_order(dsl, bound_source_rows(dsl, layer_metas), source_layout=False, ties="reject")
        except LayerOrderError as exc:
            # Requested order only: return what we have, as without the field.
            warnings.append(layer_order_warning(stage="postprocess", reason="postprocess_conflict"))
            logs.append(f"  source order check failed after the post-processing; returned as stacked: {exc}")
            log_event(logger, "layer_order_unresolved", trace_id=run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, reason="postprocess_conflict", order_error=str(exc)[:500])

    conversion_started = time.monotonic()
    reused_compile = compiled is not None  # compiled during validation
    if deps.converter is None:
        # No converter: DSL only, no compile (the order was checked above).
        observe_layer_order(dsl, inp, trace_id=run_id, pipeline=ctx.pipeline, tied_before=tied_before)
        # Last step (core/bridge_compat.py), after every check.
        apply_bridge_compat(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
        return LayerUrlsFinal(lottie=None, reused_compile=reused_compile, conversion_started=conversion_started)
    if compiled is None:
        with logged_stage(
            logger, trace_id=run_id, pipeline=ctx.pipeline, stage="dsl_to_lottie",
        ):
            compiled = deps.converter.dsl_to_lottie(
                dsl,
                image_asset_mode=deps.config.lottie_image_mode,
                alpha_bleed=deps.config.alpha_bleed,
            )
    comp, lottie = compiled
    logs.append(
        f"DSL → IR → Lottie ok (layers={len(lottie.get('layers', []))}, "
        f"w={lottie.get('w')}, h={lottie.get('h')})"
    )
    # Observe-only; before write_output_artifacts publishes inline image URLs.
    observe_layer_order(dsl, inp, trace_id=run_id, pipeline=ctx.pipeline, tied_before=tied_before)
    apply_bridge_compat(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    return LayerUrlsFinal(lottie=lottie, reused_compile=reused_compile, conversion_started=conversion_started)


def initial_layer_metas(inp: AgentInput, layer_metas: Optional[List[LayerSplitResult]] = None
                        ) -> List[LayerSplitResult]:
    """Layer metas before any download or model call: ``layer_metas`` (a
    splitter's, updated in place), else one per ``layer_urls`` entry with its
    ``layer_positions`` box and ``layer_rotations`` angle. Each gets ``idx``,
    and with a box ``start_bbox`` (and ``rotated_bbox`` when rotated)."""
    metas = list(layer_metas or [])
    if not metas:
        metas = []
        for idx, url in enumerate(inp.layer_urls):
            rotation = inp.layer_rotations[idx] if idx < len(inp.layer_rotations) else 0.0
            metas.append(LayerSplitResult(
                url=url,
                bbox=inp.layer_positions[idx] if idx < len(inp.layer_positions) else None,
                extra={"rotation": float(rotation)} if rotation else {},
            ))

    for idx, meta in enumerate(metas):
        meta.extra.setdefault("idx", idx)
        if meta.bbox:
            meta.extra["start_bbox"] = list(meta.bbox)
            if meta.extra.get("rotation"):
                meta.extra["rotated_bbox"] = rotated_bounds(meta.bbox, meta.extra["rotation"])
    return metas


def build_prompts(prompts, inp: AgentInput, layer_metas: Optional[List[LayerSplitResult]], *,
                  auto_plan: bool = False, preserve_source_order: bool = False,
                  preserve_layer_order: bool = False) -> tuple:
    """``(system_prompt, user_message)`` sent to the model for ``inp`` and
    its enriched ``layer_metas`` (``run()``, ``kiwibeat prepare`` / ``enrich``)."""
    return prompts.build(
        PipelineName.WITH_LAYER_URLS,
        inp.text,
        layer_urls=list(inp.layer_urls),
        layer_metas=layer_metas,
        auto_plan=auto_plan,
        canvas_size=inp.canvas_size,
        duration_hint=inp.duration_hint,
        fps_hint=inp.fps_hint,
        preserve_source_order=preserve_source_order,
        preserve_layer_order=preserve_layer_order,
        text_layers=inp.text_layers,
    )


def note_failed_attempt(ctx: LayerUrlsContext, exc: ValidationError, dsl: dict, attempt: int) -> None:
    """Bookkeeping for a response that failed ``validate_candidate``: the
    input-layer coverage event and log line, and the caller texts dropped
    alongside dropped images (``exc.missing_text_ids``, read by the retry
    feedback)."""
    inp = ctx.inp
    # Counted on the DSL itself, so a drop masked by another error
    # (unknown URL, animation schema, ...) is still visible.
    coverage = input_layer_coverage(dsl, inp.layer_urls)
    log_event(logger, "attempt_input_layer_coverage", trace_id=ctx.run_id,
              pipeline=ctx.pipeline, attempt=attempt,
              error_type=type(exc).__name__, **coverage)
    missing = coverage["missing_count"]
    ctx.logs.append(f"  validation failed: {exc}"
                    + (f" (dropped layers {missing}/{len(inp.layer_urls)})" if missing else ""))
    if dropped_layer_indices(exc) and inp.text_layers:
        # The image check runs first: name dropped caller texts too.
        exc.missing_text_ids = missing_text_layer_ids(dsl, inp.text_layers)


class AttemptFallbacks:
    """Answers of failed attempts that may still be returned when no later
    attempt succeeds (``run()``; ``kiwibeat check --final`` with one answer).

    ``record`` keeps what a failed ``validate_candidate`` leaves behind;
    ``take`` (after the last attempt, or when no further model call is
    admitted) picks one and returns ``(dsl, warnings, compiled)``, or None.
    When ``take`` returns None, ``unordered_error`` (if set) is raised instead
    of the order error, as without ``preserve_layer_order``.
    """

    def __init__(self, ctx: LayerUrlsContext, *, order_by_request: bool):
        self.ctx = ctx
        self.order_by_request = order_by_request
        # Fully validated DSL whose only problem was a piled-up layout, with its
        # overlap error: returned (with a warning) if every later attempt fails,
        # never worse than before.
        self.overlap: Optional[tuple] = None
        # Fully validated DSL whose only problem was that nothing moves: the
        # last resort (a layout with motion is preferred), never worse than
        # before the check existed.
        self.motion: Optional[tuple] = None
        # (untouched response, attempt, error) of every response that broke
        # preserve_layer_order, earliest first: when no later attempt
        # succeeds, the earliest one that validates without order keeping is
        # returned with a warning, never worse than without the request field
        # (a worse retry never replaces a good earlier answer).
        self.orders: List[tuple] = []
        # Error of that response without order keeping, raised instead of the
        # order error when that was the last error (as without the field).
        self.unordered_error: Optional[Exception] = None

    def record(self, exc: Exception, dsl: dict, found: List[dict], pristine: Optional[dict],
               attempt: int) -> None:
        if isinstance(exc, LayoutOverlapError):
            self.overlap = (dsl, exc, list(found))
        if isinstance(exc, NoMotionError) and self.motion is None:
            self.motion = (dsl, list(found), exc)
        if isinstance(exc, LayerOrderError) and self.order_by_request:
            self.orders.append((pristine, attempt, exc))

    def take(self, exc: Exception, attempt: int, last_error: Optional[Exception]) -> Optional[tuple]:
        """``exc`` is the last attempt's error (or the refusal of a further
        attempt), ``last_error`` the last error seen."""
        if self.overlap is None:
            return self._take_order(exc, attempt, last_error) or self._take_motion(exc, attempt)
        ctx = self.ctx
        dsl, overlap_exc, overlap_found = self.overlap
        # compiled None: a later attempt may have compiled a different DSL
        warnings = overlap_found + [layout_overlap_warning(overlap_exc.report, stage="validate_dsl",
                                                           reason="later_attempt_failed")]
        ctx.logs.append(f"  attempt {attempt} failed ({type(exc).__name__}); falling back to the earlier DSL "
                        "whose only problem was overlapping layers")
        log_event(logger, "layout_overlap_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt, reason="later_attempt_failed",
                  error_type=type(exc).__name__)
        return dsl, warnings, None

    def _take_order(self, exc: Exception, attempt: int, last_error: Optional[Exception]) -> Optional[tuple]:
        """Earliest first, in two passes: an answer that validates
        without order keeping and without any downgrade; then one whose
        crowded layout is reported as a warning."""
        crowded = []
        while self.orders:
            item = self.orders.pop(0)
            outcome = self._try_order(exc, attempt, last_error, *item, final=False)
            if outcome == "crowded":
                crowded.append(item)
            elif outcome:
                return outcome
        for item in crowded:
            outcome = self._try_order(exc, attempt, last_error, *item, final=True)
            if isinstance(outcome, tuple):
                return outcome
        return None

    def _try_order(self, exc: Exception, attempt: int, last_error: Optional[Exception], raw: dict,
                   order_attempt: int, order_exc: Exception, *, final: bool):
        """``(dsl, warnings, compiled)`` when the answer is taken; ``"crowded"``
        (``final`` False) when its only problem is a crowded layout; else None."""
        ctx = self.ctx
        # By the failure kind of the last attempt: every attempt broke the
        # order, or a later one failed otherwise (``exc`` is the last
        # attempt's error, ``order_exc`` the error of this earlier answer).
        reason = "attempts_exhausted" if isinstance(exc, LayerOrderError) else "later_attempt_failed"
        order_warning = layer_order_warning(stage="validate_dsl", reason=reason)
        candidate = copy.deepcopy(raw)
        found: List[dict] = []
        try:
            with logged_stage(logger, trace_id=ctx.run_id, pipeline=ctx.pipeline, stage="validate_dsl",
                              attempt=order_attempt, keep_order=False):
                checked = validate_candidate(ctx, candidate, order_attempt, keep_order=False, final=final,
                                             strict_overlap=not final, found=found)
        except LayoutOverlapError:
            return "crowded"
        except NoMotionError as still_exc:
            # A still answer stays the last resort, as without the field.
            if self.motion is None:
                self.motion = (candidate, found + [order_warning], still_exc)
            return None
        except Exception as fallback_exc:
            log_event(logger, "layer_order_fallback_failed", trace_id=ctx.run_id, level=logging.WARNING,
                      pipeline=ctx.pipeline, attempt=order_attempt,
                      error_type=type(fallback_exc).__name__, error_message=str(fallback_exc)[:500])
            if order_exc is last_error:
                self.unordered_error = fallback_exc
            return None
        ctx.logs.append(f"  attempt {order_attempt} did not keep the input layer order; returned as without "
                        "preserve_layer_order")
        log_event(logger, "layer_order_unresolved", trace_id=ctx.run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt, order_attempt=order_attempt, reason=reason,
                  error_type=type(exc).__name__, order_error=str(order_exc)[:500])
        return candidate, found + [order_warning], checked

    def _take_motion(self, exc: Exception, attempt: int) -> Optional[tuple]:
        if self.motion is None:
            return None
        ctx = self.ctx
        dsl, still_warnings, still_exc = self.motion
        # compiled None: a later attempt may have compiled a different DSL
        reason = "attempts_exhausted" if isinstance(exc, NoMotionError) else "later_attempt_failed"
        warnings = still_warnings + [animation_missing_warning(still_exc.layer_count, stage="validate_dsl",
                                                               reason=reason)]
        ctx.logs.append(f"  attempt {attempt} gave no animation ({type(exc).__name__}); returning the still picture "
                        "with an animation_missing warning")
        log_event(logger, "animation_missing_returned", trace_id=ctx.run_id, level=logging.WARNING,
                  pipeline=ctx.pipeline, attempt=attempt, reason=reason,
                  error_type=type(exc).__name__, layer_count=still_exc.layer_count)
        return dsl, warnings, None


@dataclass
class RetryFeedback:
    """What a retry after ``last_error`` adds to the user message (``text``,
    ``""`` for none) and the parts it was built from (for the retry log)."""

    text: str
    dropped: List[int]
    missing_texts: List[str]
    overlap: str
    motion: str
    error: str
    source_layout: bool


def retry_feedback(ctx: LayerUrlsContext, last_error: Optional[Exception]) -> RetryFeedback:
    """The diagnostic ``run()`` appends to the user message on the attempt
    after ``last_error`` (``kiwibeat check`` reports the same text)."""
    inp, deps = ctx.inp, ctx.deps
    dropped = dropped_layer_indices(last_error)
    missing_texts = list(getattr(last_error, "missing_text_ids", None) or []) if dropped else []
    dropped_text = (dropped_layer_feedback(dropped)
                    + missing_text_layer_feedback(missing_texts, len(inp.text_layers or ()))
                    if dropped else "")
    overlap_text = layout_overlap_feedback(last_error)
    motion_text = no_motion_feedback(last_error)
    # A source-layout split keeps its own retry wording; every other
    # request, with or without preserve_layer_order, gets the same feedback
    # (an order error is named like any other validation error).
    source_layout_feedback = ctx.preserve_source_layout
    error_text = ("" if source_layout_feedback or dropped or overlap_text or motion_text
                  else validation_error_feedback(last_error))
    text = ""
    if source_layout_feedback and isinstance(last_error, ValidationError):
        text = (
            retry_text.SOURCE_LAYOUT_RETRY_HEADER
            + model_feedback_text(last_error)[:1000]
            + ("\n" + dropped_text if dropped else "")
            + ("\n" + motion_text if motion_text else "")
            + retry_text.SOURCE_LAYOUT_RETRY_CLOSING
            + (retry_text.SOURCE_LAYOUT_REPEAT_WITH_SVG
               if getattr(deps.config, "allow_llm_svg", False)
               else retry_text.SOURCE_LAYOUT_REPEAT)
            + retry_text.SOURCE_LAYOUT_RECHECK
        )
    elif dropped or overlap_text or motion_text:
        text = (
            retry_text.LAYERS_RETRY_HEADER
            + (dropped_text if dropped else "")
            + overlap_text
            + motion_text
            + retry_text.LAYERS_RETRY_CLOSING
        )
    elif error_text:
        text = error_text
    return RetryFeedback(text=text, dropped=dropped, missing_texts=missing_texts, overlap=overlap_text,
                         motion=motion_text, error=error_text, source_layout=source_layout_feedback)


def _check_layout_overlap(
    dsl: dict,
    layer_metas: List[LayerSplitResult],
    inp: AgentInput,
    logs: List[str],
    run_id: str,
    pipeline: str,
    *,
    attempt: int,
    max_attempts: int,
) -> Optional[dict]:
    """Raise ``LayoutOverlapError`` for piled-up model layouts while retries remain.

    On the last attempt a violation is only logged (``layout_overlap_unresolved``)
    and returned as a caller-facing warning: a slightly crowded animation is
    better than a failed request.
    """
    try:
        report = check_layout_overlap(dsl, layer_metas, inp.text_layers)
    except Exception as exc:  # advisory check: a geometry bug must never fail the request
        log_event(logger, "layout_overlap_check_failed", trace_id=run_id, level=logging.WARNING,
                  pipeline=pipeline, attempt=attempt,
                  error_type=type(exc).__name__, error_message=str(exc))
        return None
    log_event(logger, "layout_overlap_checked", trace_id=run_id, pipeline=pipeline,
              attempt=attempt, **report.log_fields())
    if not report.violations:
        return None
    if attempt < max_attempts:
        raise LayoutOverlapError(report)
    logs.append("  layer overlap not resolved within the retries (off-canvas check included); "
                "returned with the current layout: " + "; ".join(violation_text(row) for row in report.violations[:6]))
    log_event(logger, "layout_overlap_unresolved", trace_id=run_id, level=logging.WARNING,
              pipeline=pipeline, attempt=attempt, reason="attempts_exhausted",
              violations=report.log_fields()["violations"])
    return layout_overlap_warning(report, stage="validate_dsl", reason="attempts_exhausted")


def validation_error_feedback(exc: Optional[Exception]) -> str:
    """Retry text naming the previous attempt's error, or ``""``.

    Without it a plain validation or JSON error was retried with the
    identical prompt and the model replayed the identical answer (format
    failures then repeat the same error on the second attempt). A truncated
    response gets no text: the cause is length,
    not a mistake the model can correct.
    """
    if isinstance(exc, LLMSchemaError):
        if getattr(exc, "truncated", False):
            return ""
        return (retry_text.INVALID_JSON_HEADER
                + model_feedback_text(exc)[:300]
                + retry_text.INVALID_JSON_CLOSING)
    if isinstance(exc, ValidationError):
        return (retry_text.VALIDATION_ERROR_HEADER
                + model_feedback_text(exc)[:600]
                + retry_text.VALIDATION_ERROR_CLOSING)
    return ""

@dataclass
class _LayerEnrichResult:
    extra: dict = field(default_factory=dict)
    logs: List[str] = field(default_factory=list)
    summary_status: dict = field(default_factory=dict)
    llm_meta: dict = field(default_factory=dict)


def _enrich_one_layer(
    deps: PipelineDeps,
    idx: int,
    meta: LayerSplitResult,
    *,
    detailed: bool,
    deadline_monotonic: Optional[float] = None,
) -> _LayerEnrichResult:
    """Size read + vision summary for one layer (``_measure_layer``, then
    ``_summarize_layer``); never raises.

    Only reads ``meta``; the caller applies ``extra`` in index order. The
    ``llm`` metadata is captured in the worker thread right after its own
    calls (``LLMClient.last_call_meta`` is per thread). With
    ``deadline_monotonic`` the download and the vision call(s) end by then
    (a failure past it is logged like any other enrichment failure).
    """
    result = _LayerEnrichResult()
    # Only forwarded when False, so stubs of _measure_layer keep their call shape.
    file_kwargs = {} if getattr(deps.config, "allow_file_urls", True) else {"allow_file_urls": False}
    try:
        size = _measure_layer(idx, meta, result, deadline_monotonic=deadline_monotonic, **file_kwargs)
        _summarize_layer(deps, idx, meta, size, result, detailed=detailed, deadline_monotonic=deadline_monotonic)
        result.llm_meta = llm_call_metadata(deps.llm)
    except Exception as exc:  # pragma: no cover - defensive: keep other layers going
        result.logs.append(f"  layer[{idx}] enrichment failed: {type(exc).__name__}: {exc}")
    return result


def _measure_layer(
    idx: int,
    meta: LayerSplitResult,
    result: _LayerEnrichResult,
    *,
    deadline_monotonic: Optional[float] = None,
    allow_file_urls: bool = True,
):
    """Local measurement of one layer (download, pixel size, alpha bbox,
    aspect ratio, ``rotated_size``) into ``result.extra``; no model call.
    ``allow_file_urls=False`` refuses a ``file://`` layer URL.

    Returns the ``_read_image_size`` result (its ``content`` feeds the
    summary preview), or None when the read failed; a failure is logged in
    ``result.logs``.
    """
    size = None
    # Only forwarded when set, so stubs of the callees keep their call shape.
    deadline_kwargs = {} if deadline_monotonic is None else {"deadline_monotonic": deadline_monotonic}
    if not allow_file_urls:
        deadline_kwargs["allow_file_urls"] = False
    try:
        size = _read_image_size(meta.url, **deadline_kwargs)
        width, height = size
        result.extra["image_width"] = width
        result.extra["image_height"] = height
        crop = getattr(size, "alpha_bbox", None)
        if crop:
            # Not shown in the prompt; layout_overlap crops footprints to it.
            result.extra["alpha_bbox"] = list(crop)
        result.extra["aspect_ratio"] = round(width / height, 4) if height else None
        if meta.extra.get("rotation") and not meta.bbox:
            # No caller layout: tell the model how much room the tilted image needs.
            result.extra["rotated_size"] = rotated_bounds([0, 0, width, height], meta.extra["rotation"])[2:]
    except Exception as exc:
        result.logs.append(f"  layer[{idx}] size read failed: {type(exc).__name__}: {exc}")
    return size


def _summarize_layer(
    deps: PipelineDeps,
    idx: int,
    meta: LayerSplitResult,
    size,
    result: _LayerEnrichResult,
    *,
    detailed: bool,
    deadline_monotonic: Optional[float] = None,
) -> None:
    """Vision summary of one layer into ``result`` (skipped when the meta's
    summary is locked); a transparent image is shown on a contrasting
    preview built from ``size.content``. Failures are logged in ``result.logs``.
    """
    # Only forwarded when set, so stubs of the callees keep their call shape.
    deadline_kwargs = {} if deadline_monotonic is None else {"deadline_monotonic": deadline_monotonic}
    if not meta.extra.get("summary_locked"):
        preview = None
        content = getattr(size, "content", None) if size is not None else None
        if content:
            try:
                # Transparent artwork is shown to the vision model on a
                # contrasting background (white text is invisible on white).
                preview = preview_from_bytes(content)
            except Exception as exc:
                result.logs.append(f"  layer[{idx}] summary preview failed, the original image is used: "
                                   f"{type(exc).__name__}: {exc}")
        try:
            # Ref-image metas get the same budget + retry but no text
            # transcription, unless the splitter asks for it (otherwise it
            # supplies the text layers itself).
            summary = _summarize_layer_image(
                deps, meta.url,
                detailed=detailed,
                status=result.summary_status,
                layer_index=idx,
                preview=preview,
                **deadline_kwargs,
            )
            if summary:
                result.extra["summary"] = summary
        except Exception as exc:
            result.logs.append(f"  layer[{idx}] summary failed: {type(exc).__name__}: {exc}")


def _input_to_dict(inp: AgentInput, metas: Optional[List[LayerSplitResult]]) -> dict:
    return {
        "text": inp.text,
        "ref_image_url": inp.ref_image_url,
        "use_ref_splitter": inp.use_ref_splitter,
        "layer_urls": list(inp.layer_urls),
        "layer_positions": [list(pos) if pos else None for pos in inp.layer_positions],
        "layer_rotations": list(inp.layer_rotations),
        "text_layers": [dict(spec) for spec in inp.text_layers],
        "duration_hint": inp.duration_hint,
        "fps_hint": inp.fps_hint,
        "canvas_size": list(inp.canvas_size) if inp.canvas_size else None,
        "preserve_layer_order": inp.preserve_layer_order,
        "output_format": inp.output_format.value,
        "parent_run_id": inp.parent_run_id,
        "layer_metas": [
            {
                "url": m.url,
                "role_hint": m.role_hint,
                "bbox": list(m.bbox) if m.bbox else None,
                "extra": dict(m.extra),
            }
            for m in (metas or [])
        ],
    }


class _ImageSize(tuple):
    """``(width, height)`` that also carries the alpha bbox measured from the same
    bytes and the raw ``content`` (reused for the vision-summary preview)."""

    alpha_bbox: Optional[List[int]] = None
    content: Optional[bytes] = None


_IMAGE_FETCH_TIMEOUT = (10.0, 60.0)
# A socket timeout clamped to the deadline can fire slightly before it.
_DEADLINE_SLACK_SECONDS = 1.0
_DOWNLOAD_ABORTED = "layer image download aborted: past the request deadline"


def _read_image_size(
    url: str, *, deadline_monotonic: Optional[float] = None, allow_file_urls: bool = True,
) -> tuple[int, int]:
    """Pixel size of ``url``; the result also exposes ``alpha_bbox`` ([x, y, w, h]
    of pixels with alpha > 16) read from the same download, or ``None``.

    With ``deadline_monotonic`` the timeouts are clamped to the time left and
    the body read is aborted at the deadline (``TimeoutError``). A ``file://``
    URL is read locally (at most 64 MiB); ``allow_file_urls=False`` refuses it
    (``ValueError``).
    """
    import requests
    from PIL import Image

    if is_file_url(url):
        if not allow_file_urls:
            raise ValueError(f"file:// URLs are not allowed by this configuration: {url}")
        content = read_file_url(url, MAX_LOCAL_IMAGE_BYTES)
    elif deadline_monotonic is None:
        resp = requests.get(url, timeout=_IMAGE_FETCH_TIMEOUT)
        resp.raise_for_status()
        content = resp.content
    else:
        now = time.monotonic()
        timeout = clamp_timeout(_IMAGE_FETCH_TIMEOUT, deadline_monotonic, now=now)
        resp = requests.get(url, timeout=timeout, stream=True)
        watchdog = ResponseWatchdog(resp, deadline_monotonic, now=now)
        try:
            resp.raise_for_status()
            content = resp.content
        except Exception as exc:
            # The watchdog cut it, or the read timeout clamped to the deadline fired.
            if watchdog.stop() or time.monotonic() >= deadline_monotonic - _DEADLINE_SLACK_SECONDS:
                raise TimeoutError(_DOWNLOAD_ABORTED) from exc
            raise
        finally:
            resp.close()
        if watchdog.stop():  # possibly cut short: never decoded
            raise TimeoutError(_DOWNLOAD_ABORTED)
    with Image.open(BytesIO(content)) as image:
        size = _ImageSize(image.size)
        size.content = content
        try:
            size.alpha_bbox = alpha_bbox(image)
        except Exception:  # pragma: no cover - a broken alpha read never fails the size read
            size.alpha_bbox = None
        return size


_SUMMARY_TRUNCATED_REASONS = {"length", "max_tokens"}
_SUMMARY_MAX_CHARS = 400


def _summarize_layer_image(
    deps: PipelineDeps,
    url: str,
    *,
    detailed: bool = True,
    status: Optional[dict] = None,
    layer_index: Optional[int] = None,
    preview: Optional[SummaryPreview] = None,
    deadline_monotonic: Optional[float] = None,
) -> str:
    """One-line visual summary for a layer image.

    Every call uses a budget large enough that provider reasoning tokens cannot
    eat the answer, and a ``finish_reason=length`` or empty answer is retried
    once. ``detailed`` (direct layer_urls requests) additionally asks for a
    verbatim transcription of baked-in text; ref-image metas skip it because
    the splitter already supplies text layers (summary_locked) and keep the
    short sentence (first line only). ``status`` (optional) receives
    ``finish_reason``/``truncated``/``summary_bg``/``image_fallback``.

    ``preview`` (transparent images) replaces the URL with a composited
    ``data:`` URL and tells the model the background is not part of the asset;
    if that call raises, the original URL is tried once more
    (``layer_summary_image_fallback``).
    """
    status = status if status is not None else {}
    if detailed:
        system_prompt, user_prompt = DETAILED_SYSTEM, DETAILED_USER
    else:
        system_prompt, user_prompt = SHORT_SYSTEM, SHORT_USER

    image_ref = preview.data_url if preview is not None else url
    note = prompt_note(preview) if preview is not None else ""
    if preview is not None:
        status["summary_bg"] = preview.background_hex

    # Only forwarded when set (LLM stubs); the client clamps and cuts at it.
    deadline_kwargs = {} if deadline_monotonic is None else {"deadline_monotonic": deadline_monotonic}

    def call(ref: str, prompt: str) -> str:
        return deps.llm.generate_text(
            system_prompt,
            prompt,
            mode_hint=PipelineName.WITH_LAYER_URLS,
            max_tokens=1024,
            task="general",
            image_url=ref,
            **deadline_kwargs,
        )

    summary = ""
    finish_reason: Optional[str] = None
    for attempt in (1, 2):
        try:
            try:
                text = call(image_ref, user_prompt + note)
            except Exception as exc:
                if image_ref == url:
                    raise
                # The provider may reject the composited data URL: original URL once.
                log_event(
                    logger,
                    "layer_summary_image_fallback",
                    trace_id=deps.run_id or "",
                    level=logging.WARNING,
                    layer_index=layer_index,
                    layer_url=url,
                    attempt=attempt,
                    error_type=type(exc).__name__,
                    error_message=str(exc)[:300],
                    **preview.log_fields(),
                )
                image_ref, note = url, ""
                status.update(summary_bg=None, image_fallback=True)
                text = call(image_ref, user_prompt)
        except Exception:
            # Retry failure keeps the first (truncated) answer when there is one.
            if attempt == 1 or not summary:
                raise
            break
        candidate = _single_line_summary(text) if detailed else _first_line(text)
        finish_reason = _last_finish_reason(deps.llm)
        if candidate:
            summary = candidate
        if candidate and finish_reason not in _SUMMARY_TRUNCATED_REASONS:
            status.update(finish_reason=finish_reason, truncated=False, attempts=attempt)
            return summary
    status.update(finish_reason=finish_reason, truncated=True, attempts=2)
    log_event(
        logger,
        "layer_summary_degraded",
        trace_id=deps.run_id or "",
        level=logging.WARNING,
        layer_index=layer_index,
        layer_url=url,
        finish_reason=finish_reason,
        chars=len(summary),
    )
    return summary


def _last_finish_reason(llm) -> Optional[str]:
    reason = llm_call_metadata(llm).get("finish_reason")
    return str(reason).lower() if reason else None


def _first_line(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[0][:_SUMMARY_MAX_CHARS] if lines else ""


def _single_line_summary(text: str) -> str:
    """Join model lines so the trailing text-transcription clause survives a line break."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return ""
    out = lines[0]
    for line in lines[1:]:
        out += line if line[0] in "；;，," else "；" + line
    return out[:_SUMMARY_MAX_CHARS]
