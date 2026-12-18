"""Shared post-processing for generated DSL and output artifacts."""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Callable, Collection, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from ..converter import Converter, default_converter
from ..core.errors import RenderError
from ..core.image_resources import ImageResources
from ..observability import log_event
from ..core.response_warnings import (
    glyph_shape_layers_removed_warning, layout_overlap_warning, svg_assets_restored_warning,
    svg_layers_removed_warning,
)
from ..core.types import DEFAULT_CANVAS_SIZE, AgentInput, OutputFormat
from ..core.validators.animation_schema import validate_animation_schema
from ..core.validators.layout_offset import (
    NATURAL_SIZE, apply_proposals_in_place, detect_layout_offsets, log_fields as layout_offset_log_fields,
)
from ..core.validators.layout_overlap import check_layout_overlap
from ..core.validators.llm_svg_guard import check_text_sizes, clean_model_drawings
from ..core.validators.svg_assets import add_svg_namespace, add_svg_size
from ..core.validators.text_blocks import normalize_text_blocks
from ..core.validators.text_pivot import convert_text_anchors
from ..core.validators.z_order import layer_order_report, separate_tied_z, tied_layer_count
from .base import PipelineDeps

logger = logging.getLogger(__name__)

# z_ties_separated logs at most this many changed layers.
MAX_LOGGED_Z_CHANGES = 20


def finalize_generated_dsl(
    dsl: dict,
    inp: AgentInput,
    deps: PipelineDeps,
    logs: List[str],
    *,
    resolve_images: bool = False,
) -> None:
    """Apply deterministic DSL fixes after the LLM returns.

    Image retrieval runs through ``deps.asset_resolver``; without one
    (``None``) there is no retrieval.
    """
    width, height = inp.canvas_size or DEFAULT_CANVAS_SIZE
    dsl.setdefault("meta", {})["width"] = width
    dsl["meta"]["height"] = height

    if not resolve_images or not deps.config.retrieve_images:
        return
    if deps.asset_resolver is None:
        return

    try:
        resolved = deps.asset_resolver(dsl, topk=deps.config.retrieve_topk)
    except Exception as exc:
        logs.append(f"  image retrieval failed: {type(exc).__name__}: {exc}")
        return

    for item in resolved:
        fallback_note = " fallback" if item.get("fallback") else ""
        logs.append(
            f"  image retrieved{fallback_note}: layer={item['layer_id'] or '<unknown>'}, "
            f"query={item['query']!r}, url={item['url']}"
        )


def drop_model_svg_layers(
    dsl: Dict[str, Any],
    deps: PipelineDeps,
    logs: List[str],
    *,
    trace_id: str,
    pipeline: str,
    attempt: int,
    stage: str = "validate_dsl",
    user_urls: Collection[str] = (),
    keep_ids: Collection[str] = (),
    base_svg_assets: Optional[Mapping[str, Dict[str, Any]]] = None,
    text_specs: Sequence[Mapping[str, Any]] = (),
    keep_text_ids: Collection[str] = (),
    protect_ids: Collection[str] = (),
    base_text_sizes: Optional[Mapping[str, Optional[float]]] = None,
) -> List[Dict[str, Any]]:
    """Remove what the model drew itself (``llm_svg_guard.clean_model_drawings``):
    SVG layers other than one solid rectangle, and oversized text layers made
    only of shape glyphs (█ ■ ● ...); then ``check_text_sizes``.

    Call first on each fresh model response, before any other check or z
    rewrite. ``keep_ids``/``base_svg_assets``: an edit base's SVG layers (and
    copies of them) stay; ``text_specs``/``keep_text_ids``: text never
    touched (the caller's ``text_layers``, an edit base's layers);
    ``protect_ids``: groups never pruned; ``base_text_sizes``: an edit's
    base text sizes for the size check (``check_text_sizes``). Returns the response warnings
    (``svg_layers_removed`` / ``glyph_shape_layers_removed``, one entry each at
    most) and logs events of the same names. Never raises for the ban; an
    oversized model text raises ``OversizedTextError`` (retryable). A no-op
    returning ``[]`` with ``KIWIBEAT_ALLOW_LLM_SVG=1``. Not used by text_only.
    """
    if getattr(deps.config, "allow_llm_svg", False):
        return []
    warnings: List[Dict[str, Any]] = []
    svg_rows, glyph_rows = clean_model_drawings(
        dsl, user_urls=user_urls, keep_ids=keep_ids, base_svg_assets=base_svg_assets,
        text_specs=text_specs, keep_text_ids=keep_text_ids, protect_ids=protect_ids,
    )
    if svg_rows:
        log_event(logger, "svg_layers_removed", trace_id=trace_id, level=logging.WARNING, pipeline=pipeline,
                  attempt=attempt, count=len(svg_rows), layers=svg_rows)
        logs.append("  model-drawn SVG layers removed (solid rectangles only): "
                    f"{[(row['layer_id'], row['action']) for row in svg_rows]}")
        warnings.append(svg_layers_removed_warning(svg_rows, stage=stage))
    if glyph_rows:
        log_event(logger, "glyph_shape_layers_removed", trace_id=trace_id, level=logging.WARNING,
                  pipeline=pipeline, attempt=attempt, count=len(glyph_rows), layers=glyph_rows)
        logs.append("  text layers faking a colour block or shape with glyphs removed: "
                    f"{[(row['layer_id'], row['action']) for row in glyph_rows]}")
        warnings.append(glyph_shape_layers_removed_warning(glyph_rows, stage=stage))
    check_text_sizes(dsl, text_specs=text_specs, keep_text_ids=keep_text_ids, base_text_sizes=base_text_sizes)
    return warnings


def add_svg_namespaces(dsl: Dict[str, Any], *, trace_id: str, pipeline: str,
                       attempt: Optional[int] = None) -> List[str]:
    """``svg_assets.add_svg_namespace`` and ``add_svg_size`` on ``dsl`` in
    place, with their ``svg_namespace_added`` / ``svg_size_added`` events;
    call right before ``validate_svg_assets`` on the DSL that is returned (not
    on a filtered copy). Returns the layer ids whose namespace was added."""
    repaired = add_svg_namespace(dsl)
    if repaired:
        log_event(logger, "svg_namespace_added", trace_id=trace_id, pipeline=pipeline,
                  attempt=attempt, layer_ids=repaired)
    # Same kind of repair: a root <svg> without width / height has no
    # intrinsic size, and a WebGL player then draws a black box.
    sized = add_svg_size(dsl)
    if sized:
        log_event(logger, "svg_size_added", trace_id=trace_id, pipeline=pipeline,
                  attempt=attempt, layer_ids=sized)
    return repaired


def report_svg_assets_restored(
    layers: List[Dict[str, Any]],
    logs: List[str],
    *,
    trace_id: str,
    pipeline: str,
    attempt: int,
) -> List[Dict[str, Any]]:
    """Log ``svg_assets_restored`` for edit layers whose redrawn asset.svg was
    put back to the base; returns the response warnings (``[]`` when none)."""
    if not layers:
        return []
    log_event(logger, "svg_assets_restored", trace_id=trace_id, level=logging.WARNING, pipeline=pipeline,
              attempt=attempt, count=len(layers), layers=layers)
    logs.append("  drawn SVG assets / layers restored from the base: "
                f"{[(row['layer_id'], row.get('action')) for row in layers]}")
    return [svg_assets_restored_warning(layers, stage="validate_dsl")]


def finalize_text_blocks(dsl: Dict[str, Any], logs: List[str]) -> List[Dict[str, Any]]:
    """Move text style into the nested ``text`` block (``normalize_text_blocks``).

    Generation pipelines call it right after parsing each model response, so
    every validator and repair (``validate_text_layers`` included) reads and
    writes the block that is returned, and once more as the last rewrite
    before conversion: an idempotent safety net, so the returned DSL, its
    upload and the Lottie/GE inputs all carry the nested block.
    """
    rows = normalize_text_blocks(dsl)
    if rows:
        logs.append(f"  text block added to text layers: {[row['layer_id'] for row in rows]}")
    return rows


def convert_text_pivots(
    dsl: Dict[str, Any],
    specs: Iterable[Dict[str, Any]],
    logs: List[str],
    *,
    trace_id: str,
    pipeline: str,
    attempt: int,
) -> List[Dict[str, Any]]:
    """Convert model text anchors (written from the text box's top-left) to the
    text origin's frame (``validators.text_pivot``) and log what changed.

    Not idempotent: call exactly once per model response, after
    ``validate_text_layers`` (width / height already match the specs) and
    before ``apply_rotations`` (the wrappers read the converted anchor).
    """
    rows = convert_text_anchors(dsl, list(specs or ()))
    if not rows:
        return rows
    log_event(logger, "text_anchor_converted", trace_id=trace_id, pipeline=pipeline,
              attempt=attempt, layers=rows)
    converted = [row["layer_id"] for row in rows if row["converted"]]
    skipped = [f"{row['layer_id']}:{row['reason']}" for row in rows if not row["converted"]]
    logs.append("  text anchors converted from the box top-left to the text origin (alignment point on the baseline) "
                f"(layout at 0 s unchanged): {converted}" + (f", not converted {skipped}" if skipped else ""))
    return rows


def _meta_size(meta: Any) -> Optional[Tuple[float, float]]:
    """Pixel size enrichment read for one meta (``extra["image_width"/"image_height"]``), None when unknown."""
    extra = getattr(meta, "extra", None) or {}
    width, height = extra.get("image_width"), extra.get("image_height")
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in (width, height)):
        return float(width), float(height)
    return None


def _image_sizes(inp: AgentInput, layer_metas: Sequence[Any]) -> List[Optional[List[float]]]:
    """Pixel size of each ``layer_urls`` image (None when unknown), from the
    meta at the same index when its URL is that entry's; otherwise from the
    metas of that URL, only when they all read the same size."""
    metas = list(layer_metas or [])
    if not metas:  # no enrichment at all: no size stage
        return []
    by_url: Dict[Any, List[Optional[Tuple[float, float]]]] = {}
    for meta in metas:
        by_url.setdefault(getattr(meta, "url", None), []).append(_meta_size(meta))
    sizes: List[Optional[List[float]]] = []
    for i, url in enumerate(inp.layer_urls or []):
        if i < len(metas) and getattr(metas[i], "url", None) == url:
            size = _meta_size(metas[i])
        else:
            found = by_url.get(url) or [None]
            size = found[0] if all(s is not None and s == found[0] for s in found) else None
        sizes.append(list(size) if size else None)
    return sizes


def repair_layout_offsets(
    dsl: Dict[str, Any],
    inp: AgentInput,
    deps: PipelineDeps,
    logs: List[str],
    *,
    trace_id: str,
    pipeline: str,
    check: Optional[Callable[[Dict[str, Any]], Any]] = None,
    layer_metas: Sequence[Any] = (),
) -> List[Dict[str, Any]]:
    """Repair layers whose anchor and position the model paired the wrong way,
    or wrote in canvas coordinates inside a translated group, and layers it
    wrote at their image's pixel size instead of their box's size
    (``validators.layout_offset``), and log what was found.

    ``layer_metas`` (the enriched metas, one per ``layer_urls`` entry)
    supply the image pixel sizes of the size fit (``_image_sizes``); a
    layer whose image size is unknown is not fitted.

    Runs only for requests with ``layer_positions``. ``layout_offset_mode``:
    ``repair`` (the default) shifts the proposed position tracks
    of ``dsl`` in place and returns the applied proposals (the caller adds the
    ``layer_positions_corrected`` warning and drops any compile made before);
    ``log`` never changes the DSL and returns ``[]`` (observe only);
    ``off`` does nothing.

    The shifts are validated on a copy first: ``check`` (default
    ``validate_animation_schema``; the particle pipeline passes its ordinary
    view and particle structure checks) must pass on the repaired copy before
    anything reaches ``dsl``. Any failure (detection, application, check)
    leaves ``dsl`` exactly as it was, is logged as
    ``layout_offset_check_failed`` and never fails the request. Events, one
    per request: ``layout_offset_detected`` when a layer never comes within
    20 px of its requested position or a repair applies, else
    ``layout_offset_checked``; plus ``layout_offset_repaired`` with the
    applied proposals.
    """
    mode = getattr(deps.config, "layout_offset_mode", "repair")
    if mode == "off" or not any(inp.layer_positions or []):
        return []
    try:
        report = detect_layout_offsets(
            dsl,
            layer_urls=inp.layer_urls,
            layer_positions=inp.layer_positions,
            canvas_size=inp.canvas_size,
            text_specs=inp.text_layers,
            layer_rotations=inp.layer_rotations,
            image_sizes=_image_sizes(inp, layer_metas),
        )
    except Exception as exc:  # never fail the request on its bugs
        log_event(logger, "layout_offset_check_failed", trace_id=trace_id, level=logging.WARNING,
                  pipeline=pipeline, stage="detect", error_type=type(exc).__name__, error_message=str(exc)[:500])
        return []
    fields = layout_offset_log_fields(report)
    applied: List[Dict[str, Any]] = []
    if mode != "log" and report["proposals"]:
        try:
            applied = apply_proposals_in_place(dsl, report, check=check or validate_animation_schema)
        except Exception as exc:  # dsl is untouched: the shifts only reach it after the check
            log_event(logger, "layout_offset_check_failed", trace_id=trace_id, level=logging.WARNING,
                      pipeline=pipeline, stage="repair", error_type=type(exc).__name__,
                      error_message=str(exc)[:500], proposals=report["proposals"][:30])
            applied = []
    # A layer that rests off its box but passes through it (entry/exit
    # motion) is common and not an offset in the layout.py sense: only a
    # layer that never reaches its box, or a repair, is a detection.
    if fields["offset_count"] or fields["would_fix_count"]:
        log_event(logger, "layout_offset_detected", trace_id=trace_id, level=logging.WARNING,
                  pipeline=pipeline, mode=mode, **fields)
        if mode == "log":
            logs.append(f"  position offset (logged only, not changed): {fields['rest_offset_count']} layers rest "
                        f">20px off their requested position, {fields['would_fix_count']} fixable, "
                        f"{fields['unresolved_count']} not fixable")
        elif not applied:
            logs.append(f"  position offset (not fixed): {fields['rest_offset_count']} layers rest >20px off "
                        f"their requested position, {fields['unresolved_count']} never reach it")
    else:
        log_event(logger, "layout_offset_checked", trace_id=trace_id, pipeline=pipeline,
                  checked_images=report["checked_images"], checked_texts=report["checked_texts"],
                  rest_offset_count=fields["rest_offset_count"],
                  **({"skipped": report["skipped"]} if report.get("skipped") else {}))
    if applied:
        log_event(logger, "layout_offset_repaired", trace_id=trace_id, pipeline=pipeline,
                  count=len(report["would_fix"]), proposals=applied[:30],
                  unresolved=report["unresolved"][:30])
        fits = [row for row in applied if row["rule"] == NATURAL_SIZE]
        shifts = [row for row in applied if row["rule"] != NATURAL_SIZE]
        lines = []
        if fits:
            lines.append("  layer size fitted to the requested box (the model wrote the image's pixel size; "
                         "anchor scaled, position track shifted with it, motion unchanged): "
                         f"{[(row['layer'], row['size_from'], row['size'], row['delta']) for row in fits]}")
        if shifts:
            lines.append("  position offset fixed (anchor and position paired the wrong way, or group coordinates "
                         "not converted; whole position track shifted, motion unchanged): "
                         f"{[(row['layer'], row['rule'], row['delta']) for row in shifts]}")
        if report["unresolved"]:
            lines[-1] += f", still not reaching the requested position: {report['unresolved']}"
        for line in lines:  # append: PipelineLog emits each line
            logs.append(line)
    return applied


def recheck_overlap_warnings(
    warnings: List[Dict[str, Any]],
    dsl: Dict[str, Any],
    metas: Sequence[Any],
    text_specs: Sequence[Dict[str, Any]],
    *,
    trace_id: str,
    pipeline: str,
) -> None:
    """Re-derive ``layout_overlap_unresolved`` entries of ``warnings`` (in
    place) from ``dsl`` after ``repair_layout_offsets`` moved layers: an entry
    is rebuilt from the repaired layout (same stage and reason), or dropped
    when the repaired layout no longer overlaps. A check failure is logged
    and keeps the entries as they are.
    """
    positions = [i for i, item in enumerate(warnings) if item.get("code") == "layout_overlap_unresolved"]
    if not positions:
        return
    try:
        report = check_layout_overlap(dsl, metas, text_specs)
    except Exception as exc:  # advisory check: never fail the request on its bugs
        log_event(logger, "layout_overlap_check_failed", trace_id=trace_id, level=logging.WARNING,
                  pipeline=pipeline, stage="after_layout_offset_repair",
                  error_type=type(exc).__name__, error_message=str(exc)[:500])
        return
    log_event(logger, "layout_overlap_checked", trace_id=trace_id, pipeline=pipeline,
              stage="after_layout_offset_repair", **report.log_fields())
    for i in reversed(positions):
        old = warnings[i]
        if report.violations:
            warnings[i] = layout_overlap_warning(report, stage=old.get("stage") or "postprocess",
                                                 reason=old.get("reason") or "attempts_exhausted")
        else:
            del warnings[i]


def separate_z_ties(
    dsl: Dict[str, Any],
    deps: PipelineDeps,
    logs: List[str],
    *,
    trace_id: str,
    pipeline: str,
    locked_ids: Collection[Any] = frozenset(),
    particle_groups: Iterable[Iterable[Any]] = (),
) -> List[Dict[str, Any]]:
    """Give tied sibling z values distinct ones (``validators.z_order``).

    Call after the rotation wrappers and before the final compile; a compile
    cached before it is stale when this returns changes. Logs one
    ``z_ties_separated`` event when anything moved. Off with
    ``KIWIBEAT_SEPARATE_TIED_Z=0`` (returns ``[]``).
    """
    if not getattr(deps.config, "separate_tied_z", True):
        return []
    changes = separate_tied_z(dsl, locked_ids=locked_ids, particle_groups=particle_groups)
    if changes:
        log_event(logger, "z_ties_separated", trace_id=trace_id, pipeline=pipeline,
                  count=len(changes), changes=changes[:MAX_LOGGED_Z_CHANGES])
        logs.append(f"  tied sibling z values separated (stacking kept): {len(changes)}")
    return changes


def count_tied_layers(dsl: Dict[str, Any], particle_groups: Iterable[Iterable[Any]] = ()) -> Optional[int]:
    """``tied_layer_count`` for ``observe_layer_order``; None if it fails (never raises)."""
    try:
        return tied_layer_count(dsl, particle_groups=particle_groups)
    except Exception:  # observe-only
        return None


def observe_layer_order(
    dsl: Dict[str, Any],
    inp: AgentInput,
    *,
    trace_id: str,
    pipeline: str,
    tied_before: Optional[int],
    particle_groups: Iterable[Iterable[Any]] = (),
) -> None:
    """Log ``layer_order_checked`` (observe-only) for layer_urls requests with
    ``layer_positions``: overlapping requested boxes, those the output stacks
    against the bottom-to-top ``layer_urls`` order, and sibling z ties before
    (``tied_before``, counted before ``separate_z_ties``) and after. Call after
    the rotation wrappers and ``separate_z_ties``, before the output URLs are
    published. A failure is logged and never fails the request.
    """
    try:
        if not inp.layer_urls or not any(inp.layer_positions or []):
            return
        if len(set(inp.layer_urls)) != len(inp.layer_urls):
            log_event(logger, "layer_order_checked", trace_id=trace_id, pipeline=pipeline,
                      skipped="duplicate_urls")
            return
        report = layer_order_report(dsl, inp.layer_urls, inp.layer_positions)
        log_event(logger, "layer_order_checked", trace_id=trace_id, pipeline=pipeline,
                  tied_before=tied_before,
                  tied_after=tied_layer_count(dsl, particle_groups=particle_groups), **report)
    except Exception as exc:  # observe-only: never fail the request on its bugs
        log_event(logger, "layer_order_check_failed", trace_id=trace_id, level=logging.WARNING,
                  pipeline=pipeline, error_type=type(exc).__name__, error_message=str(exc)[:500])


def write_output_artifacts(
    *,
    run_dir: Path | None,
    dsl: Dict[str, Any],
    lottie: Optional[Dict[str, Any]],
    inp: AgentInput,
    logs: List[str],
    image_resources: ImageResources | None = None,
    image_asset_mode: str = "url",
    converter: Optional[Converter] = None,
) -> Tuple[str, str]:
    """Write dsl/lottie/ge files and return ``(lottie_json, ge_json)``.

    If *run_dir* is None, file writes are skipped but the JSON strings
    are still returned (useful when debug mode is off). GE output goes
    through ``converter.lottie_to_ge`` (None: ``default_converter()``).

    ``lottie`` is None when no converter compiled the DSL: for IR no Lottie
    file is written and the Lottie JSON is ``""``; Lottie or GE output
    raises ``RenderError`` (stage ``dsl_to_lottie``), as does GE output
    without a converter. (``run`` already rejects such a request before the
    model call; this is a defensive check for pipelines called directly.)
    """
    output_format = _normalize_output_format(inp.output_format)
    if output_format == OutputFormat.GE and converter is None:
        converter = default_converter()
    if output_format in (OutputFormat.LOTTIE, OutputFormat.GE) and (
            lottie is None or (output_format == OutputFormat.GE and converter is None)):
        error = RenderError(
            f"output_format={output_format.value} needs a converter (DSL → Lottie"
            f"{' → GE' if output_format == OutputFormat.GE else ''}); none is configured: "
            "pass converter= to run(), or ask for output_format=ir"
        )
        error.stage = "dsl_to_lottie"
        raise error
    resources = image_resources or ImageResources()
    before = resources.uploaded_count
    resources.normalize_dsl(dsl)
    if output_format in (OutputFormat.LOTTIE, OutputFormat.GE) and image_asset_mode == "url":
        resources.normalize_lottie(lottie)
    if resources.uploaded_count != before:
        logs.append(f"  embedded images published as URLs: {resources.uploaded_count - before} uploaded")
    dsl_text = json.dumps(dsl, indent=2, ensure_ascii=False)
    if run_dir is not None:
        (run_dir / "dsl.json").write_text(dsl_text, encoding="utf-8")

    lottie_text = json.dumps(lottie, indent=2, ensure_ascii=False) if lottie is not None else ""
    if run_dir is not None and output_format in (OutputFormat.LOTTIE, OutputFormat.GE):
        (run_dir / "lottie.json").write_text(lottie_text, encoding="utf-8")

    ge_text = ""
    if output_format == OutputFormat.GE:
        _tmp_ge_dir = None
        try:
            ge_work_dir = run_dir
            if ge_work_dir is None:
                import tempfile
                import shutil
                _tmp_ge_dir = Path(tempfile.mkdtemp(prefix="lottie2ge_"))
                ge_work_dir = _tmp_ge_dir
            ge, metadata = converter.lottie_to_ge(lottie, work_dir=ge_work_dir)
        finally:
            if _tmp_ge_dir is not None:
                import shutil
                shutil.rmtree(_tmp_ge_dir, ignore_errors=True)
        ge_text = json.dumps(ge, indent=2, ensure_ascii=False)
        if run_dir is not None:
            (run_dir / "ge.json").write_text(ge_text, encoding="utf-8")
        unsupported = metadata.get("unsupported") or []
        if unsupported:
            logs.append(f"Lottie → GE ok, unsupported={unsupported}")
        else:
            logs.append("Lottie → GE ok")

    return lottie_text, ge_text


def _normalize_output_format(value: OutputFormat | str) -> OutputFormat:
    if isinstance(value, OutputFormat):
        return value
    try:
        return OutputFormat(str(value))
    except ValueError:
        return OutputFormat.IR


def without_layer_asset_sources(
    dsl: Dict[str, Any],
    sources: Iterable[str],
) -> Dict[str, Any]:
    """Return a deep copy of *dsl* with type=layer layers whose asset.source is in
    *sources* removed. Used to skip e.g. source=retrieved layers before SVG
    validation (the SVG validator only understands llm_svg / user). Shared by the
    text-only and edit pipelines."""
    source_set: Set[str] = set(sources)
    cloned = copy.deepcopy(dsl)
    cloned["layers"] = _filter_layers_by_asset_source(cloned.get("layers") or [], source_set)
    return cloned


def _filter_layers_by_asset_source(
    layers: List[Dict[str, Any]],
    sources: Set[str],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        asset = layer.get("asset")
        if layer.get("type") == "layer" and isinstance(asset, dict) and asset.get("source") in sources:
            continue
        if layer.get("children"):
            layer["children"] = _filter_layers_by_asset_source(layer.get("children") or [], sources)
        out.append(layer)
    return out
