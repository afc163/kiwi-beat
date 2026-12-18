"""Text-only pipeline. LLM produces a DSL with all source=llm_svg layers."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from ..deadline import request_budget
from ..core.bridge_compat import apply_bridge_compat
from ..core.errors import LLMSchemaError, ValidationError
from ..core.io_utils import make_run_dir, write_json, write_text
from ..observability import PipelineLog, llm_call_metadata, log_event, logged_stage
from ..core.types import AgentInput, AgentOutput, PipelineName
from ..core.validators.animation_schema import bridge_value_jumps, normalize_animation_schema, validate_animation_schema
from ..core.validators.image_assets import validate_image_assets
from ..core.validators.structure import validate_dsl_structure
from ..core.validators.svg_assets import validate_svg_assets
from .base import PipelineDeps
from .postprocessing import (
    add_svg_namespaces,
    convert_text_pivots,
    finalize_generated_dsl,
    finalize_text_blocks,
    separate_z_ties,
    without_layer_asset_sources,
    write_output_artifacts,
)

logger = logging.getLogger(__name__)


@dataclass
class TextOnlyContext:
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


@dataclass
class TextOnlyFinal:
    """What ``run()`` needs after ``finalize_accepted_dsl``."""

    lottie: Optional[dict]  # None: no converter, nothing compiled
    conversion_started: float


class TextOnlyPipeline:
    name = PipelineName.TEXT_ONLY

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        budget = request_budget(deps.config, pipeline_started=time.monotonic())
        run_id = deps.run_id or "text_only"
        logs: List[str] = PipelineLog(logger, run_id, self.name.value)
        debug = deps.debug
        run_dir = None
        if debug:
            run_dir = make_run_dir(deps.config.output_root, label=inp.text[:24] or "text_only")
            write_json(run_dir / "input.json", _input_to_dict(inp))
        run_dir = deps.configure_sse_debug(inp, run_dir)

        system_prompt, user_message = build_prompts(deps.prompts, inp)
        prompt_text = "=== SYSTEM ===\n" + system_prompt + "\n\n=== USER ===\n" + user_message
        if debug and run_dir:
            write_text(run_dir / "prompt.txt", prompt_text)

        max_attempts = 1 + max(0, deps.config.validation_retries)
        last_error: Exception | None = None
        dsl: dict | None = None
        ctx = TextOnlyContext(inp=inp, deps=deps, logs=logs, run_id=run_id, run_dir=run_dir,
                              pipeline=self.name.value)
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
                user_message_chars=len(user_message),
            )
            try:
                kwargs = {"mode_hint": self.name, "deadline_monotonic": budget.deadline}
                if inp.ref_image_url:
                    kwargs["image_url"] = inp.ref_image_url
                dsl = deps.llm.generate_dsl(system_prompt, user_message, **kwargs)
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
                dsl = prepare_candidate(ctx, dsl)

            if debug and run_dir:
                write_json(run_dir / f"dsl_attempt_{attempt}.json", dsl)
            try:
                with logged_stage(
                    logger,
                    trace_id=run_id,
                    pipeline=self.name.value,
                    stage="validate_dsl",
                    attempt=attempt,
                ):
                    validate_candidate(ctx, dsl, attempt)
            except ValidationError as exc:
                last_error = exc
                logs.append(f"  DSL validation failed: {exc}")
                if attempt < max_attempts:
                    continue
                raise
            logs.append("  animation schema + asset checks passed")
            break
        assert dsl is not None  # mypy hint
        final = finalize_accepted_dsl(ctx, dsl)
        lottie, conversion_started = final.lottie, final.conversion_started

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
                              started=conversion_started, now=time.monotonic())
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
        )


def build_prompts(prompts, inp: AgentInput) -> tuple:
    """``(system_prompt, user_message)`` sent to the model for ``inp``
    (``run()`` and ``kiwibeat prepare``)."""
    return prompts.build(
        PipelineName.TEXT_ONLY,
        inp.text,
        canvas_size=inp.canvas_size,
        duration_hint=inp.duration_hint,
        fps_hint=inp.fps_hint,
    )


def prepare_candidate(ctx: TextOnlyContext, dsl: dict) -> dict:
    """Deterministic fixes on a fresh model response, before validation (the
    body of the ``postprocess_dsl`` stage). Works in place; returns ``dsl``."""
    inp, deps, logs = ctx.inp, ctx.deps, ctx.logs
    finalize_generated_dsl(
        dsl, inp, deps, logs, resolve_images=inp.enable_retrieval,
    )
    # Same text shape as the layered pipelines from here on.
    finalize_text_blocks(dsl, logs)
    return dsl


def validate_candidate(ctx: TextOnlyContext, dsl: dict, attempt: int) -> None:
    """Checks and repairs of one prepared response, in place (the body of the
    ``validate_dsl`` stage). Raises ``ValidationError``. Not idempotent (text
    pivots): once per fresh response."""
    logs, run_id = ctx.logs, ctx.run_id
    # Ids, parent tree, types and basic fields: once caught only by the compile.
    validate_dsl_structure(dsl)
    normalized = normalize_animation_schema(dsl)
    if normalized:
        logs.append(f"  animation curves normalized: {len(normalized)}")
    jumps = bridge_value_jumps(dsl)
    if jumps:
        log_event(logger, "animation_jumps_bridged", trace_id=run_id,
                  pipeline=ctx.pipeline, attempt=attempt, changes=jumps)
        logs.append(f"  instant animation resets turned into 1-frame transitions: {len(jumps)}")
    validate_animation_schema(dsl)
    validate_image_assets(dsl)
    # On the returned DSL: the check below runs on a filtered copy.
    add_svg_namespaces(dsl, trace_id=run_id, pipeline=ctx.pipeline, attempt=attempt)
    svg_dsl = without_layer_asset_sources(dsl, {"retrieved"})
    validate_svg_assets(svg_dsl, allow_mixed=False)
    # Once per response: text anchors the model wrote from the box
    # top-left move to the align point x baseline origin.
    convert_text_pivots(dsl, (), logs, trace_id=run_id,
                        pipeline=ctx.pipeline, attempt=attempt)


def finalize_accepted_dsl(ctx: TextOnlyContext, dsl: dict) -> TextOnlyFinal:
    """Once on the accepted response: last rewrites, then the compile and its
    log line. Works in place on ``dsl``."""
    deps, logs, run_id = ctx.deps, ctx.logs, ctx.run_id
    finalize_text_blocks(dsl, logs)  # idempotent safety net
    # Last rewrite before the compile: tied sibling z get distinct values.
    separate_z_ties(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)

    # Final IR/Lottie sanity check
    conversion_started = time.monotonic()
    if deps.converter is None:  # no converter: DSL only, nothing to compile
        # Last step (core/bridge_compat.py), after every check.
        apply_bridge_compat(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
        return TextOnlyFinal(lottie=None, conversion_started=conversion_started)
    with logged_stage(
        logger, trace_id=run_id, pipeline=ctx.pipeline, stage="dsl_to_lottie",
    ):
        comp, lottie = deps.converter.dsl_to_lottie(
            dsl,
            image_asset_mode=deps.config.lottie_image_mode,
            alpha_bleed=deps.config.alpha_bleed,
        )
    logs.append(
        f"DSL → IR → Lottie ok (layers={len(lottie.get('layers', []))}, w={lottie.get('w')}, h={lottie.get('h')})"
    )
    apply_bridge_compat(dsl, deps, logs, trace_id=run_id, pipeline=ctx.pipeline)
    return TextOnlyFinal(lottie=lottie, conversion_started=conversion_started)


def _input_to_dict(inp: AgentInput) -> dict:
    return {
        "text": inp.text,
        "ref_image_url": inp.ref_image_url,
        "use_ref_splitter": inp.use_ref_splitter,
        "layer_urls": list(inp.layer_urls),
        "duration_hint": inp.duration_hint,
        "fps_hint": inp.fps_hint,
        "canvas_size": list(inp.canvas_size) if inp.canvas_size else None,
        "output_format": inp.output_format.value,
        "parent_run_id": inp.parent_run_id,
    }
