"""``kiwibeat enrich``: the vision-model step of ``generate`` on a prepared
context (service mode; a host agent that looks at the previews itself does
not need it).

For a with-layers or particle context, each layer image gets the one-line
summary ``generate`` asks the vision model for (``_summarize_layer``:
transparent images on their contrast preview, text in the image
transcribed); the summaries go into ``context.json`` (``layers[].summary``
and the layer meta) and ``user_message.md`` is rebuilt, so it is then
exactly the message ``generate`` would send. Other pipelines have no layer
summaries: nothing changes. Needs only the vision side of the model configuration of
``generate``: an endpoint serving KIWIBEAT_VISION_MODEL (or KIWIBEAT_MODEL),
either the main one or the separate vision endpoint
(KIWIBEAT_VISION_BASE_URL / KIWIBEAT_VISION_API_KEY); the animator model is
never called.

Prints one JSON object on stdout: ``{"ok": true, "context", "pipeline",
"summaries": <layers summarized>, "failed": [<layer indexes without one>]}``,
exit 0; or the failure object of ``generate``, exit 1.
"""

from __future__ import annotations

import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

from .. import context as ctxfile
from ..config import DEFAULT_LAYER_ENRICH_WORKERS, AgentConfig, load_config, require_llm_ready
from ..core.errors import RouterError
from ..core.local_files import read_local_file, MAX_LOCAL_IMAGE_BYTES
from ..core.types import PipelineName
from ..orchestrator import WITH_LAYER_URLS_AUTO_PLAN
from ..pipelines import with_layer_urls as wlu
from ..pipelines import with_particle_effects as wpe
from ..pipelines.base import PipelineDeps
from ..prompts.registry import PromptRegistry

logger = logging.getLogger(__name__)


def register(commands: Any) -> None:
    parser = commands.add_parser(
        "enrich",
        help="add the vision model's layer summaries to a prepared context (calls the model)",
        description=(
            "Ask the vision model for a one-line summary of every layer image of a context written "
            "by `kiwibeat prepare` (as `generate` does), store them in context.json and rebuild "
            "user_message.md. Uses the vision model configuration of `generate` "
            "(the animator model need not be set)."
        ),
    )
    parser.add_argument("--context", required=True, help="folder written by `kiwibeat prepare`")
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO level")
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> int:
    with ctxfile.command_logging(args.verbose):
        try:
            result = enrich(Path(args.context))
            code = 0
        except Exception as exc:  # every failure becomes the failure JSON
            result = ctxfile.failure(exc)
            code = 1
    ctxfile.emit(result)
    return code


def enrich(folder: Path, *, llm: Any = None, config: Optional[AgentConfig] = None) -> Dict[str, Any]:
    """Summarize the layers of the context in ``folder`` (``llm`` / ``config``
    replace the configured model client and settings, for tests)."""
    folder = folder.resolve()
    context = ctxfile.read_context(folder)
    result: Dict[str, Any] = {"ok": True, "context": str(folder / ctxfile.CONTEXT_FILE),
                              "pipeline": context["pipeline"], "summaries": 0, "failed": []}
    particles = context["pipeline"] == PipelineName.WITH_PARTICLE_EFFECTS.value
    if context["pipeline"] != PipelineName.WITH_LAYER_URLS.value and not particles:
        return result
    if config is None:
        overrides = ctxfile.settings_overrides(context)
        asset_dir = ctxfile.asset_dir(folder)
        if asset_dir is not None:
            overrides["asset_dir"] = asset_dir
        config = load_config(overrides)
    if llm is None:
        from ..llm.client import LLMClient

        # Only vision calls are made: the animator model need not be configured.
        require_llm_ready(config, animator=False)
        llm = LLMClient(config)
    run_id = "enrich-" + time.strftime("%Y%m%d_%H%M%S")
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(config), config=config, run_id=run_id, converter=None)
    inp = ctxfile.input_from_json(context.get("request"))
    metas = ctxfile.layer_metas(context)
    rows = context.get("layers") or []
    sizes = []
    for meta, row in zip(metas, rows):
        meta.extra.pop("summary", None)  # a new run starts fresh, as generate does
        path = ctxfile.context_file(folder, row.get("local_image_path"))
        if path is None:
            raise RouterError(f"context.json: layer {row.get('index')} has no local image")
        size = wlu._ImageSize((meta.extra.get("image_width"), meta.extra.get("image_height")))
        size.content = read_local_file(path, MAX_LOCAL_IMAGE_BYTES)
        sizes.append(size)

    def summarize(idx: int) -> "wlu._LayerEnrichResult":
        one = wlu._LayerEnrichResult()
        wlu._summarize_layer(deps, idx, metas[idx], sizes[idx], one, detailed=True)
        return one

    workers = max(1, min(len(metas), int(getattr(config, "layer_enrich_workers", None)
                                          or DEFAULT_LAYER_ENRICH_WORKERS)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kiwibeat-enrich") as pool:
        outcomes = list(pool.map(summarize, range(len(metas))))
    for idx, (meta, row, one) in enumerate(zip(metas, rows, outcomes)):
        for line in one.logs:
            logger.warning("layer %d: %s", idx, line.strip())
        meta.extra.update(one.extra)
        row["meta"] = ctxfile.meta_to_json(meta)
        if meta.extra.get("summary"):
            row["summary"] = meta.extra["summary"]
            result["summaries"] += 1
        else:
            row.pop("summary", None)
            result["failed"].append(idx)

    if particles:
        # The particle pipeline enriches its layers the same way (it inherits
        # the with-layers enrichment); only its prompt differs.
        order_by_request, _ = wpe.WithParticleEffectsPipeline()._requested_layer_order(inp, deps, run_id)
        system_prompt, user_message = wpe.build_prompts(
            deps.prompts, inp, metas, wpe.normalized_particle_effects(inp), preserve_layer_order=order_by_request,
        )
    else:
        order_by_request, _ = wlu.WithLayerUrlsPipeline()._requested_layer_order(inp, deps, run_id)
        system_prompt, user_message = wlu.build_prompts(
            deps.prompts, inp, metas, auto_plan=WITH_LAYER_URLS_AUTO_PLAN, preserve_source_order=False,
            preserve_layer_order=order_by_request,
        )
    ctxfile.write_text_atomic(folder / ctxfile.SYSTEM_PROMPT_FILE, system_prompt)
    ctxfile.write_text_atomic(folder / ctxfile.USER_MESSAGE_FILE, user_message)
    context["enriched"] = True
    ctxfile.write_json(folder / ctxfile.CONTEXT_FILE, context)
    return result
