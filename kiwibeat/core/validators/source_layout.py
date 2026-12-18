"""Repair an unambiguous pivot mismatch in layout-preserving splitter sources."""

from __future__ import annotations

from collections import Counter
import copy
import math
from typing import Sequence

from ..easing import interpolate_value

from ..types import LayerSplitResult

_EPS = 1e-6


def restore_source_anchor_positions(dsl: dict, metas: Sequence[LayerSplitResult]) -> list[dict]:
    """Call only for splitter source-layout preservation, after schema validation.

    Match source-local rest coordinates, not the visual bounds of an entry frame.
    A repair needs a visible unit-scale/unrotated witness and an independently
    supported position baseline. Never choose an arbitrary final endpoint.
    Only position is translated; ambiguous source trees are left untouched.
    """
    entries = list(_entries(dsl.get("layers")))
    if _ambiguous_hierarchy(entries):
        return [{"layer_id": None, "restored": False, "reason": "ambiguous_layer_hierarchy"}]
    parent_ids = {parent for _, parent in entries if parent is not None}
    url_counts = Counter(_url(layer) for layer, _ in entries if _url(layer))
    meta_counts = Counter(meta.url for meta in metas)
    by_url = {meta.url: meta for meta in metas if meta_counts[meta.url] == 1}
    canvas = [dsl.get("meta", {}).get(k) for k in ("width", "height")]
    duration = dsl["meta"]["duration"]
    reports = []
    for layer, parent in entries:
        url = _url(layer)
        meta = by_url.get(url)
        if not url or layer.get("type") != "layer":
            continue
        if meta is None or url_counts[url] != 1:
            reports.append({"layer_id": layer.get("id"), "restored": False,
                            "reason": ("missing_source_metadata" if not meta_counts[url]
                                       else "duplicate_source_or_output")})
            continue
        row = {"layer_id": layer.get("id"), "source_layer_id": meta.extra.get("layer_id"),
               "source_bbox": list(meta.bbox) if meta.bbox else None, "restored": False}
        reports.append(row)
        box = meta.bbox
        if (not _vector(box, 4) or box[2] <= 0 or box[3] <= 0
                or not _same(meta.extra.get("canvas_size"), canvas)
                or not _same([layer.get("width"), layer.get("height")], box[2:])):
            row["reason"] = "source_geometry_not_comparable"
            continue
        if parent is not None or layer.get("children") or layer.get("id") in parent_ids:
            row["reason"] = "parented_or_grouped_source"
            continue
        if not _static_2d_anchor(layer):
            row["reason"] = "non_static_2d_anchor"
            continue
        a = layer["anchor"]["value"]
        if abs(a[0]) <= _EPS and abs(a[1]) <= _EPS:
            row["reason"] = "zero_anchor"
            continue
        pairing, evidence = _pairing_evidence(layer, box[:2], duration)
        row.update(evidence=evidence)
        if pairing != "unpaired":
            row["reason"] = evidence["reason"]
            continue
        corrected = _translated_position(layer["position"], a)
        if corrected is None:
            row["reason"] = "non_finite_corrected_position"
            continue
        position = _initial(layer["position"])
        layer["position"] = corrected
        row.update(restored=True, reason="bbox_origin_used_with_nonzero_anchor",
                   delta_xy=a[:2], before_initial_position=list(position),
                   after_initial_position=list(_initial(corrected)))
    reports.extend(_restore_group_anchors(dsl, entries, by_url, url_counts, canvas, duration))
    return reports


def _restore_group_anchors(dsl, entries, by_url, url_counts, canvas, duration):
    children = {}
    for layer, parent in entries:
        children.setdefault(parent, []).append(layer)
    reports = []
    for group in children.get(None, []):
        if group.get("type") != "null" or not children.get(group.get("id")):
            continue
        row = {"layer_id": group["id"], "kind": "group", "restored": False,
               "reason": "group_geometry_not_unambiguous"}
        reports.append(row)
        leaves, boxes, seen, frame_evidence, nodes = [], {}, set(), [], []

        def collect(layer):
            if (layer["id"] in seen or not _supported_pose(layer) or layer.get("clip")
                    or not _static_2d_anchor(layer)):
                return None
            seen.add(layer["id"])
            nodes.append(layer)
            nested = children.get(layer["id"], [])
            if layer["type"] == "null" and nested:
                sub_boxes = [collect(child) for child in nested]
                if any(box is None for box in sub_boxes):
                    return None
                x, y = (min(box[i] for box in sub_boxes) for i in (0, 1))
                box = [x, y, max(b[0] + b[2] for b in sub_boxes) - x,
                       max(b[1] + b[3] for b in sub_boxes) - y]
                size = [layer.get("width"), layer.get("height")]
                frames = [box] if _same(size, box[2:]) else []
                references = []
                # A group may use one source's frame, with decorations spilling
                # beyond it. A stationary zero-pivot child at local (0, 0), of
                # exactly the group's size, independently establishes that frame.
                for child, child_box in zip(nested, sub_boxes):
                    if (_same(size, child_box[2:])
                            and _same(child["anchor"]["value"], [0, 0, 0])
                            and _constant_position(child["position"], [0, 0])):
                        references.append(child["id"])
                        if not any(_same(child_box, frame) for frame in frames):
                            frames.append(child_box)
                if len(frames) != 1:
                    return None
                box = frames[0]
                frame_evidence.append({"layer_id": layer["id"], "source_bbox": box,
                                       "basis": ("zero_local_source_frame" if references else "source_union"),
                                       "reference_layer_ids": references})
            else:
                url = _url(layer)
                meta = by_url.get(url)
                if (layer["type"] != "layer" or nested or meta is None or url_counts[url] != 1
                        or not _vector(meta.bbox, 4) or min(meta.bbox[2:]) <= 0
                        or not _same(meta.extra.get("canvas_size"), canvas)):
                    return None
                box = list(meta.bbox)
                leaves.append(meta)
            if not _same([layer.get("width"), layer.get("height")], box[2:]):
                return None
            boxes[layer["id"]] = box
            return box

        box = collect(group)
        if box is None:
            continue
        common_times = sorted({t for node in nodes for t in _pose_times(node, duration)})
        if not any(all(_unit_geometry_at(node, t) and t < node["time_range"][1] for node in nodes)
                   for t in common_times):
            row["reason"] = "no_common_source_coordinate_frame"
            continue
        corrections, node_evidence = [], []

        def plan(layer, parent_origin):
            source_origin = boxes[layer["id"]][:2]
            local = [v - p for v, p in zip(source_origin, parent_origin)]
            anchor = layer["anchor"]["value"]
            pairing, evidence = _pairing_evidence(layer, local, duration)
            if pairing is None:
                row["blocked_layer_id"] = layer["id"]
                row["evidence"] = evidence
                return False
            node_evidence.append(evidence)
            if pairing == "unpaired":
                corrected = _translated_position(layer["position"], anchor)
                if corrected is None:
                    return False
                corrections.append((layer, corrected, {
                    "layer_id": layer["id"], "delta_xy": anchor[:2],
                    "before_initial_position": list(_initial(layer["position"])),
                    "after_initial_position": list(_initial(corrected)),
                    "evidence": evidence,
                }))
            return all(plan(child, source_origin) for child in children.get(layer["id"], []))

        # Validate the entire source-only tree before changing any parent or
        # child. A guessed local offset must not produce a partial repair.
        if not plan(group, [0, 0]):
            continue
        if not corrections:
            row["reason"] = "source_subtree_already_paired"
            continue
        initial_reference = all(abs(evidence["reference_time"]) <= _EPS for evidence in node_evidence)
        protected = _would_move_aligned_source(nodes, boxes, corrections, common_times, initial_reference)
        if protected:
            row.update(reason="source_aligned_pose_would_move", evidence=protected)
            continue
        before = list(_initial(group["position"]))
        for layer, corrected, _ in corrections:
            layer["position"] = corrected
        after = list(_initial(group["position"]))
        row.update(restored=True, reason="source_subtree_anchor_pairing",
                   source_bbox=box, source_layer_ids=[meta.extra.get("layer_id") for meta in leaves],
                   delta_xy=[after[i] - before[i] for i in (0, 1)],
                   before_initial_position=before, after_initial_position=after,
                   source_frame_evidence=frame_evidence,
                   position_corrections=[change for _, _, change in corrections])
    return reports


def _static_2d_anchor(layer):
    anchor = layer.get("anchor", {})
    return (anchor.get("a") is False and _vector(anchor.get("value"), 3)
            and abs(anchor["value"][2]) <= _EPS)


def _supported_pose(layer):
    time_range = layer.get("time_range")
    if (not _vector(time_range, 2) or abs(time_range[0]) > _EPS or time_range[1] <= _EPS
            or layer.get("clip") or not _static_2d_anchor(layer)
            or not _vector(_initial(layer.get("position", {})), 3)):
        return False
    # An X/Y rotation, animated Z scale or a spatial Z tangent needs a 3D
    # coordinate model; a transient neutral frame must not enable a 2D repair.
    for name in ("position", "scale", "rotation"):
        values = _values(layer.get(name, {}))
        if not values or not all(_vector(v, 3) for v in values):
            return False
        if name == "rotation" and any(not _same(v[:2], [0, 0]) for v in values):
            return False
        if name == "scale" and any(abs(v[2] - 1) > _EPS for v in values):
            return False
        if name == "position" and any(abs(v[2] - values[0][2]) > _EPS for v in values):
            return False
    return not any(abs(c.get(k, [0, 0, 0])[2]) > _EPS
                   for c in layer["position"].get("animation", []) for k in ("in", "out"))


def _pairing_evidence(layer, origin, duration):
    """Prove one of the two source-local conventions, or decline both.

    The caller's preserve-source contract is essential: geometry alone cannot
    distinguish an intentional relocation exactly equal to an anchor offset.
    """
    if not _supported_pose(layer):
        return None, {"reason": "unsupported_reference_pose"}
    duration = min(duration, layer["time_range"][1])
    anchor = layer["anchor"]["value"]
    paired = [origin[i] + anchor[i] for i in (0, 1)]
    targets = [("paired", paired)]
    if not _same(origin, paired):
        targets.append(("unpaired", origin))
    position = layer["position"]
    endpoints = _position_endpoints(position, duration)
    # A track explicitly visiting both conventions is not safely translatable.
    # Check before choosing any baseline, including the old t=0 shortcut.
    if len(targets) == 2 and all(any(_same(p[:2], xy) for _, p in endpoints)
                                 for _, xy in targets):
        return None, {"reason": "conflicting_position_conventions"}
    for pairing, xy in targets:
        witnesses = [t for t in _pose_times(layer, duration)
                     if _neutral_at(layer, t, duration) and _position_matches(position, xy, t)]
        if not witnesses:
            continue
        support = None
        if _constant_position(position, xy):
            support = "constant_position_with_neutral_witness"
        elif any(abs(t) <= _EPS for t in witnesses):
            support = "neutral_source_initial_pose"
        else:
            holds = _position_holds(position, xy, duration)
            if any(left <= t < right for left, right in holds for t in witnesses):
                support = "stationary_source_reference"
            matches = sorted({t for t, p in endpoints if _same(p[:2], xy)})
            # The shared end/start of adjacent curves is ONE observation, not
            # a return. Require a genuine departure and a later return.
            if support is None and len(matches) >= 2:
                first, last = matches[0], matches[-1]
                if any(first < t < last and not _same(p[:2], xy) for t, p in endpoints):
                    support = "repeated_source_reference"
        if support:
            return pairing, {"reason": ("source_position_already_paired" if pairing == "paired"
                                        else "bbox_origin_used_with_nonzero_anchor"),
                             "support": support, "reference_time": witnesses[0],
                             "reference_position_xy": list(xy), "source_local_origin": list(origin)}
    return None, {"reason": "no_unambiguous_source_reference"}


def _values(prop):
    if prop.get("a") is False:
        return [prop.get("value")]
    if prop.get("a") is True:
        return [c[k] for c in prop.get("animation", []) for k in ("start", "end")]
    return []


def _position_endpoints(prop, duration):
    if prop.get("a") is False:
        return [(0.0, prop["value"])]
    return [(c["t"][i], c[k]) for c in prop.get("animation", [])
            for i, k in enumerate(("start", "end")) if c["t"][i] <= duration]


def _constant_position(prop, xy):
    values = _values(prop)
    return (bool(values) and all(_vector(v, 3) and _same(v[:2], xy) for v in values)
            and not any(any(abs(v) > _EPS for v in c.get(k, [])[:2])
                        for c in prop.get("animation", []) for k in ("in", "out")))


def _position_holds(prop, xy, duration):
    if prop.get("a") is False:
        return [(0.0, duration)] if _constant_position(prop, xy) else []
    curves = prop.get("animation", [])
    holds = [tuple(c["t"]) for c in curves
             if _constant_position({"a": True, "animation": [c]}, xy)]
    if curves and curves[-1]["t"][1] < duration and _same(curves[-1]["end"][:2], xy):
        holds.append((curves[-1]["t"][1], duration))
    return holds


def _position_matches(prop, xy, time):
    # Exact authored endpoints/constant holds only: no guessed spatial-curve
    # interpolation and no nearest-point or nearest-bbox tolerances.
    if any(abs(t - time) <= _EPS and _same(p[:2], xy)
           for t, p in _position_endpoints(prop, time)):
        return True
    return any(start <= time <= end for start, end in _position_holds(prop, xy, math.inf))


def _property_at(prop, time, *, before_first=False):
    if prop.get("a") is False:
        return prop.get("value")
    curves = prop.get("animation", [])
    if before_first and curves and time < curves[0]["t"][0]:
        return curves[0]["start"]
    for c in curves:
        start, end = c["t"]
        if start <= time <= end:
            fraction = (time - start) / (end - start)
            return [interpolate_value(a, b, fraction, c.get("easing"))
                    for a, b in zip(c["start"], c["end"])]
    if curves and time >= curves[-1]["t"][1]:
        return curves[-1]["end"]
    return None


def _unit_geometry_at(layer, time):
    return (_same(_property_at(layer["scale"], time), [1, 1, 1])
            and _same(_property_at(layer["rotation"], time), [0, 0, 0]))


def _neutral_at(layer, time, duration):
    if not 0 <= time < min(layer["time_range"][1], duration):
        return False
    opacity = _property_at(layer.get("opacity", {}), time)
    if isinstance(opacity, list) and len(opacity) == 1:
        opacity = opacity[0]
    return _number(opacity) and opacity > _EPS and _unit_geometry_at(layer, time)


def _pose_times(layer, duration):
    duration = min(layer["time_range"][1], duration)
    bounds = {0.0, duration}
    for name in ("position", "scale", "rotation", "opacity"):
        bounds.update(t for c in layer.get(name, {}).get("animation", []) for t in c["t"]
                      if 0 <= t <= duration)
    ordered = sorted(bounds)
    times = bounds | {(a + b) / 2 for a, b in zip(ordered, ordered[1:])}
    # Pure Z rotation can cross zero between authored keyframes. Find an actual
    # zero of the declared easing, then check ALL pose properties at that time.
    for c in layer["rotation"].get("animation", []):
        a, b = c["start"][2], c["end"][2]
        if a * b >= 0:
            continue
        left, right = 0.0, 1.0
        for _ in range(48):
            mid = (left + right) / 2
            value = interpolate_value(a, b, mid, c.get("easing"))
            if (value > 0) == (a > 0):
                left = mid
            else:
                right = mid
        times.add(c["t"][0] + (left + right) / 2 * (c["t"][1] - c["t"][0]))
    return sorted(t for t in times if 0 <= t < duration)


def _translated_position(position, anchor):
    corrected = copy.deepcopy(position)
    vectors = _values(corrected)
    if not vectors or not all(_vector(v, 3) for v in vectors):
        return None
    visited = set()
    for vector in vectors:
        if id(vector) in visited:
            continue
        visited.add(id(vector))
        vector[0] += anchor[0]
        vector[1] += anchor[1]
    return corrected if all(_vector(v, 3) for v in vectors) else None


def _known_position_at(prop, time):
    if prop.get("a") is False:
        return prop["value"]
    curves = prop.get("animation", [])
    if curves and time < curves[0]["t"][0]:
        return curves[0]["start"]
    for t, value in _position_endpoints(prop, time + _EPS):
        if abs(t - time) <= _EPS:
            return value
    for value in _values(prop):
        if any(start <= time <= end for start, end in _position_holds(prop, value[:2], math.inf)):
            return value
    for curve in prop.get("animation", []):
        if curve["t"][0] <= time <= curve["t"][1]:
            if any(any(abs(v) > _EPS for v in curve.get(k, [])) for k in ("in", "out")):
                return None
            return _property_at(prop, time)
    return None


def _would_move_aligned_source(nodes, boxes, corrections, times, initial_reference):
    """Protect observed correct world poses, including counter-transforms.

    Straight/eased motion uses the shared evaluator. Spatial Bezier paths are
    not approximated: later-reference repairs decline those trees. The existing
    all-neutral t=0 proof may still translate them, preserving their tangents.
    This is a veto, not evidence authorizing a repair.
    """
    lookup = {node["id"]: node for node in nodes}
    parents = {node["id"]: node.get("parent") for node in nodes}
    for node in nodes:
        for child in node.get("children") or []:
            if not parents[child["id"]]:
                parents[child["id"]] = node["id"]
    replacements = {node["id"]: position for node, position, _ in corrections}
    if not initial_reference and any(
        any(abs(v) > _EPS for v in curve.get(key, []))
        for node in nodes for curve in node["position"].get("animation", []) for key in ("in", "out")
    ):
        return {"reason": "unsupported_spatial_parent_path"}

    def corners(node, time, corrected):
        points = [(0, 0), (node["width"], 0), (0, node["height"]), (node["width"], node["height"])]
        while node is not None:
            if not node["time_range"][0] <= time < node["time_range"][1]:
                return None
            # Lottie holds the first authored value before its first keyframe.
            # Use it to veto harm, never as new evidence authorizing a repair.
            opacity = _property_at(node["opacity"], time, before_first=True)
            if isinstance(opacity, list) and len(opacity) == 1:
                opacity = opacity[0]
            if not _number(opacity) or opacity <= _EPS:
                return None
            prop = replacements.get(node["id"], node["position"]) if corrected else node["position"]
            position = _known_position_at(prop, time)
            if position is None:
                return None
            anchor = node["anchor"]["value"]
            scale = _property_at(node["scale"], time, before_first=True)
            rotation = _property_at(node["rotation"], time, before_first=True)
            if not _vector(scale, 3) or not _vector(rotation, 3):
                return None
            co, si = math.cos(math.radians(rotation[2])), math.sin(math.radians(rotation[2]))
            local = [((x-anchor[0])*scale[0], (y-anchor[1])*scale[1]) for x, y in points]
            points = [(position[0]+co*x-si*y, position[1]+si*x+co*y) for x, y in local]
            node = lookup.get(parents[node["id"]])
        return points

    for node in nodes:
        if node["type"] != "layer":
            continue
        x, y, w, h = boxes[node["id"]]
        expected = [(x, y), (x+w, y), (x, y+h), (x+w, y+h)]
        for time in times:
            before = corners(node, time, False)
            if before is None or not all(_same(a, b) for a, b in zip(before, expected)):
                continue
            after = corners(node, time, True)
            if after is not None and not all(_same(a, b) for a, b in zip(after, expected)):
                return {"layer_id": node["id"], "reference_time": time,
                        "reason": "existing_visible_world_pose_matches_source"}
    return None


def _ambiguous_hierarchy(entries):
    ids = [layer.get("id") for layer, _ in entries]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        return True
    parents = {layer["id"]: parent for layer, parent in entries}
    for layer_id in parents:
        seen = set()
        while layer_id is not None:
            if layer_id in seen or layer_id not in parents:
                return True
            seen.add(layer_id)
            layer_id = parents[layer_id]
    return any(child.get("parent") not in (None, "", layer["id"])
               for layer, _ in entries for child in (layer.get("children") or []))


def _entries(layers, parent=None):
    for layer in layers or []:
        effective_parent = layer.get("parent") or parent
        yield layer, effective_parent
        yield from _entries(layer.get("children"), layer.get("id") or object())


def _url(layer):
    asset = layer.get("asset")
    if isinstance(asset, dict) and asset.get("source") == "user" and isinstance(asset.get("url"), str):
        return asset["url"]
    return None


def _initial(prop):
    """First authored value; position tracks need not begin at scene time zero."""
    if prop.get("a") is False:
        return prop.get("value")
    curves = prop.get("animation")
    if prop.get("a") is True and curves:
        return curves[0]["start"]
    return None


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _vector(value, length):
    return isinstance(value, (list, tuple)) and len(value) == length and all(_number(v) for v in value)


def _same(left, right):
    return (isinstance(right, (list, tuple)) and _vector(right, len(right))
            and _vector(left, len(right)) and all(abs(a-b) <= _EPS for a, b in zip(left, right)))
