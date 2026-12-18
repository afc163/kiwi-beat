"""Reference image pipeline.

Splits a reference image into layer URLs, then reuses the with-layer-URLs
pipeline. The splitter is injected (``run(..., splitter=...)``) or the
built-in mock (``splitter_impl="mock"``); without one the stage fails with
SPLITTER_NOT_CONFIGURED before any model call.
"""

from __future__ import annotations

import logging

from ..core.errors import SplitterEmptyResultError, SplitterError, ValidationError
from ..observability import log_event, logged_stage
from ..splitter.base import build_splitter, splitter_capability
from ..core.types import AgentInput, AgentOutput, DEFAULT_CANVAS_SIZE, PipelineName
from .base import PipelineDeps
from .text_only import TextOnlyPipeline
from .with_layer_urls import WithLayerUrlsPipeline, _read_image_size

logger = logging.getLogger(__name__)

def text_only_input(inp: AgentInput) -> AgentInput:
    """The text-only request a reference image without the splitter
    (``use_ref_splitter`` false) runs as: the whole image goes to the model
    with the text prompt."""
    return AgentInput(
        text=inp.text,
        ref_image_url=inp.ref_image_url,
        use_ref_splitter=False,
        duration_hint=inp.duration_hint,
        fps_hint=inp.fps_hint,
        canvas_size=inp.canvas_size,
        output_format=inp.output_format,
        debug=inp.debug,
        enable_retrieval=inp.enable_retrieval,
    )


class FromRefImagePipeline:
    name = PipelineName.FROM_REF_IMAGE

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput:
        if not inp.ref_image_url:
            raise ValidationError("FromRefImagePipeline needs ref_image_url")

        if not inp.use_ref_splitter:
            log_event(
                logger,
                "reference_mode_selected",
                trace_id=deps.run_id,
                pipeline=self.name.value,
                ref_image_url=inp.ref_image_url,
                use_ref_splitter=False,
                forwarded_pipeline=PipelineName.TEXT_ONLY.value,
            )
            out = TextOnlyPipeline().run(text_only_input(inp), deps)
            logs = [
                "whole reference image mode: no splitter, the reference image goes to the model as it is",
                *out.logs,
            ]
            return AgentOutput(
                lottie_json=out.lottie_json,
                dsl=out.dsl,
                pipeline=self.name,
                logs=logs,
                output_format=inp.output_format,
                ge_json=out.ge_json,
                run_id=out.run_id,
                run_dir=out.run_dir,
                prompt=out.prompt,
                warnings=out.warnings,
            )

        splitter = deps.splitter or build_splitter(deps.config)
        if splitter is None:
            error = SplitterError(
                "No layer splitter is configured: pass splitter= to run(), or send "
                "use_ref_splitter: false to animate the whole reference image"
            )
            error.stage = "split_reference_image"
            error.not_configured = True
            raise error
        try:
            with logged_stage(
                logger,
                trace_id=deps.run_id,
                pipeline=self.name.value,
                stage="split_reference_image",
                ref_image_url=inp.ref_image_url,
                splitter_impl=deps.config.splitter_impl,
            ):
                metas = splitter.split(inp.ref_image_url)
        except Exception as exc:
            if getattr(exc, "not_configured", False):
                raise
            error = SplitterError(f"layer splitter call failed: {exc}")
            error.stage = "split_reference_image"
            raise error from exc

        if not metas:
            error = SplitterEmptyResultError("the layer splitter returned 0 layers")
            error.stage = "split_reference_image"
            raise error

        preserve_source_order = splitter_capability(splitter, "preserves_source_order")
        log_event(
            logger,
            "reference_split_succeeded",
            trace_id=deps.run_id,
            pipeline=self.name.value,
            ref_image_url=inp.ref_image_url,
            layer_count=len(metas),
            layer_urls=[meta.url for meta in metas],
            preserve_source_order=preserve_source_order,
        )

        # Split bboxes are expressed in the manifest's source canvas. Do not
        # silently reuse them in a different canvas or infer it from a crop.
        canvas_size = _source_canvas(
            metas, inp.ref_image_url,
            **({} if getattr(deps.config, "allow_file_urls", True) else {"allow_file_urls": False}),
        )
        requested = inp.canvas_size
        has_request = inp.canvas_size_explicit or (
            requested is not None and tuple(requested) != DEFAULT_CANVAS_SIZE
        )
        if has_request and requested is not None and tuple(requested) != canvas_size:
            error = ValidationError(
                f"the split reference-image mode keeps the source canvas size {canvas_size[0]}x{canvas_size[1]}: "
                f"canvas_size={list(requested)} cannot be set; leave canvas_size out or pass the source size. "
                "To change the canvas, generate first and change size and layout in an edit request."
            )
            error.stage = "resolve_reference_canvas"
            raise error

        forwarded = AgentInput(
            text=inp.text,
            ref_image_url=inp.ref_image_url,
            use_ref_splitter=True,
            layer_urls=[m.url for m in metas],
            duration_hint=inp.duration_hint,
            fps_hint=inp.fps_hint,
            canvas_size=canvas_size,
            canvas_size_explicit=inp.canvas_size_explicit,
            output_format=inp.output_format,
            debug=inp.debug,
            # Splitter layers are not a caller-given order: a splitter that
            # preserves the source order keeps its own, other splitters none.
            preserve_layer_order=False,
        )
        out = WithLayerUrlsPipeline(
            layer_metas=metas, auto_plan=True,
            preserve_source_order=preserve_source_order,
            transcribe_text=splitter_capability(splitter, "needs_text_transcription"),
        ).run(
            forwarded, deps
        )
        logs = [
            f"reference image split: {len(metas)} layers",
            f"reference image canvas fixed to the source size: {canvas_size[0]}x{canvas_size[1]}",
            *out.logs,
        ]
        return AgentOutput(
            lottie_json=out.lottie_json,
            dsl=out.dsl,
            pipeline=self.name,
            logs=logs,
            output_format=inp.output_format,
            ge_json=out.ge_json,
            run_id=out.run_id,
            run_dir=out.run_dir,
            prompt=out.prompt,
            warnings=out.warnings,
        )


def _source_canvas(metas, ref_image_url: str, *, allow_file_urls: bool = True) -> tuple[int, int]:
    canvases = []
    for meta in metas:
        raw = meta.extra.get("canvas_size")
        if raw is None:
            continue
        canvases.append(_validated_canvas(raw))
    if canvases:
        if any(canvas != canvases[0] for canvas in canvases):
            raise ValidationError("the split layers disagree on the source canvas size: their bbox frame is unknown")
        return canvases[0]
    try:
        # Only forwarded when False, so stubs of the reader keep their call shape.
        kwargs = {} if allow_file_urls else {"allow_file_urls": False}
        return _validated_canvas(_read_image_size(ref_image_url, **kwargs))
    except Exception as exc:
        error = ValidationError("cannot read the reference image size, so the split bboxes cannot be used safely")
        error.stage = "resolve_reference_canvas"
        raise error from exc


def _validated_canvas(raw) -> tuple[int, int]:
    if (
        not isinstance(raw, (list, tuple)) or len(raw) != 2
        or any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not 0 < v < float("inf") or int(v) != v for v in raw)
    ):
        raise ValidationError("the source canvas size of the split layers must be two positive integers")
    return int(raw[0]), int(raw[1])
