"""Normalize hidden constant waits without relaxing the output DSL contract."""

from __future__ import annotations

import copy

from .animation_schema import (
    _ANIM_PROPS, _iter_layers, _numeric_lists_equal, _validate_curves,
    validate_animation_schema,
)


def normalize_hidden_wait_resets(dsl: dict) -> list[dict]:
    """Splitter source-layout caller only: a root image may reset position/scale while invisible.

    Change only fully transparent, originally constant waits, before or after
    visible motion. Between visible segments a hidden wait can bridge their
    endpoints. Visible segments and opacity remain untouched.
    Prepare changes on a copy so other invalid fields cannot be masked or partly
    rewritten when validation fails.
    """
    candidate = copy.deepcopy(dsl)
    entries = list(_iter_layers(candidate.get("layers"), "layers"))
    parents = {layer.get("parent") for layer, _ in entries if layer.get("parent")}
    duration = candidate.get("meta", {}).get("duration")
    if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
        validate_animation_schema(dsl)
    reports = []
    changes = []
    for layer, path in entries:
        # All original curve endpoints must be valid, including the endpoints
        # that will disappear from the hidden wait after normalization.
        for name in _ANIM_PROPS:
            prop = layer.get(name)
            if isinstance(prop, dict) and prop.get("a") is True and isinstance(prop.get("animation"), list):
                for curve in prop["animation"]:
                    _validate_curves([curve], name, path + "." + name, duration)
        opacity = layer.get("opacity")
        if not isinstance(opacity, dict):
            continue
        if opacity.get("a") is True:
            curves = opacity.get("animation")
            if not isinstance(curves, list) or not curves:
                continue
            _validate_curves(curves, "opacity", path + ".opacity", duration)
        if (layer.get("type") != "layer" or layer.get("parent") or layer.get("children")
                or ".children" in path or layer.get("id") in parents):
            continue
        for name in ("position", "scale"):
            prop = layer.get(name)
            if not isinstance(prop, dict) or prop.get("a") is not True:
                continue
            curves = prop.get("animation")
            if not isinstance(curves, list):
                continue
            for report in _normalize_waits(curves, opacity, name):
                reports.append({"layer_id": layer["id"], "property": name, **report})
                changes.append((path, name))
    validate_animation_schema(candidate)
    originals = {path: layer for layer, path in _iter_layers(dsl.get("layers"), "layers")}
    candidates = dict((path, layer) for layer, path in entries)
    for path, name in changes:
        originals[path][name] = candidates[path][name]
    return reports


def _normalize_waits(curves, opacity, name):
    # Treat adjacent hidden waits together so fixing one boundary cannot break
    # the other. No segments, times, easing, opacity or visible endpoints change.
    eligible = [(_numeric_lists_equal(c["start"], c["end"])
                 and not any(any(v != 0 for v in c.get(k, [])) for k in ("in", "out"))
                 and _hidden_interval(opacity, *c["t"])) for c in curves]
    reports = []
    index = 0
    while index < len(curves):
        if not eligible[index]:
            index += 1
            continue
        first = index
        while (index + 1 < len(curves) and eligible[index + 1]
               and curves[index]["t"][1] == curves[index + 1]["t"][0]):
            index += 1
        last = index
        index += 1
        left = curves[first - 1] if first else None
        right = curves[last + 1] if last + 1 < len(curves) else None
        if ((left and left["t"][1] != curves[first]["t"][0])
                or (right and curves[last]["t"][1] != right["t"][0])
                or not (left or right)):
            continue
        start = left["end"] if left else right["start"]
        end = right["start"] if right else start
        block = curves[first:last + 1]
        if name == "position" and any(v[2] != start[2] for v in
                [end, *[c[k] for c in block for k in ("start", "end")]]):
            continue
        # Keep already continuous waits intact, even if they contain several
        # tiny, validator-tolerated differences.
        boundaries = ([left] if left else []) + block + ([right] if right else [])
        if all(_numeric_lists_equal(a["end"], b["start"]) for a, b in zip(boundaries, boundaries[1:])):
            continue
        for offset, curve in enumerate(block):
            new_start = start
            new_end = end if offset == len(block) - 1 else start
            if curve["start"] == new_start and curve["end"] == new_end:
                continue
            reports.append({"segment": first + offset, "hidden_interval": list(curve["t"]),
                            "before": list(curve["start"]), "after": list(new_start),
                            "before_end": list(curve["end"]), "after_end": list(new_end),
                            "reason": "constant_invisible_wait_reset"})
            curve["start"], curve["end"] = list(new_start), list(new_end)
    return reports


def _hidden_interval(opacity, start, end):
    if opacity.get("a") is False:
        return opacity.get("value") == 0
    if opacity.get("a") is not True:
        return False
    cursor = start
    for curve in opacity.get("animation", []):
        left, right = curve["t"]
        if right <= cursor or left >= end:
            continue
        if left > cursor or curve["start"] != [0] or curve["end"] != [0]:
            return False
        cursor = min(end, right)
    return cursor == end
