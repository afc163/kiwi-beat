"""Recover empty position animations only from unambiguous input geometry."""

from __future__ import annotations

import copy
import math
from collections import Counter
from typing import Iterable, Optional, Set

from ..errors import ValidationError
from ..types import LayerSplitResult
from .animation_schema import normalize_animation_schema, validate_animation_schema


_GEOMETRY = ("type", "width", "height", "anchor", "rotation", "scale", "time_range")


def restore_empty_positions(
    dsl: dict,
    *,
    base_dsl: Optional[dict] = None,
    layer_metas: Iterable[LayerSplitResult] = (),
    layer_ids: Optional[Set[str]] = None,
) -> list[str]:
    """Leave invalid positions untouched when identity or coordinates are unclear.

    Base edits reuse a valid original property, including its animation. A bbox
    can recover x/y only for an unscaled, unrotated root with the same dimensions
    and an explicit finite z in the returned position.value. Never invent z.
    Other broken animation fields still go through normal validation/retries.
    """
    entries = list(_entries(dsl.get("layers")))
    ids = Counter(layer.get("id") for layer, _ in entries if isinstance(layer.get("id"), str))
    current = {layer["id"]: (layer, parent) for layer, parent in entries
               if isinstance(layer.get("id"), str) and ids[layer["id"]] == 1}
    originals = {}
    if base_dsl is not None:
        original_entries = list(_entries(base_dsl.get("layers")))
        original_ids = Counter(layer.get("id") for layer, _ in original_entries
                               if isinstance(layer.get("id"), str))
        originals = {layer["id"]: (layer, parent) for layer, parent in original_entries
                     if isinstance(layer.get("id"), str) and original_ids[layer["id"]] == 1}
    metas = list(layer_metas)
    meta_counts = Counter(meta.url for meta in metas)
    by_url = {meta.url: meta for meta in metas if meta_counts[meta.url] == 1}
    output_urls = Counter(_url(layer) for layer, _ in entries if _url(layer))
    restored = []
    for lid, (layer, parent) in current.items():
        if layer_ids is not None and lid not in layer_ids:
            continue
        prop = layer.get("position")
        if (layer.get("type") == "particle" or not isinstance(prop, dict)
                or prop.get("a") is not True
                or not (prop.get("animation") is None or prop.get("animation") == [])
                or set(prop) - {"a", "value", "animation"}):
            continue
        candidate = None
        source = ""
        if base_dsl is not None:
            if _same_canvas(dsl, base_dsl) and _same_context(lid, current, originals):
                candidate = originals[lid][0].get("position")
                source = "base DSL"
        else:
            url = _url(layer)
            meta = by_url.get(url)
            if meta is not None and output_urls[url] == 1 and parent is None:
                candidate = _position_from_bbox(layer, meta, dsl)
                source = "input bbox, model z kept"
        if not isinstance(candidate, dict):
            continue
        probe_layer = copy.deepcopy(layer)
        probe_layer.update(position=copy.deepcopy(candidate), children=[])
        probe = {"meta": dsl.get("meta"), "layers": [probe_layer]}
        try:
            normalize_animation_schema(probe)
            validate_animation_schema(probe)
        except ValidationError:
            continue
        layer["position"] = probe_layer["position"]
        restored.append(f"{lid}.position ({source})")
    return restored


def _entries(layers, parent=None):
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        # Anonymous containers cannot be treated as canvas roots.
        lid = layer.get("id")
        effective_parent = layer.get("parent") or parent
        yield layer, effective_parent
        yield from _entries(layer.get("children"), lid if isinstance(lid, str) and lid else object())


def _same_canvas(left, right):
    return all(left.get("meta", {}).get(key) == right.get("meta", {}).get(key)
               for key in ("width", "height"))


def _same_context(lid, current, originals):
    visited = set()
    ancestor = False
    while lid is not None:
        if not isinstance(lid, str) or lid in visited or lid not in current or lid not in originals:
            return False
        visited.add(lid)
        layer, parent = current[lid]
        original, original_parent = originals[lid]
        if parent != original_parent or any(layer.get(k) != original.get(k) for k in _GEOMETRY):
            return False
        if ancestor and layer.get("position") != original.get("position"):
            return False
        ancestor = True
        lid = parent
    return True


def _url(layer):
    asset = layer.get("asset")
    if (isinstance(asset, dict) and asset.get("source") == "user"
            and isinstance(asset.get("url"), str)):
        return asset["url"]
    return None


def _vector(value, length):
    return (isinstance(value, (list, tuple)) and len(value) == length
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in value))


def _position_from_bbox(layer, meta, dsl):
    box = meta.bbox
    if layer.get("type") != "layer" or not _vector(box, 4) or box[2] <= 0 or box[3] <= 0:
        return None
    source_canvas = meta.extra.get("canvas_size")
    if source_canvas is not None and list(source_canvas) != [dsl["meta"].get("width"), dsl["meta"].get("height")]:
        return None
    if (layer.get("width") != box[2] or layer.get("height") != box[3]
            or layer.get("scale") != {"a": False, "value": [1, 1, 1]}
            or layer.get("rotation") != {"a": False, "value": [0, 0, 0]}):
        return None
    anchor = layer.get("anchor", {})
    value = layer["position"].get("value")
    if (not isinstance(anchor, dict) or anchor.get("a") is not False
            or not _vector(anchor.get("value"), 3) or anchor["value"][2] != 0
            or not _vector(value, 3)):
        return None
    return {"a": False, "value": [box[0] + anchor["value"][0], box[1] + anchor["value"][1], value[2]]}
