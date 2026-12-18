"""``kiwibeat check``: run, on a DSL a model or a person wrote, exactly what
one attempt of ``generate``'s loop runs on the model's answer, then
(optionally) design-bridge's validation.

The pipeline's context is rebuilt from ``kiwibeat prepare``'s folder (never
calling a model); then ``prepare_candidate`` -> ``validate_candidate`` ->
``finalize_accepted_dsl`` of that pipeline, the output step of ``generate``
(embedded images stored as files) and its text-block safety net. Every run
starts from the raw input file, which is never modified.

Without ``--final`` the answer is checked as a non-last attempt: problems
``generate`` would retry (a crowded layout, nothing moving, the requested
layer order not kept, a particle edit out of its bounds, ...) are errors.
With ``--final`` it is checked as the last attempt: those are downgraded the
way the service loop does when no retry follows (``WithLayerUrlsPipeline.run``
/ ``AttemptFallbacks``; ``WithParticleEffectsPipeline.run`` /
``ParticleAttempts.give_up``: the order fallback and the clamps). A targeted
layer edit (``edit_layers``) has no downgrade: its last attempt raises.

A targeted edit is spliced as ``generate`` splices it: only the target
layers' editable fields of the answer are copied onto base'
(``base_dsl.json``); everything else stays as it is there. A code-only edit
(``code_only`` in ``context.json``: no instruction, only meta overrides and
replacement images) has no answer: ``check`` runs without ``--input`` and
applies the edit itself (``apply_code_only_edit``).

Prints one JSON object on stdout:

- success (exit 0): ``{"ok": true, "dsl": "<abs output>", "pipeline",
  "warnings", "bridge": {"checked": true, "warnings"} | {"checked": false,
  "reason"}}``;
- failure (exit 1): ``{"ok": false, "error_code", "error_stage", "retryable",
  "error_message", "model_feedback", "soft"[, "error_detail", "bridge"]}``;
  nothing is written and a stale file at ``--output`` is removed.
  ``model_feedback`` is the diagnostic for the model (what ``generate``'s
  retry would send); ``soft`` is true when ``--final`` would accept the
  answer with warnings instead.
"""

from __future__ import annotations

import argparse
import copy
import logging
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .. import bridge
from .. import context as ctxfile
from ..config import load_config
from ..core.errors import LLMSchemaError, RenderError, RouterError, ValidationError, model_feedback_text
from ..core.image_resources import ImageResources
from ..core.particle_contract import is_clampable_particle_error
from ..core.response_warnings import layer_order_warning
from ..core.types import AgentInput, OutputFormat, PipelineName
from ..core.validators.layout_overlap import LayoutOverlapError, needs_check
from ..core.validators.motion import NoMotionError
from ..core.validators.particle_edit_guard import ParticleEditGuard, has_particle_layers
from ..core.validators.source_layer_order import LayerOrderError
from ..core.validators.text_blocks import normalize_text_blocks
from ..llm.client import LLMClient
from ..observability import PipelineLog, logged_stage
from ..pipelines import edit_dsl, edit_layers, text_only
from ..pipelines import with_layer_urls as wlu
from ..pipelines import with_particle_effects as wpe
from ..pipelines.base import PipelineDeps
from ..pipelines.postprocessing import write_output_artifacts
from ..storage.local import LocalImageStore

logger = logging.getLogger(__name__)

# One answer is one attempt; its number only appears in logs.
_ATTEMPT = 1
# The only errors the last attempt of the with-layers loop can turn into
# warnings (AttemptFallbacks; a crowded layout is not raised at all there).
_DOWNGRADED = (LayoutOverlapError, NoMotionError, LayerOrderError)


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "check",
        help="check and post-process a hand-written (or model-written) DSL against a prepared context",
        description=(
            "Run every check and repair `generate` runs on a model answer, on --input (a raw DSL "
            "written for the context of `kiwibeat prepare`), and write the result to --output. "
            "On failure nothing is written; fix the input and run again. Use --final on the last "
            "try: problems that would otherwise be retried are then accepted with warnings (particle "
            "edits out of their bounds are clamped). A code-only edit context needs no --input."
        ),
    )
    parser.add_argument("--context", required=True, help="folder written by `kiwibeat prepare`")
    parser.add_argument("--input", help="raw DSL JSON file (never modified); left out only for a code-only "
                                        "edit context")
    parser.add_argument("--output", required=True, help="where to write the checked DSL")
    parser.add_argument("--final", action="store_true",
                        help="check as the last attempt (downgrade retryable problems to warnings)")
    parser.add_argument("--no-bridge", action="store_true",
                        help="skip the design-bridge validation (Node)")
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    with ctxfile.command_logging(args.verbose):
        result = check(Path(args.context), Path(args.input) if args.input else None, Path(args.output),
                       final=bool(args.final), use_bridge=not args.no_bridge)
    ctxfile.emit(result)
    return 0 if result.get("ok") else 1


def check(folder: Path, input_path: Optional[Path], output_path: Path, *, final: bool = False,
          use_bridge: bool = True) -> Dict[str, Any]:
    """The ``check`` command without the printing; returns its JSON object.
    ``input_path`` is None only for a code-only edit context."""
    try:
        folder = folder.resolve()
        output_path = output_path.resolve()
        if input_path is not None and output_path == input_path.resolve():
            raise RouterError("--output must not be the --input file (the input is never modified)")
        if output_path.is_dir():
            raise RouterError(f"--output {output_path} is a folder")
        if output_path.exists() or output_path.is_symlink():
            output_path.unlink()  # a failure never leaves a stale result behind
        context = ctxfile.read_context(folder)
        if context.get("code_only") and input_path is not None:
            raise RouterError(
                "this context is a code-only edit (the model is not asked: no edit_instruction, only "
                "meta_overrides and/or replacement_assets), so there is no DSL to write: run `kiwibeat check "
                "--context <folder> --output <file>` without --input"
            )
        if not context.get("code_only") and input_path is None:
            raise RouterError(
                f"--input is required for this {context['pipeline']} context: write the DSL "
                "(system_prompt.md and user_message.md say what to write) and pass it with --input; only a "
                "code-only edit context is completed without one"
            )
        raw_text = _read_input(input_path) if input_path is not None else None
    except Exception as exc:
        return _failed(exc, feedback=None, soft=False)

    attempt = _Attempt(context, folder, final=final)
    try:
        dsl, warnings = attempt.run(raw_text)
    except Exception as exc:
        soft = False
        if not final and attempt.may_downgrade(exc):
            # Would the last attempt accept it? The same check from the raw
            # input (a crowded layout can hide a later still-answer error).
            # Its log lines describe a run that is not the result: muted.
            previous = logging.root.manager.disable
            logging.disable(logging.CRITICAL)
            try:
                _Attempt(context, folder, final=True).run(raw_text)
                soft = True
            except Exception:
                soft = False
            finally:
                logging.disable(previous)
        return _failed(exc, feedback=attempt.feedback(exc), soft=soft)

    bridge_info, bridge_exc = bridge_validation(dsl, use_bridge=use_bridge)
    if bridge_exc is not None:
        result = _failed(bridge_exc, feedback=model_feedback_text(bridge_exc), soft=False)
        result["bridge"] = bridge_info
        return result

    try:
        ctxfile.write_json(output_path, dsl)
    except OSError as exc:
        return _failed(RouterError(f"cannot write {output_path}: {exc}"), feedback=None, soft=False)
    return {
        "ok": True,
        "dsl": str(output_path),
        "pipeline": context["pipeline"],
        "warnings": warnings,
        "bridge": bridge_info,
    }


class _Attempt:
    """One answer checked as one attempt of the service loop, on a pipeline
    context rebuilt from ``context.json`` (fresh for every run)."""

    def __init__(self, context: Dict[str, Any], folder: Path, *, final: bool):
        self.context = context
        self.folder = folder
        self.final = final
        self.pipeline = context["pipeline"]
        self.ctx: Any = None  # the pipeline's *Context once built

    def may_downgrade(self, exc: BaseException) -> bool:
        """Whether the last attempt of this pipeline could still accept an
        answer that failed with ``exc`` (with-layers: a crowded layout, nothing
        moving, the order not kept; particles: a crowded layout, the order not
        kept, a numeric particle edit out of its bounds). Text-only and the
        edits have no downgrade."""
        if self.pipeline == PipelineName.WITH_LAYER_URLS.value:
            return isinstance(exc, _DOWNGRADED)
        if self.pipeline == PipelineName.WITH_PARTICLE_EFFECTS.value:
            return isinstance(exc, (LayoutOverlapError, LayerOrderError)) or is_clampable_particle_error(exc)
        return False

    def run(self, raw_text: Optional[str]) -> Tuple[dict, List[dict]]:
        """``raw_text`` None: a code-only edit (no answer)."""
        overrides = ctxfile.settings_overrides(self.context)
        asset_dir = ctxfile.asset_dir(self.folder)
        if asset_dir is not None:
            overrides["asset_dir"] = asset_dir
        cfg = load_config(overrides)
        inp = ctxfile.input_from_json(self.context.get("request"))
        run_id = "check-" + time.strftime("%Y%m%d_%H%M%S")
        # Embedded images in the answer are stored as files, as generate does.
        store = LocalImageStore(cfg.asset_dir) if cfg.allow_file_urls and cfg.asset_dir is not None else None
        deps = PipelineDeps(llm=ctxfile.NO_MODEL, prompts=ctxfile.NO_PROMPTS, config=cfg, run_id=run_id,
                            image_resources=ImageResources(fallback_uploader=store), converter=None)
        if self.pipeline == PipelineName.WITH_LAYER_URLS.value:
            check_answer = self._with_layer_urls(inp, deps)
        elif self.pipeline == PipelineName.WITH_PARTICLE_EFFECTS.value:
            check_answer = self._with_particle_effects(inp, deps)
        elif self.pipeline == PipelineName.EDIT_DSL.value:
            check_answer = self._edit_dsl(inp, deps)
        elif self.pipeline == PipelineName.EDIT_LAYERS.value:
            check_answer = self._edit_layers(inp, deps)
        else:  # text_only, from_ref_image (run as text-only)
            check_answer = self._text_only(inp, deps)
        dsl = _parse_answer(raw_text) if raw_text is not None else None
        dsl, warnings = check_answer(dsl)
        pipeline_inp = self.ctx.inp
        # generate's output step for DSL output (embedded images -> files),
        # then the orchestrator's text-block safety net.
        with logged_stage(logger, trace_id=run_id, pipeline=self.ctx.pipeline, stage="write_output_artifacts",
                          output_format=OutputFormat.IR.value):
            write_output_artifacts(
                run_dir=None, dsl=dsl, lottie=None, inp=replace(pipeline_inp, output_format=OutputFormat.IR),
                logs=self.ctx.logs, image_resources=deps.image_resources,
                image_asset_mode=cfg.lottie_image_mode, converter=None,
            )
        normalize_text_blocks(dsl)
        return dsl, warnings

    # --- pipelines (each mirrors one attempt of the pipeline's run()) ---------------------

    def _text_only(self, inp: AgentInput, deps: PipelineDeps):
        pipeline = PipelineName.TEXT_ONLY.value
        ctx = text_only.TextOnlyContext(inp=inp, deps=deps, logs=PipelineLog(logger, deps.run_id, pipeline),
                                        run_id=deps.run_id, run_dir=None, pipeline=pipeline)
        self.ctx = ctx

        def check_answer(dsl: dict) -> Tuple[dict, List[dict]]:
            with _stage(ctx, "postprocess_dsl"):
                dsl = text_only.prepare_candidate(ctx, dsl)
            with _stage(ctx, "validate_dsl"):
                text_only.validate_candidate(ctx, dsl, _ATTEMPT)
            text_only.finalize_accepted_dsl(ctx, dsl)
            return dsl, []

        return check_answer

    def _base(self) -> dict:
        """The normalized base of an edit (``base_dsl.json``; base' for a targeted edit)."""
        base_path = ctxfile.context_file(self.folder, (self.context.get("files") or {}).get("base_dsl"))
        if base_path is None:
            raise RouterError("context.json of an edit names no base_dsl file")
        base = ctxfile.read_json_file(base_path, "base DSL file")
        if not isinstance(base, dict):
            raise RouterError(f"base DSL file {base_path} must contain a JSON object")
        return base

    def _edit_layers(self, inp: AgentInput, deps: PipelineDeps):
        """One attempt of ``EditLayersPipeline.run`` on base' (its last
        attempt raises like any other: nothing to downgrade), or its code-only
        branch when the context is code only."""
        pipeline = PipelineName.EDIT_LAYERS.value
        base = self._base()
        edit = self.context.get("edit")
        if not isinstance(edit, dict) or not isinstance(edit.get("target_ids"), list):
            raise RouterError("context.json of a targeted edit has no edit.target_ids")
        # The sizes prepare measured: check never reads the replacement images again.
        sizes = {row["layer_id"]: (tuple(row["new_size"]) if row.get("new_size") else None)
                 for row in edit.get("replacements") or [] if isinstance(row, dict) and row.get("layer_id")}
        if set(sizes) != set(inp.replacement_assets or {}):
            raise RouterError("context.json: edit.replacements do not match the request's replacement_assets")
        ctx = edit_layers.edit_layers_context(
            inp, deps, base, set(edit["target_ids"]), PipelineLog(logger, deps.run_id, pipeline),
            run_id=deps.run_id, pipeline=pipeline,
            particle_guard=ParticleEditGuard(base) if has_particle_layers(base) else None,
            replacement_sizes=sizes,
        )
        self.ctx = ctx
        request_warnings = list(self.context.get("request_warnings") or [])
        if bool(self.context.get("code_only")) == edit_layers.uses_model(ctx):
            raise RouterError("context.json: code_only does not match the edit (instruction and targets)")

        def check_answer(edited: Optional[dict]) -> Tuple[dict, List[dict]]:
            if edited is None:  # code only: base' plus the replacement images
                result = edit_layers.apply_code_only_edit(ctx)
                checked: List[dict] = []
            else:
                edited = edit_layers.prepare_candidate(ctx, edited)
                # Splices the targets onto base' (opens its own validate_dsl stage).
                result, checked = edit_layers.validate_candidate(ctx, edited, _ATTEMPT)
            edit_layers.finalize_accepted_dsl(ctx, result)
            return result, request_warnings + checked

        return check_answer

    def _with_particle_effects(self, inp: AgentInput, deps: PipelineDeps):
        """One attempt of ``WithParticleEffectsPipeline.run``'s loop; with
        ``--final`` no retry follows (``ParticleAttempts.give_up``: the order
        fallback, then the clamp), and a crowded layout is kept with a warning."""
        pipeline = PipelineName.WITH_PARTICLE_EFFECTS.value
        effects = wpe.normalized_particle_effects(inp)
        if self.context.get("particle_effects") != effects:
            raise RouterError("context.json: particle_effects do not match the request's particle_effects")
        metas = ctxfile.layer_metas(self.context)
        if [meta.url for meta in metas] != list(inp.layer_urls):
            raise RouterError("context.json: layers do not match the request's layer_urls")
        logs = PipelineLog(logger, deps.run_id, pipeline)
        # The same decisions as run(), from the same request and settings.
        order_by_request, order_skipped = wpe.WithParticleEffectsPipeline()._requested_layer_order(
            inp, deps, deps.run_id)
        request_warnings = wpe.particle_request_warnings(inp, order_skipped, logs, run_id=deps.run_id,
                                                         pipeline=pipeline)
        ctx = wpe.ParticleContext(
            inp=inp, deps=deps, logs=logs, run_id=deps.run_id, run_dir=None, pipeline=pipeline,
            layer_metas=metas, particle_effects=effects, order_by_request=order_by_request,
            check_overlap=needs_check(metas),
        )
        self.ctx = ctx
        final = self.final

        def check_answer(model_dsl: dict) -> Tuple[dict, List[dict]]:
            state = wpe.ParticleAttempts(ctx)
            model_dsl = wpe.prepare_candidate(ctx, model_dsl)
            # Untouched copy for the clamp pass (text pivots are not idempotent).
            raw_model_dsl = copy.deepcopy(model_dsl)
            clamped = False
            try:
                candidate, audit, overlap_error = wpe.validate_candidate(
                    ctx, model_dsl, attempt=_ATTEMPT, lenient=False)
            except (ValidationError, RenderError, ValueError) as exc:
                state.record_failure(exc, raw_model_dsl, _ATTEMPT)
                if not final:  # run() would retry with this error's feedback
                    if isinstance(exc, ValidationError):
                        raise
                    raise wpe._as_validation_error(exc) from exc
                # No retry follows: what run() does when should_retry says no.
                taken = state.give_up(exc, raw_model_dsl, _ATTEMPT)
                if taken is not None:
                    candidate, audit, overlap_error = taken
                    clamped = True
                else:  # the answer without the order keeping (already accepted)
                    candidate = None
            if candidate is not None:
                if overlap_error is not None and not clamped and not final:
                    raise overlap_error  # run() retries a crowded layout while it can
                state.accept(candidate, audit, overlap_error, _ATTEMPT, retry=lambda error: False)
            final_step = wpe.finalize_accepted_dsl(ctx, state.trusted_dsl, overlap_warnings=state.overlap_warnings,
                                                   order_warnings=state.order_warnings)
            warnings = wpe.result_warnings(request_warnings, state.validation_audit,
                                           overlap_warnings=state.overlap_warnings,
                                           offset_warnings=final_step.offset_warnings,
                                           order_warnings=state.order_warnings)
            return state.trusted_dsl, warnings

        return check_answer

    def _edit_dsl(self, inp: AgentInput, deps: PipelineDeps):
        pipeline = PipelineName.EDIT_DSL.value
        base = self._base()
        ctx = edit_dsl.edit_context(inp, deps, base, PipelineLog(logger, deps.run_id, pipeline),
                                    run_id=deps.run_id, pipeline=pipeline)
        self.ctx = ctx

        def check_answer(edited: dict) -> Tuple[dict, List[dict]]:
            with _stage(ctx, "postprocess_dsl"):
                edited, restored_rows, places = edit_dsl.prepare_candidate(ctx, edited)
            with _stage(ctx, "validate_dsl"):
                svg_warnings, particle_warnings = edit_dsl.validate_candidate(
                    ctx, edited, _ATTEMPT, restored_rows, places)
            edit_dsl.finalize_accepted_dsl(ctx, edited)
            return edited, particle_warnings + svg_warnings

        return check_answer

    def _with_layer_urls(self, inp: AgentInput, deps: PipelineDeps):
        pipeline = PipelineName.WITH_LAYER_URLS.value
        metas = ctxfile.layer_metas(self.context)
        if [meta.url for meta in metas] != list(inp.layer_urls):
            raise RouterError("context.json: layers do not match the request's layer_urls")
        # The same decision as run(), from the same request and settings.
        order_by_request, order_skipped = wlu.WithLayerUrlsPipeline()._requested_layer_order(
            inp, deps, deps.run_id)
        request_warnings = ([layer_order_warning(stage="request_setup", reason=order_skipped)]
                            if order_skipped == "duplicate_urls" else [])
        # max_attempts == attempt makes it the last attempt (a crowded layout
        # is then a warning, as in _check_layout_overlap).
        ctx = wlu.LayerUrlsContext(
            inp=inp, deps=deps, logs=PipelineLog(logger, deps.run_id, pipeline), run_id=deps.run_id,
            run_dir=None, pipeline=pipeline, layer_metas=metas, preserve_source_layout=False,
            preserve_order=order_by_request, check_overlap=needs_check(metas, False),
            max_attempts=_ATTEMPT if self.final else _ATTEMPT + 1,
        )
        self.ctx = ctx
        final = self.final

        def check_answer(dsl: dict) -> Tuple[dict, List[dict]]:
            # As one pass of WithLayerUrlsPipeline.run()'s attempt loop.
            with _stage(ctx, "postprocess_dsl"):
                dsl = wlu.prepare_candidate(ctx, dsl)
            pristine = copy.deepcopy(dsl) if order_by_request else None
            found: List[dict] = []
            try:
                with _stage(ctx, "validate_dsl"):
                    compiled = wlu.validate_candidate(ctx, dsl, _ATTEMPT, keep_order=ctx.preserve_order,
                                                      found=found)
                warnings = found
            except ValidationError as exc:
                wlu.note_failed_attempt(ctx, exc, dsl, _ATTEMPT)
                if not final:
                    raise
                # The last attempt: what run() returns when no attempt is left.
                fallbacks = wlu.AttemptFallbacks(ctx, order_by_request=order_by_request)
                fallbacks.record(exc, dsl, found, pristine, _ATTEMPT)
                chosen = fallbacks.take(exc, _ATTEMPT, exc)
                if chosen is None:
                    if fallbacks.unordered_error is not None:
                        raise fallbacks.unordered_error from exc
                    raise
                dsl, warnings, compiled = chosen
            wlu.finalize_accepted_dsl(ctx, dsl, warnings=warnings, compiled=compiled)
            return dsl, request_warnings + warnings

        return check_answer

    # --- the diagnostic for the model ----------------------------------------------------

    def feedback(self, exc: BaseException) -> Optional[str]:
        """What ``generate`` would tell the model about ``exc`` on a retry:
        the with-layers or particle retry text (what the retry appends to the
        user message), else the exception's ``model_feedback`` (text-only and
        edit retries resend the same prompt). None for problems that are not
        the answer's (a bad context, a missing file)."""
        if isinstance(exc, RouterError):
            return None
        if self.pipeline == PipelineName.WITH_LAYER_URLS.value and isinstance(self.ctx, wlu.LayerUrlsContext):
            text = wlu.retry_feedback(self.ctx, exc).text.strip()
            if text:
                return text
        if self.pipeline == PipelineName.WITH_PARTICLE_EFFECTS.value and isinstance(exc, Exception):
            text = wpe.retry_feedback_text(exc).strip()
            if text:
                return text
        return model_feedback_text(exc)


# --- helpers ------------------------------------------------------------------------------

def _stage(ctx: Any, stage: str):
    return logged_stage(logger, trace_id=ctx.run_id, pipeline=ctx.pipeline, stage=stage, attempt=_ATTEMPT)


def _read_input(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RouterError(f"input DSL file not found: {path}") from None
    except (OSError, UnicodeError) as exc:
        raise RouterError(f"cannot read input DSL file {path}: {exc}") from None


class _ResponseParser:
    """The model client's own parsing of an answer (code fences, the
    trailing-comma repair, the top-level object check), run on a file
    without a client: ``generate`` parses the model's text exactly so."""

    _parse_model_json = LLMClient._parse_model_json
    _ensure_dict = LLMClient._ensure_dict
    _looks_truncated = LLMClient._looks_truncated
    _repair_trailing_commas = staticmethod(LLMClient._repair_trailing_commas)

    def __init__(self) -> None:
        # A file is complete: an unclosed JSON is a mistake, not a cut stream.
        self.last_call_meta: Dict[str, Any] = {"finish_reason": "stop"}


def _parse_answer(text: str) -> dict:
    parser = _ResponseParser()
    try:
        return parser._ensure_dict(parser._parse_model_json(text))
    except LLMSchemaError as exc:
        exc.stage = "llm_generate"  # as generate reports a model answer it cannot parse
        raise


def bridge_validation(dsl: Dict[str, Any], *, use_bridge: bool = True,
                      ) -> Tuple[Dict[str, Any], Optional[ValidationError]]:
    """design-bridge's validation of a final DSL, as ``check`` and ``generate``
    report it: ``(bridge, error)``. ``bridge`` is ``{"checked": true, "warnings"}``
    (plus ``"errors"`` when there are some) or ``{"checked": false, "reason"}``
    (skipped, Node or the packages missing, or the script failed: never an error);
    ``error`` is the ``ValidationError`` (MODEL_RESULT_INVALID) for design-bridge
    errors, else None."""
    if not use_bridge:
        return {"checked": False, "reason": "skipped (--no-bridge)"}, None
    if not bridge.available():
        return {"checked": False, "reason": "design-bridge is not available: Node 20.19+ and "
                                            "`npm install` in the bridge folder are needed"}, None
    try:
        checked = bridge.validate_dsl(dsl)
    except bridge.BridgeError as exc:
        return {"checked": False, "reason": f"design-bridge could not run ({exc.kind}): {exc}"}, None
    errors = list(checked.get("errors") or [])
    info: Dict[str, Any] = {"checked": True, "warnings": list(checked.get("warnings") or [])}
    if errors or checked.get("ok") is False:
        return {**info, "errors": errors}, _bridge_error(errors)
    return info, None


def _bridge_error(errors: List[Dict[str, Any]]) -> ValidationError:
    """design-bridge errors as a validation failure the model must fix."""
    shown = errors[:20]
    english = "; ".join(_issue_text(issue, ": ") for issue in shown) or "validation failed"
    chinese = "；".join(_issue_text(issue, "：") for issue in shown) or "校验未通过"
    more = len(errors) - len(shown)
    exc = ValidationError(
        f"design-bridge rejected the DSL ({len(errors)} error(s)): {english}"
        + (f"; and {more} more" if more > 0 else ""),
        model_feedback=(
            f"DSL 未通过转换器（design-bridge）的结构校验，共 {len(errors)} 处问题："
            + chinese + (f"；另有 {more} 处未列出" if more > 0 else "")
            + "。请逐条修正，并检查其它图层有没有同类问题，然后返回完整 DSL，不要返回补丁。"
        ),
    )
    exc.stage = "validate_dsl"
    exc.design_bridge = True
    return exc


def _issue_text(issue: Any, colon: str) -> str:
    if not isinstance(issue, dict):
        return str(issue)
    where = issue.get("path") or ""
    if issue.get("layer_id") and str(issue.get("layer_id")) not in str(where):
        where = f"{where} (layer {issue['layer_id']})" if where else f"layer {issue['layer_id']}"
    head = f"[{issue.get('code') or 'error'}]" + (f" {where}" if where else "")
    return f"{head}{colon}{issue.get('message') or ''}"


def _failed(exc: BaseException, *, feedback: Optional[str], soft: bool) -> Dict[str, Any]:
    result = ctxfile.failure(exc)
    result["model_feedback"] = feedback
    result["soft"] = bool(soft)
    return result
