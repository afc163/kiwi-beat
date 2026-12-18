"""Caller-facing ``warnings`` of a successful run.

A warning means the request succeeded but part of it was adjusted or not
honoured. Each entry is a small JSON object::

    {"code": str, "stage": str, "layer_id": str | None, "path": str | None,
     "message": str, ...code-specific numbers}

Codes are part of the public contract (``docs/error-codes.md``): add new
ones, never rename or reuse. Messages are English and built from the entry's
structured fields; they are for people and logs, never sent to the model.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from .validators.layout_overlap import violation_text

PARTICLE_STAGE = "validate_particle_dsl"

_PARTICLE_AUDIT_MESSAGES = {
    # Generic fallbacks; _over_budget_message formats the entry's numbers.
    "size_over_budget": "particle area size is over the engineering budget; kept, not rejected",
    "position_over_budget": "particle position is outside the engineering budget range; kept, not rejected",
    "capacity_over_budget": "the estimated on-screen particle count is over the limit; maxCount capped at {cap}",
    "maxcount_runtime_capped": "maxCount is over the GE runtime limit; capped at {cap}",
}
_CLAMP_MESSAGES = {
    "schedule_restored": ("the model's burst timing edit is outside the allowed range (duration or effective "
                          "rounds); the source burst timing was restored (count kept)"),
    "schedule_retimed": ("the model's burst timing edit cannot fit the requested rounds; the source "
                         "time/interval were restored and cycles clamped to {cycles}"),
}
_RETIMED_FALLBACK = ("the model's burst timing edit cannot fit the requested rounds; the source "
                     "time/interval were restored and cycles clamped")
_RESERVED_KEYS = {"code", "stage", "layer_id", "path", "message"}


def _entry(code: str, stage: str, message: str, *, layer_id: Any = None,
           path: Any = None, extra: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    entry: Dict[str, Any] = {
        "code": code,
        "stage": stage,
        "layer_id": layer_id,
        "path": path,
        "message": message,
    }
    for key, value in (extra or {}).items():
        if key not in _RESERVED_KEYS:
            entry[key] = value
    return entry


def _pair(value: Any) -> str:
    x, y = value
    return f"({x:g}, {y:g})"


def _over_budget_message(item: Mapping[str, Any]) -> Optional[str]:
    """Numbers of a size/position over-budget entry (the source or the kept edit)."""
    code = item.get("code")
    try:
        if code == "size_over_budget":
            return (f"particle area size {item['width']:g}×{item['height']:g} is over the engineering budget "
                    f"{item['budget_width']:g}×{item['budget_height']:g}"
                    f" (source {item['source_width']:g}×{item['source_height']:g}); kept, not rejected")
        if code == "position_over_budget":
            (x_min, x_max), (y_min, y_max) = item["budget_x"], item["budget_y"]
            return (f"particle position {_pair(item['position'])} is outside the engineering budget range "
                    f"x∈[{x_min:g}, {x_max:g}], y∈[{y_min:g}, {y_max:g}]"
                    f" (source {_pair(item['source_position'])}); kept, not rejected")
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _clamp_message(item: Mapping[str, Any]) -> str:
    reason = item.get("reason")
    if reason == "schedule_retimed":
        applied = item.get("applied")
        cycles = applied.get("cycles") if isinstance(applied, Mapping) else None
        if cycles is None:
            return _RETIMED_FALLBACK
        return _CLAMP_MESSAGES["schedule_retimed"].format(cycles=cycles)
    return _CLAMP_MESSAGES.get(reason) or (
        f"the model's edit of {item.get('path')} is outside the allowed range; clamped to {item.get('applied')}"
    )


def particle_audit_warnings(audit: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Warnings from ``validate_and_restore_particle_dsl``'s audit."""
    out: List[Dict[str, Any]] = []
    for item in audit.get("warnings") or []:
        code = str(item.get("code") or "particle_warning")
        if code == "particle_edit_clamped":
            message = _clamp_message(item)
        else:
            message = _over_budget_message(item) or _PARTICLE_AUDIT_MESSAGES.get(
                code, "particle parameters were adjusted to the engineering limits").format(cap=item.get("cap"))
        out.append(_entry(code, PARTICLE_STAGE, message, layer_id=item.get("layer_id"),
                          path=item.get("path"), extra=item))
    for item in audit.get("restored_read_only_fields") or []:
        if item.get("path") != "id":
            continue
        out.append(_entry(
            "particle_id_restored", PARTICLE_STAGE,
            f"the model changed the Particle Layer id to {item.get('from')}; restored to the source id "
            f"{item.get('to')}",
            layer_id=item.get("layer_id"), path="id",
            extra={"from": item.get("from"), "to": item.get("to"), "reason": item.get("reason")},
        ))
    return out


def unsupported_intent_warning(matches: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Request text asked for particle timing the V1 contract cannot express."""
    texts = [str(item.get("text")) for item in matches]
    return _entry(
        "particle_intent_unsupported", "request_setup",
        "the particle contract cannot stop or fade a whole particle group at a set time; these requests "
        "were not applied: " + "; ".join(texts),
        extra={"matches": [dict(item) for item in matches]},
    )


def layout_overlap_warning(report: Any, *, stage: str, reason: str) -> Dict[str, Any]:
    """Images still pile up / sit off canvas in the returned layout."""
    violations: Iterable[Mapping[str, Any]] = getattr(report, "violations", None) or []
    violations = list(violations)
    texts = [violation_text(row) for row in violations[:6]]
    return _entry(
        "layout_overlap_unresolved", stage,
        "images still overlap or sit off canvas; the layout is returned as it is"
        + (": " + "; ".join(texts) if texts else ""),
        extra={"reason": reason, "violation_count": len(violations)},
    )


def animation_missing_warning(layer_count: int, *, stage: str, reason: str) -> Dict[str, Any]:
    """Every layer of the returned DSL is static: retries did not add motion."""
    return _entry(
        "animation_missing", stage,
        f"the result has no animation (all {layer_count} layers are static) and retries did not change "
        "that; returned as a still picture",
        extra={"reason": reason, "layer_count": layer_count},
    )


def anchor_animation_unsupported_warning(layer_ids: Sequence[str], *, stage: str) -> Dict[str, Any]:
    """Layers of an edit result keep the anchor animation their base DSL
    already had. design-bridge plays the anchor static at its first value
    (its warning P015), so that part of the motion does not play there.
    A new anchor animation is an error instead
    (``validators.animation_schema.reject_anchor_motion``).
    """
    ids = [str(layer_id) for layer_id in layer_ids]
    shown = ", ".join(ids[:6]) + (f" and {len(ids) - 6} more" if len(ids) > 6 else "")
    return _entry(
        "anchor_animation_unsupported", stage,
        f"{len(ids)} layer(s) keep the anchor animation of the base DSL ({shown}); design-bridge plays "
        "the anchor static at its first value, so that motion does not play there",
        layer_id=ids[0] if len(ids) == 1 else None,
        extra={"count": len(ids), "layer_ids": ids},
    )


_LAYER_ORDER_MESSAGES = {
    "duplicate_urls": ("layer_urls has duplicate links, so no layer has a definite place in the order; the "
                       "layers were not put in the order passed"),
    "attempts_exhausted": ("the layers could not be put in the order passed within the retries; returned with "
                           "the stacking the model chose"),
    "later_attempt_failed": ("a later attempt failed; returned an earlier result, which does not keep the "
                             "order passed"),
    "postprocess_conflict": ("after the rotation wrappers or the sibling z separation the stacking no longer "
                             "matches the order passed; returned with the current stacking"),
}


def layer_order_warning(*, stage: str, reason: str) -> Dict[str, Any]:
    """preserve_layer_order was requested but the returned DSL does not keep it.

    ``reason``: ``duplicate_urls``, ``attempts_exhausted``,
    ``later_attempt_failed`` or ``postprocess_conflict``.
    """
    return _entry("layer_order_unresolved", stage, _LAYER_ORDER_MESSAGES[reason], extra={"reason": reason})


def layer_positions_corrected_warning(proposals: Sequence[Mapping[str, Any]], *, stage: str) -> Dict[str, Any]:
    """Layers the model placed with anchor and position paired the wrong way,
    or with canvas coordinates inside a translated group, were shifted onto
    their ``layer_positions``; layers it wrote at their image's pixel size
    were fitted to their box (``validators.layout_offset``).

    ``proposals``: the applied ``{layer, rule, delta, fixes}`` rows. A group
    proposal contributes one row per repaired child, with ``via_group``; a
    ``natural_size`` fit one row with ``size_from`` / ``size_to``. ``count``
    is the number of layers (a layer both fitted and shifted has two rows).
    """
    rows: List[Dict[str, Any]] = []
    for item in proposals:
        delta = [item["delta"][0], item["delta"][1]]
        rule = str(item.get("rule", ""))
        if rule.startswith("group_"):
            for child in item.get("fixes") or []:
                rows.append({"layer_id": child, "rule": item["rule"], "delta": list(delta),
                             "via_group": item["layer"]})
        elif rule == "natural_size":
            rows.append({"layer_id": item["layer"], "rule": item["rule"], "size_from": list(item["size_from"]),
                         "size_to": list(item["size"]), "delta": delta})
        else:
            rows.append({"layer_id": item["layer"], "rule": item["rule"], "delta": delta})
    count = len(dict.fromkeys(row["layer_id"] for row in rows))
    if any(row["rule"] == "natural_size" for row in rows):
        message = (f"{count} layer(s) did not match layer_positions in position or size (anchor and position "
                   "paired the wrong way, coordinates not converted into a group, or width/height written at "
                   "the image's pixel size); fitted to the requested boxes, motion unchanged")
    else:
        message = (f"{count} layer(s) did not match layer_positions (anchor and position paired the wrong way, "
                   "or coordinates not converted into a group); shifted onto the requested positions, "
                   "motion unchanged")
    return _entry(
        "layer_positions_corrected", stage, message,
        extra={"count": count, "layers": rows},
    )


def _layer_names(layers: Sequence[Mapping[str, Any]]) -> str:
    names = [str(row.get("name") or row.get("layer_id")) for row in layers]
    return ", ".join(names[:6]) + (f" ({len(names)} in total)" if len(names) > 6 else "")


def _by_action(layers: Sequence[Mapping[str, Any]], phrases: Mapping[str, str]) -> str:
    """"removed: a, b; turned into groups: c" in the order of ``phrases``."""
    parts = []
    for action, phrase in phrases.items():
        rows = [row for row in layers if row.get("action", "removed") == action]
        if rows:
            parts.append(f"{phrase}: {_layer_names(rows)}")
    return "; ".join(parts)


_REMOVED_PHRASES = {
    "removed": "removed",
    "grouped": "layers with children turned into groups (drawing removed; children, transforms and timing kept)",
    "pruned": "groups left empty by this removed too",
}


def svg_layers_removed_warning(layers: Sequence[Mapping[str, Any]], *, stage: str) -> Dict[str, Any]:
    """The model drew SVG layers other than a solid rect (not allowed).

    ``layers``: ``[{"layer_id", "name", "action"}]`` from
    ``llm_svg_guard.clean_model_drawings``; action ``removed``, ``grouped``
    or ``pruned``.
    """
    drawn = sum(1 for row in layers if row.get("action", "removed") != "pruned")
    return _entry(
        "svg_layers_removed", stage,
        f"the model drew {drawn} SVG layer(s); only solid rectangles are supported; "
        f"{_by_action(layers, _REMOVED_PHRASES)}",
        extra={"count": len(layers), "layers": [dict(row) for row in layers]},
    )


def glyph_shape_layers_removed_warning(layers: Sequence[Mapping[str, Any]], *, stage: str) -> Dict[str, Any]:
    """The model faked colour blocks or shapes with oversized glyph text
    (█ ■ ● ...): those layers were taken out like ``svg_layers_removed``."""
    drawn = sum(1 for row in layers if row.get("action", "removed") != "pruned")
    return _entry(
        "glyph_shape_layers_removed", stage,
        f"the model faked colour blocks or shapes with {drawn} oversized glyph text layer(s) (such as █ ■ ●); "
        f"{_by_action(layers, _REMOVED_PHRASES)}",
        extra={"count": len(layers), "layers": [dict(row) for row in layers]},
    )


_RESTORED_PHRASES = {
    "restored": "redrawn assets restored from the base",
    "reverted": "base layers turned into SVG drawings restored",
    "reinserted": "base SVG layers replaced by a new drawing put back in place",
    "not_reinserted": ("base SVG layers replaced by a new drawing that cannot go back (their group was deleted "
                       "or they fall outside the new duration), deleted with the edit"),
}


def svg_assets_restored_warning(layers: Sequence[Mapping[str, Any]], *, stage: str) -> Dict[str, Any]:
    """An edit changed SVG content of its base; the base version is kept.

    ``action``: ``restored`` (a redrawn asset.svg put back), ``reverted`` (a
    base layer that was not SVG turned into one, restored to its base
    version), ``reinserted`` (a base SVG layer replaced by a new, removed
    drawing, put back at its base place) or ``not_reinserted`` (such a layer
    that could not go back; ``reason`` ``parent_missing`` or ``duration``).
    """
    return _entry(
        "svg_assets_restored", stage,
        "the edit changed SVG drawings of the base, which cannot be redrawn; "
        + _by_action(layers, _RESTORED_PHRASES),
        extra={"count": len(layers), "layers": [dict(row) for row in layers]},
    )


_PARTICLE_EDIT_IGNORED_MESSAGES = {
    "target_layers": ("target layer {layer_id} is a Particle Layer; edits do not change particles, so it was "
                      "dropped from the targets"),
    "restored": ("the model changed Particle Layer {layer_id} or its wrapper group; restored from the base "
                 "(the wrapper group keeps only a change of its position z)"),
    "reinserted": ("the model deleted Particle Layer {layer_id} or its wrapper group; put back from the base at "
                   "its place"),
}


def particle_edit_ignored_warning(layer_id: str, *, stage: str, reason: str,
                                  wrapper_id: Optional[str] = None) -> Dict[str, Any]:
    """An edit request touched a Particle Layer of its base; the base version is kept.

    ``reason``: ``target_layers`` (named in target_layers), ``restored`` (the
    model changed it) or ``reinserted`` (the model dropped it).
    """
    message = _PARTICLE_EDIT_IGNORED_MESSAGES[reason].format(layer_id=layer_id)
    return _entry(
        "particle_edit_ignored", stage,
        message + "; for particle changes send a generation request with particle_effects",
        layer_id=layer_id, extra={"reason": reason, "wrapper_id": wrapper_id},
    )


def warning_codes(warnings: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for item in warnings:
        code = str(item.get("code"))
        counts[code] = counts.get(code, 0) + 1
    return counts
