"""Top-level entry: AgentInput -> route -> pipeline -> AgentOutput."""

from __future__ import annotations

import copy
import logging
import time
from dataclasses import replace
from typing import List, Optional, Tuple

from .config import AgentConfig, load_config, require_llm_ready
from .converter import Converter, default_converter
from .core.errors import AgentError, EditError, RouterError
from .core.image_resources import ImageResources
from .core.request_urls import check_request_urls
from .llm.client import LLMClient, LLMClientProtocol
from .prompts.registry import PromptRegistry
from .prompts.retry_text import REGENERATE_INSTRUCTION
from .observability import (
    count_layers,
    error_category,
    llm_call_metadata,
    log_event,
    summarize_agent_input,
)
from .pipelines.base import AssetResolver, PipelineDeps
from .pipelines.edit_dsl import EditDslPipeline
from .pipelines.edit_layers import EditLayersPipeline
from .pipelines.from_ref_image import FromRefImagePipeline
from .pipelines.text_only import TextOnlyPipeline
from .pipelines.with_layer_urls import WithLayerUrlsPipeline
from .pipelines.with_particle_effects import WithParticleEffectsPipeline
from .core.response_warnings import warning_codes
from .router import Router
from .splitter.base import LayerSplitter
from .storage.local import LocalImageStore
from .core.types import AgentInput, AgentOutput, OutputFormat, PipelineName
from .core.validators.inline_svg import restore_inline_svg_assets
from .core.validators.particle_edit_guard import has_particle_layers
from .core.validators.text_blocks import normalize_text_blocks

logger = logging.getLogger(__name__)

# with_layer_urls requests routed by run() (and so `kiwibeat generate`) get the
# auto-plan lines in the user message (PromptRegistry.build(auto_plan=True)),
# however short the request text is: nothing upstream of this package writes a
# motion plan into the text, so the model plans the motion the user left open.
# `kiwibeat prepare` / `enrich` build the same message with this value.
# WithLayerUrlsPipeline() called directly keeps its own default (off).
WITH_LAYER_URLS_AUTO_PLAN = True


def _iter_dsl_layers(base_dsl: dict):
    """Depth-first walk over a DSL's layers + nested children."""
    def walk(layers):
        if not isinstance(layers, list):
            return
        for layer in layers:
            if isinstance(layer, dict):
                yield layer
                yield from walk(layer.get("children"))

    yield from walk(base_dsl.get("layers"))


def _user_asset_urls(base_dsl: dict) -> List[str]:
    """Collect source=user asset instances from a base DSL, retaining reuse."""
    urls: List[str] = []
    for layer in _iter_dsl_layers(base_dsl):
        asset = layer.get("asset")
        if isinstance(asset, dict) and asset.get("source") == "user":
            url = asset.get("url")
            if isinstance(url, str) and url:
                urls.append(url)
    return urls


def _base_has_asset_source(base_dsl: dict, source: str) -> bool:
    """True if any layer's asset has the given source (e.g. 'retrieved')."""
    for layer in _iter_dsl_layers(base_dsl):
        asset = layer.get("asset")
        if isinstance(asset, dict) and asset.get("source") == source:
            return True
    return False


def _regenerate_base(inp: AgentInput, config: Optional[AgentConfig], run_id: str) -> Optional[dict]:
    """The base a regenerate request names, resolved once; None if there is none.

    A ``parent_run_id`` base is read only when ``config`` is given and its
    dsl.json exists (a stateless service has no parent run on disk).
    """
    if isinstance(inp.base_dsl, dict):
        if config is not None:
            from .pipelines.edit_common import reject_file_references
            reject_file_references(inp.base_dsl, config)
        return inp.base_dsl or None
    if isinstance(inp.base_dsl, str) and inp.base_dsl.strip():
        from .pipelines.edit_common import fetch_dsl_from_url, reject_file_references
        # Only forwarded when False, so stubs of the reader keep their call shape.
        file_kwargs = (
            {} if config is None or getattr(config, "allow_file_urls", True)
            else {"allow_file_urls": False}
        )
        base = fetch_dsl_from_url(
            inp.base_dsl.strip(), run_id=run_id, pipeline="regenerate_normalization", **file_kwargs,
        )
        if config is not None:
            reject_file_references(base, config)
        return base
    if inp.parent_run_id and config is not None:
        from .pipelines.edit_common import resolve_base
        try:
            return resolve_base(replace(inp, base_dsl=None), config, run_id=run_id,
                                pipeline="regenerate_normalization")
        except EditError:
            return None
    return None


def normalize_for_run(
    inp: AgentInput, *, run_id: str = "", image_resources: Optional[ImageResources] = None,
    config: Optional[AgentConfig] = None,
) -> AgentInput:
    """Pre-route normalization. Returns a new AgentInput; never mutates the input.

    regenerate=True is the "redo" escape hatch: fold the edit instruction into
    ``text`` and clear ``edit_instruction`` so the request routes to a normal
    generation pipeline. To avoid losing the user's images on a layered redo,
    derive ``layer_urls`` from the base DSL's source=user assets when none were
    supplied (a text-only base yields none, so it stays text-only — correct).

    A redo of a base with Particle Layers is rejected (whatever else the
    request carries): generation without ``particle_effects`` would silently
    drop every particle.
    """
    resolved_base: Optional[dict] = None
    has_instruction = bool(inp.edit_instruction and inp.edit_instruction.strip())
    if inp.regenerate and (inp.base_dsl or inp.parent_run_id):
        try:
            resolved_base = _regenerate_base(inp, config, run_id)
        except Exception as exc:
            if has_instruction:
                raise
            # Without an instruction the base was never read before the
            # particle check existed: an unreadable base is ignored as then.
            log_event(logger, "regenerate_base_unresolved", trace_id=run_id, level=logging.WARNING,
                      error_type=type(exc).__name__, error_message=str(exc)[:500],
                      effect="base_ignored")
        if has_particle_layers(resolved_base):
            raise EditError(
                "the base DSL has Particle Layers (type=particle), which a redo (regenerate=true) "
                "would drop; send a generation request with particle_effects instead"
            )
    if inp.regenerate and has_instruction:
        instruction = inp.edit_instruction.strip()
        base_text = (inp.text or "").strip()
        merged = (base_text + REGENERATE_INSTRUCTION + instruction).strip() if base_text else instruction
        # Resolve base_dsl: if it's a URL string, fetch it so we can inspect
        # its layers for user-asset URLs and retrieved-source detection.
        base = inp.base_dsl
        if isinstance(base, str) and base.strip():
            base = resolved_base
        layer_urls = list(inp.layer_urls)
        if not layer_urls and not inp.ref_image_url and isinstance(base, dict):
            from .pipelines.edit_common import guard_base_input_size
            base = copy.deepcopy(base)
            guard_base_input_size(base)
            # Self-drawn SVGs come back from GE as data URIs; they are not
            # user images, so restore them before raster publication.
            restored = restore_inline_svg_assets(base)
            if restored:
                log_event(logger, "inline_svg_restored", trace_id=run_id,
                          count=len(restored), layer_ids=restored)
            (image_resources or ImageResources()).normalize_dsl(base)
            layer_urls = _user_asset_urls(base)
        # If the base was built with image retrieval (source=retrieved layers),
        # keep that modality on the redo — re-retrieve fresh images instead of
        # silently falling back to LLM-drawn SVGs.
        enable_retrieval = inp.enable_retrieval
        if isinstance(base, dict) and _base_has_asset_source(base, "retrieved"):
            enable_retrieval = True
        # URLs read from the base follow its tree, not a bottom-to-top order.
        preserve_layer_order = inp.preserve_layer_order and bool(inp.layer_urls)
        if inp.preserve_layer_order and not preserve_layer_order and layer_urls:
            log_event(logger, "layer_order_not_preserved", trace_id=run_id,
                      reason="layer_urls_from_base", layer_count=len(layer_urls))
        return replace(
            inp,
            text=merged,
            edit_instruction=None,
            layer_urls=layer_urls,
            enable_retrieval=enable_retrieval,
            preserve_layer_order=preserve_layer_order,
        )
    return inp


def needs_asset_resolver(inp: AgentInput, config: AgentConfig, pipeline_name: PipelineName) -> bool:
    """True when this (normalized, routed) request reaches image retrieval:
    exactly when ``finalize_generated_dsl`` calls the resolver, i.e.
    ``enable_retrieval`` with ``config.retrieve_images`` on a route that
    resolves images (text-only, or a reference image without the splitter)."""
    if not (inp.enable_retrieval and config.retrieve_images):
        return False
    return pipeline_name == PipelineName.TEXT_ONLY or (
        pipeline_name == PipelineName.FROM_REF_IMAGE and not inp.use_ref_splitter
    )


def setup_request(
    inp: AgentInput, cfg: AgentConfig, *, run_id: str, image_resources: Optional[ImageResources] = None,
    asset_resolver: Optional[AssetResolver] = None,
) -> Tuple[AgentInput, PipelineName, ImageResources]:
    """Request checks before any model call (``run()``; ``kiwibeat prepare``):
    URL checks, ``normalize_for_run``, routing and the image-retrieval hook
    check. Returns ``(normalized input, pipeline, image_resources)``;
    ``image_resources`` None builds the default one (see ``run``). Raises
    ``RouterError`` and whatever ``normalize_for_run`` raises."""
    allow_file_urls = getattr(cfg, "allow_file_urls", True)
    check_request_urls(inp, allow_file_urls=allow_file_urls)
    if image_resources is None:
        # The local store returns file:// URLs: only when file URLs are allowed.
        asset_dir = getattr(cfg, "asset_dir", None)
        local_store = LocalImageStore(asset_dir) if allow_file_urls and asset_dir is not None else None
        image_resources = ImageResources(fallback_uploader=local_store)
    inp = normalize_for_run(inp, run_id=run_id, image_resources=image_resources, config=cfg)
    # normalize_for_run may derive layer_urls from a base DSL.
    check_request_urls(inp, allow_file_urls=allow_file_urls)
    pipeline_name = Router.route(inp)
    if asset_resolver is None and needs_asset_resolver(inp, cfg, pipeline_name):
        raise RouterError(
            "enable_retrieval needs an image retrieval hook: pass asset_resolver= to run(), "
            "or turn retrieval off (enable_retrieval=false or config.retrieve_images=False)"
        )
    return inp, pipeline_name, image_resources


def run(
    inp: AgentInput,
    config: Optional[AgentConfig] = None,
    *,
    llm: Optional[LLMClientProtocol] = None,
    splitter: Optional[LayerSplitter] = None,
    debug: bool = False,
    run_id: Optional[str] = None,
    image_resources: Optional[ImageResources] = None,
    converter: Optional[Converter] = None,
    asset_resolver: Optional[AssetResolver] = None,
) -> AgentOutput:
    """Single entry point. Pass ``llm``/``splitter`` for tests/mocks;
    otherwise they are built from config.

    Args:
        debug: If True, save intermediate files to disk for debugging. This is
            intentionally independent from ``inp.debug``, which controls
            request-level diagnostic logging/response data.
        run_id: Identifier for log correlation. Auto-generated if not provided.
        image_resources: publishes embedded images; None builds one that uses
            ``image_resources.DEFAULT_UPLOADER`` and else, when
            ``config.allow_file_urls`` is on, the local image store in
            ``config.asset_dir`` (``file://`` URLs). With file URLs off and no
            uploader, publishing an embedded image fails (IMAGE_RESOURCE_FAILED).
        converter: DSL → Lottie → GE conversion; None uses ``default_converter()``
            (no converter: DSL-only output; a Lottie or GE request fails with
            ``RouterError`` before any model call).
        asset_resolver: image retrieval (``PipelineDeps.asset_resolver``). A
            request that would reach retrieval without one fails with
            ``RouterError`` before any model call.
    """
    if run_id is None:
        run_id = time.strftime("%Y%m%d_%H%M%S")
    if converter is None:
        converter = default_converter()

    started = time.monotonic()
    log_event(
        logger,
        "agent_request_received",
        trace_id=run_id,
        disk_debug=bool(debug),
        **summarize_agent_input(inp),
    )
    try:
        cfg = config or load_config()
        inp, pipeline_name, image_resources = setup_request(
            inp, cfg, run_id=run_id, image_resources=image_resources, asset_resolver=asset_resolver,
        )
        if converter is None and inp.output_format in (OutputFormat.LOTTIE, OutputFormat.GE):
            raise RouterError(
                f"output_format={inp.output_format.value} needs a converter (DSL → Lottie"
                f"{' → GE' if inp.output_format == OutputFormat.GE else ''}); none is configured: "
                "ask for output_format=ir (the DSL) and convert it with `kiwibeat convert`, "
                "or pass converter= to run()"
            )
    except Exception as exc:
        log_event(
            logger,
            "agent_request_failed",
            trace_id=run_id,
            level=logging.WARNING,
            category=error_category(exc),
            stage="request_setup",
            error_type=type(exc).__name__,
            error_message=str(exc),
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
        )
        raise

    if llm is None:
        try:
            require_llm_ready(cfg)
            llm = LLMClient(cfg)
        except Exception as exc:
            log_event(
                logger,
                "agent_request_failed",
                trace_id=run_id,
                level=logging.WARNING,
                category=error_category(exc),
                stage="initialize_llm",
                error_type=type(exc).__name__,
                error_message=str(exc),
                elapsed_ms=round((time.monotonic() - started) * 1000, 3),
            )
            raise
    else:
        # An injected client may be reused across runs: the sticky animator
        # fallback is per request. Mock clients may not have the method.
        reset_request_state = getattr(llm, "reset_request_state", None)
        if callable(reset_request_state):
            reset_request_state()

    prompts = PromptRegistry(cfg)
    debug_mode = bool(debug)
    deps = PipelineDeps(
        llm=llm, prompts=prompts, config=cfg,
        splitter=splitter, debug=debug_mode, run_id=run_id,
        image_resources=image_resources,
        converter=converter,
        asset_resolver=asset_resolver,
    )

    log_event(
        logger,
        "pipeline_selected",
        trace_id=run_id,
        pipeline=pipeline_name.value,
        disk_debug=debug_mode,
        request_debug=inp.debug,
    )

    try:
        if pipeline_name == PipelineName.TEXT_ONLY:
            out = TextOnlyPipeline().run(inp, deps)
        elif pipeline_name == PipelineName.WITH_LAYER_URLS:
            out = WithLayerUrlsPipeline(auto_plan=WITH_LAYER_URLS_AUTO_PLAN).run(inp, deps)
        elif pipeline_name == PipelineName.WITH_PARTICLE_EFFECTS:
            out = WithParticleEffectsPipeline().run(inp, deps)
        elif pipeline_name == PipelineName.FROM_REF_IMAGE:
            out = FromRefImagePipeline().run(inp, deps)
        elif pipeline_name == PipelineName.EDIT_DSL:
            out = EditDslPipeline().run(inp, deps)
        elif pipeline_name == PipelineName.EDIT_LAYERS:
            out = EditLayersPipeline().run(inp, deps)
        else:
            raise AgentError(f"unknown pipeline: {pipeline_name}")
    except Exception as exc:
        log_event(
            logger,
            "agent_request_failed",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=pipeline_name.value,
            category=error_category(exc),
            stage=getattr(exc, "stage", "pipeline"),
            error_type=type(exc).__name__,
            error_message=str(exc),
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
            llm=llm_call_metadata(llm),
        )
        raise

    # Safety net: every pipeline already adds the nested text block before
    # conversion; this is a no-op unless a future path skips that step.
    if isinstance(out.dsl, dict):
        normalize_text_blocks(out.dsl)

    if not out.run_id:
        out.run_id = run_id
    if not out.parent_run_id:
        out.parent_run_id = inp.parent_run_id or ""

    # Redo of an all-llm_svg base falls back to TEXT_ONLY; base_dsl can't tell
    # text_only from ref+splitter=off, so if it was actually a reference-image
    # animation the reference is silently lost. Remind the user to re-supply it.
    base_for_check = inp.base_dsl
    if isinstance(base_for_check, str) and base_for_check.strip():
        # URL base_dsl was already fetched during normalize_for_run; skip
        # the expensive re-fetch here and just skip the warning.  The warning
        # is best-effort and non-critical.
        base_for_check = None
    if (
        inp.regenerate
        and pipeline_name == PipelineName.TEXT_ONLY
        and not inp.ref_image_url
        and isinstance(base_for_check, dict)
        and not _base_has_asset_source(base_for_check, "retrieved")
    ):
        msg = (
            "note: if this animation was first made from a reference image, a redo does not keep it; "
            "to keep it, send ref_image_url again in the redo request (and set use_ref_splitter as needed)."
        )
        out.logs.append(msg)

    if out.warnings:
        log_event(
            logger,
            "response_warnings",
            trace_id=run_id,
            level=logging.WARNING,
            pipeline=out.pipeline.value,
            warning_count=len(out.warnings),
            codes=warning_codes(out.warnings),
        )

    log_event(
        logger,
        "agent_request_succeeded",
        trace_id=run_id,
        pipeline=out.pipeline.value,
        elapsed_ms=round((time.monotonic() - started) * 1000, 3),
        dsl_layers=count_layers(out.dsl.get("layers")) if isinstance(out.dsl, dict) else None,
        lottie_chars=len(out.lottie_json or ""),
        ge_chars=len(out.ge_json or ""),
        llm=llm_call_metadata(llm),
    )
    return out
