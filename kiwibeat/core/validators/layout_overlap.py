"""Deterministic "piled up" check for model-placed user images.

When user image layers come without caller positions (no ``start_bbox``) the
model chooses the layout, and it sometimes stacks elements on top of each
other or drops a title image onto a fixed ``text_layers`` box. Slight overlap
is acceptable; this module only flags layouts where something is basically
covered:

* text rule: an image without ``start_bbox`` covers >= 30% of a text_layers box
  (rotated polygon about the bbox centre);
* image rule: in a pair of user images where at least one lacks
  ``start_bbox``, the lower one (paint order: sibling z, then document order,
  children above their parent) is covered >= 50% by the upper one, except when the upper
  sits >= 95% inside a lower element at least 2.5x its area (content on its
  own card / panel);
* off-canvas rule: an image without ``start_bbox`` has < 60% of its footprint
  inside the canvas (typically an anchor/position mismatch: centre anchor but
  top-left position).

All rules must hold at the 50% time and at the last frame, so transient
overlaps during entrances / exits never count. Layers whose footprint is
>= 60% of the canvas (backgrounds) and layers below 5% opacity at that time
are ignored (backgrounds also by the off-canvas rule, so oversized panning
backdrops stay legal; an image hidden at either sample time never trips it,
which keeps late entrances / exits legal). Footprints follow the full parent chain (anchor, scale, Z
rotation, position), include the caller rotation that ``apply_rotations``
adds after validation (evaluated on a copy), and are cropped to the image's
alpha bounding box when enrichment measured it (``meta.extra["alpha_bbox"]``).

Pure functions only; the pipeline decides whether a violation becomes a
retry (``LayoutOverlapError``) or an accepted warning on the last attempt.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..errors import ValidationError
from ..types import LayerSplitResult
from .layer_rotation import (
    _is_user_image, _number, _pair_layers, _walk, apply_rotations, clamp_rotated_layers, rotated_bounds,
)

TEXT_COVER_RATIO = 0.30
IMAGE_COVER_RATIO = 0.50
CARD_INSIDE_RATIO = 0.95
CARD_AREA_FACTOR = 2.5
BACKGROUND_CANVAS_RATIO = 0.60
MIN_OPACITY = 0.05
MIN_INSIDE_RATIO = 0.60
ALPHA_THRESHOLD = 16
MIN_FREE_RANGE = 24          # px; thinner vertical gaps are not worth suggesting
MAX_FEEDBACK_ITEMS = 6
MAX_LOGGED_VIOLATIONS = 20

Point = Tuple[float, float]
Polygon = List[Point]
Affine = Tuple[float, float, float, float, float, float]   # x' = a*x + b*y + c ; y' = d*x + e*y + f


# --- alpha bbox (enrichment) ---------------------------------------------------

def alpha_bbox(image: Any, threshold: int = ALPHA_THRESHOLD) -> Optional[List[int]]:
    """Bounding box ``[x, y, w, h]`` of pixels with alpha > ``threshold``.

    Images without an alpha channel return the full frame; a fully transparent
    image returns ``None`` (no crop is better than a zero-area box).
    """
    width, height = image.size
    has_alpha = image.mode in ("RGBA", "LA", "PA", "RGBa", "La") or (
        image.mode == "P" and "transparency" in image.info)
    if not has_alpha:
        return [0, 0, int(width), int(height)]
    alpha = image.convert("RGBA").getchannel("A") if image.mode not in ("RGBA", "LA") else image.getchannel("A")
    box = alpha.point([0] * (threshold + 1) + [255] * (255 - threshold)).getbbox()
    if not box:
        return None
    return [int(box[0]), int(box[1]), int(box[2] - box[0]), int(box[3] - box[1])]


# --- DSL property sampling -----------------------------------------------------

def _bezier_progress(easing: Any, u: float) -> float:
    """CSS cubic-bezier(x1, y1, x2, y2) evaluated at time fraction ``u``."""
    if not (isinstance(easing, (list, tuple)) and len(easing) == 4 and all(_number(v) for v in easing)):
        return u
    x1, y1, x2, y2 = (float(v) for v in easing)

    def coord(s: float, p1: float, p2: float) -> float:
        return 3 * (1 - s) ** 2 * s * p1 + 3 * (1 - s) * s ** 2 * p2 + s ** 3

    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if coord(mid, x1, x2) < u:
            lo = mid
        else:
            hi = mid
    return coord((lo + hi) / 2, y1, y2)


def _as_list(value: Any) -> Optional[List[float]]:
    if _number(value):
        return [float(value)]
    if isinstance(value, (list, tuple)) and value and all(_number(v) for v in value):
        return [float(v) for v in value]
    return None


def sample_property(prop: Any, t: float, default: Sequence[float]) -> List[float]:
    """Value of a DSL ``{a, value, animation}`` property at time ``t`` (seconds)."""
    fallback = list(default)
    if not isinstance(prop, dict):
        return fallback
    if not prop.get("a"):
        value = _as_list(prop.get("value"))
        return value if value is not None else fallback
    curves = []
    for curve in prop.get("animation") or []:
        if not isinstance(curve, dict):
            continue
        times, start, end = curve.get("t"), _as_list(curve.get("start")), _as_list(curve.get("end"))
        if not (isinstance(times, (list, tuple)) and len(times) == 2 and all(_number(v) for v in times)):
            continue
        if start is None or end is None:
            continue
        curves.append((float(times[0]), float(times[1]), start, end, curve.get("easing")))
    if not curves:
        return fallback
    curves.sort(key=lambda c: c[0])
    if t <= curves[0][0]:
        return curves[0][2]
    for t0, t1, start, end, easing in curves:
        if t0 <= t <= t1:
            u = 0.0 if t1 - t0 <= 1e-9 else (t - t0) / (t1 - t0)
            k = _bezier_progress(easing, u)
            return [s + (e - s) * k for s, e in zip(start, end)]
    previous = [c for c in curves if c[1] <= t]
    return previous[-1][3] if previous else curves[-1][3]


def _pad(values: List[float], size: int, fill: float) -> List[float]:
    return (values + [fill] * size)[:size]


def layer_matrix(layer: Dict[str, Any], t: float) -> Affine:
    """Local → parent transform at ``t``: T(position) · R(z) · S(scale) · T(-anchor)."""
    px, py = _pad(sample_property(layer.get("position"), t, [0, 0, 0]), 2, 0.0)
    ax, ay = _pad(sample_property(layer.get("anchor"), t, [0, 0, 0]), 2, 0.0)
    sx, sy = _pad(sample_property(layer.get("scale"), t, [1, 1, 1]), 2, 1.0)
    rotation = sample_property(layer.get("rotation"), t, [0, 0, 0])
    rz = rotation[2] if len(rotation) >= 3 else rotation[0]
    rad = math.radians(rz)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    a, b = cos_a * sx, -sin_a * sy
    d, e = sin_a * sx, cos_a * sy
    return a, b, px - (a * ax + b * ay), d, e, py - (d * ax + e * ay)


def compose(outer: Affine, inner: Affine) -> Affine:
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (a1 * a2 + b1 * d2, a1 * b2 + b1 * e2, a1 * c2 + b1 * f2 + c1,
            d1 * a2 + e1 * d2, d1 * b2 + e1 * e2, d1 * c2 + e1 * f2 + f1)


def apply_affine(m: Affine, point: Point) -> Point:
    x, y = point
    return m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]


def box_polygon(box: Sequence[float]) -> Polygon:
    x, y, w, h = (float(v) for v in box)
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def rotated_box_polygon(box: Sequence[float], angle_deg: float) -> Polygon:
    """``box`` rotated clockwise (screen coords) about its centre."""
    x, y, w, h = (float(v) for v in box)
    cx, cy = x + w / 2, y + h / 2
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return [(cx + (px - cx) * cos_a - (py - cy) * sin_a, cy + (px - cx) * sin_a + (py - cy) * cos_a)
            for px, py in box_polygon(box)]


# --- convex polygon geometry ---------------------------------------------------

def polygon_area(poly: Polygon) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    return abs(sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))) / 2


def _ccw(poly: Polygon) -> Polygon:
    n = len(poly)
    signed = sum(poly[i][0] * poly[(i + 1) % n][1] - poly[(i + 1) % n][0] * poly[i][1] for i in range(n))
    return poly if signed >= 0 else poly[::-1]


def intersection_area(subject: Polygon, clip: Polygon) -> float:
    """Area of the intersection of two convex polygons (Sutherland-Hodgman)."""
    if polygon_area(subject) <= 0 or polygon_area(clip) <= 0:
        return 0.0
    out = _ccw(subject)
    clip = _ccw(clip)
    for i in range(len(clip)):
        a, b = clip[i], clip[(i + 1) % len(clip)]
        if not out:
            break

        def side(p: Point) -> float:
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

        def cross(p: Point, q: Point) -> Point:
            sp, sq = side(p), side(q)
            u = sp / (sp - sq)
            return p[0] + (q[0] - p[0]) * u, p[1] + (q[1] - p[1]) * u

        inp, out = out, []
        for k in range(len(inp)):
            p, q = inp[k], inp[(k + 1) % len(inp)]
            if side(q) >= 0:
                if side(p) < 0:
                    out.append(cross(p, q))
                out.append(q)
            elif side(p) >= 0:
                out.append(cross(p, q))
    return polygon_area(out)


def _bounds(poly: Polygon) -> List[float]:
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return [round(min(xs), 1), round(min(ys), 1), round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)]


# --- footprints ---------------------------------------------------------------

@dataclass
class Footprint:
    key: str                  # layer id (images) or text spec id
    kind: str                 # "image" | "text"
    label: str                # label in the model's retry feedback (Chinese, model-facing)
    idx: Optional[int]        # prompt idx for images
    fixed: bool               # caller-positioned (start_bbox / text_layers)
    rank: int                 # stacking rank, 0 = front-most
    polygon: Polygon
    area: float


def _tree(dsl: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Optional[str]], Dict[str, int]]:
    """id → layer, id → parent id (``parent`` field wins), id → front-to-back rank."""
    by_id: Dict[str, Dict[str, Any]] = {}
    tree_parent: Dict[str, Optional[str]] = {}
    ranks: Dict[str, int] = {}

    def z_of(layer: Dict[str, Any]) -> float:
        pos = layer.get("position")
        if isinstance(pos, dict) and pos.get("a"):
            curves = pos.get("animation") or []
            start = curves[0].get("start") if curves and isinstance(curves[0], dict) else None
            return float(start[2]) if isinstance(start, list) and len(start) > 2 and _number(start[2]) else 0.0
        value = pos.get("value") if isinstance(pos, dict) else None
        return float(value[2]) if isinstance(value, list) and len(value) > 2 and _number(value[2]) else 0.0

    def ordered(layers: List[Any]) -> List[Dict[str, Any]]:
        # Higher z first; equal z: the later document position first.
        items = [(i, layer) for i, layer in enumerate(layers) if isinstance(layer, dict)]
        items.sort(key=lambda item: (z_of(item[1]), item[0]), reverse=True)
        return [layer for _, layer in items]

    def walk(layers: List[Any], parent_id: Optional[str]) -> None:
        # Tree traversal: ids and nesting parents (the first of a repeated id wins).
        for layer in ordered(layers):
            layer_id = layer.get("id")
            if isinstance(layer_id, str) and layer_id not in by_id:
                by_id[layer_id] = layer
                tree_parent[layer_id] = parent_id
            children = layer.get("children")
            if isinstance(children, list):
                walk(children, layer_id if isinstance(layer_id, str) else parent_id)

    def paint(layers: List[Any]) -> None:
        # Paint order (source_layer_order.paint_order): each layer behind its
        # own subtree, so a visible parent ranks below its children.
        for layer in ordered(layers):
            children = layer.get("children")
            if isinstance(children, list):
                paint(children)
            layer_id = layer.get("id")
            if isinstance(layer_id, str) and by_id.get(layer_id) is layer:
                ranks[layer_id] = len(ranks)

    walk(dsl.get("layers") or [], None)
    paint(dsl.get("layers") or [])
    parent_of: Dict[str, Optional[str]] = {}
    for layer_id, layer in by_id.items():
        explicit = layer.get("parent")
        parent_of[layer_id] = explicit if isinstance(explicit, str) and explicit in by_id else tree_parent[layer_id]
    return by_id, parent_of, ranks


def _world_matrix(layer_id: str, by_id, parent_of, t: float) -> Affine:
    matrix = layer_matrix(by_id[layer_id], t)
    seen = {layer_id}
    parent = parent_of.get(layer_id)
    while isinstance(parent, str) and parent in by_id and parent not in seen:
        seen.add(parent)
        matrix = compose(layer_matrix(by_id[parent], t), matrix)
        parent = parent_of.get(parent)
    return matrix


def _visible(layer: Dict[str, Any], t: float) -> bool:
    time_range = layer.get("time_range")
    if isinstance(time_range, (list, tuple)) and len(time_range) == 2 and all(_number(v) for v in time_range):
        if not (float(time_range[0]) <= t < float(time_range[1])):
            return False
    opacity = sample_property(layer.get("opacity"), t, [1.0])
    return bool(opacity) and opacity[0] >= MIN_OPACITY


def _content_box(layer: Dict[str, Any], meta: Optional[LayerSplitResult]) -> Optional[List[float]]:
    width, height = layer.get("width"), layer.get("height")
    if not (_number(width) and _number(height) and width > 0 and height > 0):
        return None
    extra = (meta.extra or {}) if meta is not None else {}
    crop, img_w, img_h = extra.get("alpha_bbox"), extra.get("image_width"), extra.get("image_height")
    if (isinstance(crop, (list, tuple)) and len(crop) == 4 and all(_number(v) for v in crop)
            and _number(img_w) and _number(img_h) and img_w > 0 and img_h > 0 and crop[2] > 0 and crop[3] > 0):
        sx, sy = float(width) / float(img_w), float(height) / float(img_h)
        return [crop[0] * sx, crop[1] * sy, crop[2] * sx, crop[3] * sy]
    return [0.0, 0.0, float(width), float(height)]


def _image_slots(dsl: Dict[str, Any], metas: Sequence[LayerSplitResult]) -> Dict[str, Tuple[int, LayerSplitResult]]:
    """layer id → (prompt idx, meta) for every user image layer in ``dsl``."""
    wanted: Dict[str, List[Tuple[int, LayerSplitResult, float]]] = {}
    for idx, meta in enumerate(metas):
        wanted.setdefault(meta.url, []).append((idx, meta, 0.0))
    by_url: Dict[str, List[Any]] = {}
    entries: List[Any] = []
    _walk(dsl.get("layers") or [], None, entries)
    for entry in entries:
        layer = entry[2]
        if _is_user_image(layer) and layer["asset"].get("url") in wanted and isinstance(layer.get("id"), str):
            by_url.setdefault(layer["asset"]["url"], []).append(entry)
    slots: Dict[str, Tuple[int, LayerSplitResult]] = {}
    for url, entries_for_url in by_url.items():
        first_idx, first_meta, _ = wanted[url][0]
        for entry, idx, _ in _pair_layers(entries_for_url, wanted[url]):
            slots[entry[2]["id"]] = (idx, metas[idx])
        for entry in entries_for_url:
            slots.setdefault(entry[2]["id"], (first_idx, first_meta))
    return slots


def _has_layout(meta: LayerSplitResult) -> bool:
    return bool(meta.bbox or (meta.extra or {}).get("start_bbox"))


def footprints_at(
    dsl: Dict[str, Any],
    metas: Sequence[LayerSplitResult],
    text_specs: Sequence[Dict[str, Any]],
    t: float,
) -> List[Footprint]:
    """Visible user-image footprints plus every text_layers box at time ``t``.

    ``dsl`` must already carry the caller rotations (see ``check_layout_overlap``).
    """
    by_id, parent_of, ranks = _tree(dsl)
    out: List[Footprint] = []
    for layer_id, (idx, meta) in _image_slots(dsl, metas).items():
        layer = by_id.get(layer_id)
        if layer is None or not _visible(layer, t):
            continue
        box = _content_box(layer, meta)
        if box is None:
            continue
        matrix = _world_matrix(layer_id, by_id, parent_of, t)
        polygon = [apply_affine(matrix, p) for p in box_polygon(box)]
        area = polygon_area(polygon)
        if area <= 1e-6:
            continue
        name = str(layer.get("name") or layer_id)
        out.append(Footprint(layer_id, "image", f"图层[{idx}] {name}", idx, _has_layout(meta),
                             ranks.get(layer_id, 0), polygon, area))
    for spec in text_specs:
        polygon = rotated_box_polygon(spec["bbox"], float(spec.get("rotation") or 0.0))
        rank = ranks.get(str(spec["id"]), -1)
        out.append(Footprint(str(spec["id"]), "text", f"文字「{spec['content']}」", None, True, rank,
                             polygon, polygon_area(polygon)))
    return out


# --- rules --------------------------------------------------------------------

def _is_card_content(upper: Footprint, lower: Footprint, inter: float) -> bool:
    return (inter >= CARD_INSIDE_RATIO * upper.area and lower.area >= CARD_AREA_FACTOR * upper.area)


def _pair_ratios(
    prints: List[Footprint], canvas_area: float,
) -> Tuple[Dict[Tuple[str, str, str], Dict[str, Any]], Dict[str, float]]:
    """Rule hits at one sample time keyed by (rule, coverer, covered), plus max ratios per rule."""
    hits: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    images = [f for f in prints if f.kind == "image" and f.area < BACKGROUND_CANVAS_RATIO * canvas_area]
    texts = [f for f in prints if f.kind == "text"]
    maxima = {"text": 0.0, "image": 0.0}
    for image in images:
        if image.fixed:
            continue
        for text in texts:
            inter = intersection_area(image.polygon, text.polygon)
            if inter <= 0:
                continue
            ratio = inter / text.area
            # Text deliberately laid on its own card/button image below it is fine.
            if text.rank >= 0 and image.rank > text.rank and _is_card_content(text, image, inter):
                continue
            maxima["text"] = max(maxima["text"], ratio)
            if ratio >= TEXT_COVER_RATIO:
                hits[("text", image.key, text.key)] = {"ratio": ratio, "coverer": image, "covered": text}
    for i, a in enumerate(images):
        for b in images[i + 1:]:
            if a.fixed and b.fixed:
                continue
            inter = intersection_area(a.polygon, b.polygon)
            if inter <= 0:
                continue
            upper, lower = (a, b) if a.rank < b.rank else (b, a)
            if _is_card_content(upper, lower, inter):
                continue
            ratio = inter / lower.area
            maxima["image"] = max(maxima["image"], ratio)
            if ratio >= IMAGE_COVER_RATIO:
                hits[("image", upper.key, lower.key)] = {"ratio": ratio, "coverer": upper, "covered": lower}
    return hits, maxima


def _inside_ratios(
    prints: List[Footprint], canvas: Polygon, canvas_area: float,
) -> Dict[str, Tuple[float, Footprint]]:
    """Visible model-placed (non-background) image id → (share inside the canvas, footprint)."""
    out: Dict[str, Tuple[float, Footprint]] = {}
    for image in prints:
        if image.kind != "image" or image.fixed or image.area >= BACKGROUND_CANVAS_RATIO * canvas_area:
            continue
        out[image.key] = (min(1.0, intersection_area(image.polygon, canvas) / image.area), image)
    return out


@dataclass
class OverlapReport:
    checked: bool
    sample_times: List[float] = field(default_factory=list)
    violations: List[Dict[str, Any]] = field(default_factory=list)
    max_text_ratio: float = 0.0
    max_image_ratio: float = 0.0
    min_inside_ratio: float = 1.0
    free_y_ranges: List[List[int]] = field(default_factory=list)
    skipped_reason: Optional[str] = None

    def log_fields(self) -> Dict[str, Any]:
        return {
            "checked": self.checked,
            "skipped_reason": self.skipped_reason,
            "sample_times": self.sample_times,
            "violation_count": len(self.violations),
            "violations": [{k: v for k, v in row.items() if k != "label"}
                           for row in self.violations[:MAX_LOGGED_VIOLATIONS]],
            "max_text_ratio": round(self.max_text_ratio, 3),
            "max_image_ratio": round(self.max_image_ratio, 3),
            "min_inside_ratio": round(self.min_inside_ratio, 3),
            "free_y_ranges": self.free_y_ranges,
        }


def needs_check(metas: Sequence[LayerSplitResult], preserve_source_order: bool = False) -> bool:
    """Only model-placed images can pile up; splitter source layouts always carry bboxes."""
    return not preserve_source_order and any(not _has_layout(meta) for meta in metas)


def free_y_ranges(
    canvas_height: float,
    metas: Sequence[LayerSplitResult],
    text_specs: Sequence[Dict[str, Any]],
    canvas_width: float,
) -> List[List[int]]:
    """Vertical canvas intervals not used by fixed text boxes / caller-positioned images.

    Empty when nothing is fixed (the whole canvas is free; not worth saying).
    """
    occupied: List[Tuple[float, float]] = []
    for spec in text_specs:
        _, y, _, h = rotated_bounds(spec["bbox"], float(spec.get("rotation") or 0.0))
        occupied.append((y, y + h))
    for meta in metas:
        box = (meta.extra or {}).get("start_bbox") or (list(meta.bbox) if meta.bbox else None)
        if not box:
            continue
        rotation = float((meta.extra or {}).get("rotation") or 0.0)
        x, y, w, h = rotated_bounds(box, rotation) if rotation else [float(v) for v in box]
        if w * h >= BACKGROUND_CANVAS_RATIO * canvas_width * canvas_height:
            continue
        occupied.append((y, y + h))
    if not occupied:
        return []
    occupied.sort()
    free: List[List[int]] = []
    cursor = 0.0
    for top, bottom in occupied:
        if top - cursor >= MIN_FREE_RANGE:
            free.append([int(math.ceil(max(0.0, cursor))), int(math.floor(min(canvas_height, top)))])
        cursor = max(cursor, bottom)
    if canvas_height - cursor >= MIN_FREE_RANGE:
        free.append([int(math.ceil(max(0.0, cursor))), int(canvas_height)])
    return [r for r in free if r[1] - r[0] >= MIN_FREE_RANGE]


def check_layout_overlap(
    dsl: Dict[str, Any],
    metas: Sequence[LayerSplitResult],
    text_specs: Sequence[Dict[str, Any]] = (),
) -> OverlapReport:
    """Run all rules at the 50% time and the last frame. Never mutates ``dsl``."""
    meta_block = dsl.get("meta") or {}
    width, height = meta_block.get("width"), meta_block.get("height")
    duration = meta_block.get("duration")
    fps = meta_block.get("fps") if _number(meta_block.get("fps")) and meta_block.get("fps") > 0 else 30
    if not all(_number(v) and v > 0 for v in (width, height, duration)):
        return OverlapReport(checked=False, skipped_reason="unreadable_meta")
    if not any(not _has_layout(meta) for meta in metas):
        return OverlapReport(checked=False, skipped_reason="all_images_positioned")

    # Caller rotations are applied after validation; evaluate the final geometry.
    work = copy.deepcopy(dsl)
    rotation_report = apply_rotations(work, metas, text_specs)
    if rotation_report:
        clamp_rotated_layers(work, metas, rotation_report)

    times = [round(float(duration) * 0.5, 4), round(max(0.0, float(duration) - 1.0 / float(fps)), 4)]
    canvas_area = float(width) * float(height)
    prints_per_time = [footprints_at(work, metas, text_specs, t) for t in times]
    results = [_pair_ratios(prints, canvas_area) for prints in prints_per_time]
    per_time = [hits for hits, _ in results]
    maxima = [m for _, m in results]
    report = OverlapReport(
        checked=True,
        sample_times=times,
        max_text_ratio=max(m["text"] for m in maxima),
        max_image_ratio=max(m["image"] for m in maxima),
    )
    for key, first in per_time[0].items():
        if key not in per_time[1]:
            continue
        second = per_time[1][key]
        coverer, covered = first["coverer"], first["covered"]
        ratio = min(first["ratio"], second["ratio"])
        report.violations.append({
            "rule": key[0],
            "coverer_id": coverer.key,
            "coverer_idx": coverer.idx,
            "covered_id": covered.key,
            "covered_idx": covered.idx,
            "ratio": round(ratio, 3),
            "coverer_bbox": _bounds(coverer.polygon),
            "covered_bbox": _bounds(covered.polygon),
            "label": f"{coverer.label} 盖住了{covered.label}约 {round(ratio * 100)}%",
        })
    canvas = box_polygon([0, 0, width, height])
    inside = [_inside_ratios(prints, canvas, canvas_area) for prints in prints_per_time]
    if inside[0] or inside[1]:
        report.min_inside_ratio = min(ratio for ratios in inside for ratio, _ in ratios.values())
    for key, (ratio_mid, image) in inside[0].items():
        if key not in inside[1]:
            continue
        ratio_end, image_end = inside[1][key]
        if ratio_mid >= MIN_INSIDE_RATIO or ratio_end >= MIN_INSIDE_RATIO:
            continue
        ratio, shown = (ratio_mid, image) if ratio_mid >= ratio_end else (ratio_end, image_end)
        report.violations.append({
            "rule": "offcanvas",
            "coverer_id": image.key,
            "coverer_idx": image.idx,
            "covered_id": None,
            "covered_idx": None,
            "ratio": round(ratio, 3),
            "coverer_bbox": _bounds(shown.polygon),
            "covered_bbox": [0, 0, float(width), float(height)],
            "label": f"{image.label} 大部分在画布外（只有 {math.floor(ratio * 100)}% 在画布内）",
        })
    order = {"text": 0, "image": 1, "offcanvas": 2}
    report.violations.sort(key=lambda row: (order.get(row["rule"], 9), -row["ratio"]))
    if any(row["rule"] != "offcanvas" for row in report.violations):
        report.free_y_ranges = free_y_ranges(float(height), metas, text_specs, float(width))
    return report


# --- English summaries (messages, warnings) --------------------------------------

def violation_text(row: Dict[str, Any]) -> str:
    """One violation in English, from its structured fields (never the model-facing ``label``)."""
    def image(idx: Any, key: Any) -> str:
        return f"image [{idx}] {key}" if idx is not None else f"image {key}"

    rule, ratio = row.get("rule"), float(row.get("ratio") or 0.0)
    coverer = image(row.get("coverer_idx"), row.get("coverer_id"))
    if rule == "offcanvas":
        return f"{coverer} is mostly off canvas (only {math.floor(ratio * 100 + 1e-6)}% inside)"
    covered = (f"text {row.get('covered_id')}" if rule == "text"
               else image(row.get("covered_idx"), row.get("covered_id")))
    return f"{coverer} covers about {round(ratio * 100)}% of {covered}"


# --- retry feedback -----------------------------------------------------------

def overlap_feedback(report: OverlapReport) -> str:
    """Body of the retry feedback; callers add their own header and closing line."""
    stacked = [row for row in report.violations if row["rule"] != "offcanvas"]
    outside = [row for row in report.violations if row["rule"] == "offcanvas"]
    parts: List[str] = []
    if stacked:
        shown = stacked[:MAX_FEEDBACK_ITEMS]
        head = "没有 start_bbox 的图片摆放后几乎叠在一起：" + "；".join(row["label"] for row in shown)
        if len(stacked) > MAX_FEEDBACK_ITEMS:
            head += f" 等（共 {len(stacked)} 处）"
        parts.append(head + "。")
        if any(row["rule"] == "text" for row in stacked):
            parts.append("文字素材的位置是固定占用区，不能被图片压住（轻微贴边可以）。")
        if any(row["rule"] == "image" for row in stacked):
            parts.append("下层元素被上层盖住一半以上就看不清了；只有内容整体落在比它大得多的卡片/底图内、且位于卡片上层时才允许叠放。")
        parts.append("文字素材和带 start_bbox 的图层保持不动，只重新安排没有 start_bbox 的图片的位置和大小（必要时整体缩小），"
                     "让各功能元素各占一块区域。")
        if report.free_y_ranges:
            ranges = "、".join(f"y={top}–{bottom}" for top, bottom in report.free_y_ranges)
            parts.append(f"画布上未被固定元素占用的纵向区间：{ranges}，可优先把这些图片放进去。")
    if outside:
        shown = outside[:MAX_FEEDBACK_ITEMS]
        head = "；".join(row["label"] for row in shown)
        if len(outside) > MAX_FEEDBACK_ITEMS:
            head += f" 等（共 {len(outside)} 处）"
        parts.append(head + "。请检查 anchor 与 position 的配对：anchor 为中心时 position 应是元素中心坐标"
                     "（含父级 null 的 anchor/position 一并核对），静止展示时元素应完整落在画布内。")
    return "".join(parts)


class LayoutOverlapError(ValidationError):
    """Model-placed images pile up or sit off canvas; retryable, carries prose feedback.

    ``feedback`` is the with-layers retry text (``layout_overlap_feedback``);
    ``model_feedback`` the short diagnostic other retries send.
    """

    reason = "layout_overlap"

    def __init__(self, report: OverlapReport) -> None:
        self.report = report
        self.feedback = overlap_feedback(report)
        shown = report.violations[:MAX_FEEDBACK_ITEMS]
        stacked = any(row["rule"] != "offcanvas" for row in report.violations)
        summary = "；".join(row["label"] for row in shown)
        kind = "过于重叠" if stacked else "超出画布"
        super().__init__(
            ("images overlap too much" if stacked else "images sit off canvas") + ": "
            + "; ".join(violation_text(row) for row in shown),
            model_feedback=f"图层摆放{kind}: {summary}",
        )


def layout_overlap_feedback(exc: Optional[BaseException]) -> str:
    """Retry feedback attached by ``LayoutOverlapError``, else ''."""
    return exc.feedback if isinstance(exc, LayoutOverlapError) else ""
