"""Distinct sibling z values.

Among siblings the larger initial ``position`` z (the static ``value[2]``, else
the first keyframe's ``start[2]``) renders on top. For equal z our converter
(``IrToLottieConverter._flatten``) puts the later sibling on top, while the
design-bridge converter (``@galacean/dsl-ir``) orders by id string,
so the same DSL stacked differently on the two sides.

``separate_tied_z`` gives tied siblings distinct z values that keep today's
order of our converter (sorted by z, then array index); ``layer_order_report``
is the observe-only comparison of the rendered order with the
bottom-to-top order of ``layer_urls``. ``keep_free_layer_slots`` keeps
layers without a source index where the model stacked them after the source
order was restored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional, Sequence

from .layout_overlap import _tree

# Step between separated values when the gap to the next distinct z allows it.
DEFAULT_STEP = 0.001
MIN_DECIMALS = 6
MAX_DECIMALS = 15
# Requested boxes overlap when they intersect by more than this in both axes.
OVERLAP_MIN_PX = 4
MAX_REPORTED_PAIRS = 20


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def initial_z(layer: Dict[str, Any]) -> float:
    """Stacking z as our converter reads it (``_layer_z``); 0 when unreadable."""
    pos = layer.get("position")
    if not isinstance(pos, dict):
        return 0.0
    curves = pos.get("animation")
    if pos.get("a") and isinstance(curves, list) and curves:
        point = curves[0].get("start") if isinstance(curves[0], dict) else None
    else:
        point = pos.get("value")
    if isinstance(point, list) and len(point) > 2 and _finite(point[2]):
        return point[2]
    return 0.0


def _writable(layer: Dict[str, Any]) -> bool:
    """z can be rewritten: every position vector is ``[x, y, z]`` with a finite z
    (the shape ``restore_source_layer_order`` writes)."""
    pos = layer.get("position")
    if not isinstance(pos, dict):
        return False

    def ok(vector: Any) -> bool:
        return isinstance(vector, list) and len(vector) == 3 and _finite(vector[2])

    if pos.get("a") is False:
        return ok(pos.get("value"))
    if pos.get("a") is True:
        curves = pos.get("animation")
        return (isinstance(curves, list) and bool(curves)
                and all(isinstance(c, dict) and ok(c.get("start")) and ok(c.get("end")) for c in curves))
    return False


def _shift_z(layer: Dict[str, Any], new_z: float, decimals: Optional[int]) -> None:
    """Move the layer's z to *new_z*; an animation moves every keyframe by the
    same amount (tangents untouched). Vectors are copied before the write, so a
    list shared with another layer is never changed through this one."""
    pos = layer["position"]
    if pos["a"] is False:
        pos["value"] = list(pos["value"])
        pos["value"][2] = new_z
        return
    delta = new_z - initial_z(layer)
    for index, curve in enumerate(pos["animation"]):
        for key in ("start", "end"):
            moved = list(curve[key])
            if index == 0 and key == "start":
                moved[2] = new_z
            else:
                value = moved[2] + delta
                moved[2] = round(value, decimals) if decimals is not None else value
            curve[key] = moved


@dataclass
class _Unit:
    """Siblings that keep one z: a layer, or the same-z members of one particle effect."""

    index: int                  # array index of the first member
    z: float
    pinned: bool                # locked or not writable: keeps its z
    members: List[Dict[str, Any]] = field(default_factory=list)


def _units(
    siblings: List[Any], locked_ids: Collection[Any], group_of: Dict[str, int],
) -> List[_Unit]:
    units: List[_Unit] = []
    grouped: Dict[tuple, _Unit] = {}
    for index, layer in enumerate(siblings):
        if not isinstance(layer, dict):
            continue
        lid = layer.get("id")
        named = isinstance(lid, str) and bool(lid)
        # A layer without a usable id cannot be locked or audited by id: never moved.
        pinned = not named or lid in locked_ids or not _writable(layer)
        z = initial_z(layer)
        group = group_of.get(lid) if named else None
        if group is not None and (group, z) in grouped:
            unit = grouped[(group, z)]
            unit.members.append(layer)
            unit.pinned = unit.pinned or pinned
            continue
        unit = _Unit(index=index, z=z, pinned=pinned, members=[layer])
        units.append(unit)
        if group is not None:
            grouped[(group, z)] = unit
    # Our converter's order, bottom to top.
    units.sort(key=lambda unit: (unit.z, unit.index))
    return units


def _group_index(particle_groups: Iterable[Iterable[Any]]) -> Dict[str, int]:
    group_of: Dict[str, int] = {}
    for number, group in enumerate(particle_groups or ()):
        for lid in group:
            if isinstance(lid, str):
                group_of.setdefault(lid, number)
    return group_of


def _free_flags(units: List[_Unit]) -> List[bool]:
    """Units that need a new z: in a tie, every unit outside the span of its
    pinned units (the first unit when none is pinned) moves below or above it."""
    free = [False] * len(units)
    start = 0
    while start < len(units):
        end = start
        while end + 1 < len(units) and units[end + 1].z == units[start].z:
            end += 1
        if end > start:
            pins = [i for i in range(start, end + 1) if units[i].pinned] or [start]
            for i in range(start, end + 1):
                free[i] = i < pins[0] or i > pins[-1]
        start = end + 1
    return free


def _run_values(lo: Optional[float], hi: Optional[float], up: int, down: int) -> Optional[tuple]:
    """(values, decimals) for *up* units just above *lo* and *down* units just
    below *hi*, strictly between them; None when they cannot be told apart."""
    if lo is not None and hi is not None:
        step = min(DEFAULT_STEP, (hi - lo) / (up + down + 1))
    else:
        # Unbounded side: a step the float resolution near the anchor still shows.
        step = max(DEFAULT_STEP, math.ulp(lo if lo is not None else hi) * 1024)
    raw = [lo + step * k for k in range(1, up + 1)] if up else []
    raw += [hi - step * k for k in range(down, 0, -1)] if down else []

    def fits(values: List[float]) -> bool:
        return (all(a < b for a, b in zip(values, values[1:]))
                and (lo is None or values[0] > lo) and (hi is None or values[-1] < hi))

    for decimals in range(MIN_DECIMALS, MAX_DECIMALS + 1):
        rounded = [round(value, decimals) for value in raw]
        if fits(rounded):
            return rounded, decimals
    return (raw, None) if fits(raw) else None


def _separate(units: List[_Unit], audit: List[Dict[str, Any]]) -> None:
    free = _free_flags(units)
    i = 0
    while i < len(units):
        if not free[i]:
            i += 1
            continue
        j = i
        while j < len(units) and free[j]:
            j += 1
        run = units[i:j]
        lo = units[i - 1].z if i > 0 else None
        hi = units[j].z if j < len(units) else None
        # Units of the lower tie go just above it, those of the upper tie just below.
        up = sum(1 for unit in run if hi is None or unit.z < hi)
        result = _run_values(lo, hi, up, len(run) - up)
        if result is not None:
            values, decimals = result
            for unit, value in zip(run, values):
                for layer in unit.members:
                    _shift_z(layer, value, decimals)
                    audit.append({"layer_id": layer["id"], "from_z": unit.z, "to_z": value})
        i = j


def separate_tied_z(
    dsl: Dict[str, Any],
    *,
    locked_ids: Collection[Any] = frozenset(),
    particle_groups: Iterable[Iterable[Any]] = (),
) -> List[Dict[str, Any]]:
    """Give siblings that share an initial z distinct values, in place.

    For every sibling list the order sorted by (z, array index), our
    converter's stacking, is kept: in a tie the first layer keeps its z and the
    later ones step up (by ``DEFAULT_STEP``, or a fraction of the gap when the
    next distinct z is closer), strictly below the next distinct z, so no other
    relation changes. Values are rounded to at least 6 decimals, with more when
    the gap is narrow.

    ``locked_ids`` keep their z; unlocked members of their tie move below or
    above them in order (tied layers between two locked ones cannot move).
    Each collection in ``particle_groups`` is one particle effect whose
    systems share a position on purpose: its same-z members in one sibling
    list move as one unit at the array index of the first member. A layer
    without a non-empty string id, or whose position is not ``[x, y, z]``
    vectors with a finite z, is never moved. An animated position shifts
    ``start[2]``/``end[2]`` of every segment alike; tangents stay.

    Returns ``[{"layer_id", "from_z", "to_z"}]`` for every moved layer.
    """
    audit: List[Dict[str, Any]] = []
    group_of = _group_index(particle_groups)

    def visit(siblings: Any) -> None:
        if not isinstance(siblings, list):
            return
        _separate(_units(siblings, locked_ids, group_of), audit)
        for layer in siblings:
            if isinstance(layer, dict):
                visit(layer.get("children"))

    visit(dsl.get("layers"))
    return audit


def tied_layer_count(dsl: Dict[str, Any], *, particle_groups: Iterable[Iterable[Any]] = ()) -> int:
    """Layers that share their initial z with a sibling (members of one particle
    effect count only when their shared z ties with another sibling)."""
    group_of = _group_index(particle_groups)
    count = 0

    def visit(siblings: Any) -> None:
        nonlocal count
        if not isinstance(siblings, list):
            return
        units = _units(siblings, frozenset(), group_of)
        for i, unit in enumerate(units):
            if ((i > 0 and units[i - 1].z == unit.z)
                    or (i + 1 < len(units) and units[i + 1].z == unit.z)):
                count += len(unit.members)
        for layer in siblings:
            if isinstance(layer, dict):
                visit(layer.get("children"))

    visit(dsl.get("layers"))
    return count


def layer_z_snapshot(dsl: Dict[str, Any]) -> Dict[int, float]:
    """Initial z of every layer object (keyed by ``id()``), for ``keep_free_layer_slots``."""
    snapshot = {}

    def visit(layers):
        if not isinstance(layers, list):
            return
        for layer in layers:
            if isinstance(layer, dict):
                snapshot[id(layer)] = initial_z(layer)
                visit(layer.get("children"))

    visit(dsl.get("layers"))
    return snapshot


_BELOW, _ABOVE = "below", "above"


def keep_free_layer_slots(
    dsl: Dict[str, Any], reports: Sequence[Dict[str, Any]], before: Mapping[int, float],
    *, particle_groups: Iterable[Iterable[Any]] = (),
) -> List[Dict[str, Any]]:
    """Keep layers without a source index where the model stacked them.

    Call after ``restore_source_layer_order`` / ``restore_source_group_order``
    (``source_layer_order``) with the ``layer_z_snapshot`` taken before them.
    In each sibling list that holds a source layer (or a group containing one),
    every other layer is
    read in the model's stacking: below all source-holding siblings, above
    all of them, or else on the nearest one below it. It is moved only when
    the restore broke that: below / above all stays below / above all, and a
    layer on a sibling stays just above it (under the next one in the restored
    order). Layers of one slot keep their order and equal z stays equal
    (``separate_tied_z`` splits ties later). Source-holding layers and layers
    whose position is not writable are never moved.

    ``particle_groups`` (as in ``separate_tied_z``): the systems of one
    particle effect that shared a z in the model's answer are read as one unit
    at the array index of its first member, so they land in the same slot.

    Returns ``[{"layer_id", "from_z", "to_z"}]`` for every moved layer.
    """
    source_ids = {row["layer_id"] for row in reports}
    group_of = _group_index(particle_groups)
    holds = {}
    changes = []

    def mark(layers):
        found = False
        for layer in layers if isinstance(layers, list) else []:
            if isinstance(layer, dict):
                holds[id(layer)] = mark(layer.get("children")) or layer.get("id") in source_ids
                found = found or holds[id(layer)]
        return found

    def now(item):
        return initial_z(item[1]), item[0]

    def place(members):
        def was(layer):
            return before.get(id(layer), initial_z(layer))

        # One effect's same-z systems sort at the index of their first member.
        first = {}
        for index, layer in members:
            lid = layer.get("id")
            if isinstance(lid, str) and lid in group_of:
                first.setdefault((group_of[lid], was(layer)), index)

        def model_key(item):
            index, layer = item
            lid = layer.get("id")
            unit = first.get((group_of[lid], was(layer))) if isinstance(lid, str) and lid in group_of else None
            return was(layer), index if unit is None else unit, index

        model = sorted(members, key=model_key)
        total = sum(holds[id(layer)] for _, layer in members)
        slots = {_BELOW: [], _ABOVE: []}
        below = None
        seen = 0
        for item in model:
            if holds[id(item[1])]:
                below, seen = item, seen + 1
                slots.setdefault(id(item[1]), [])
                continue
            key = _BELOW if seen == 0 else _ABOVE if seen == total else id(below[1])
            slots.setdefault(key, []).append(item)
        # Source-holding siblings that tie (a group whose z was not repaired)
        # get distinct z in the converter's order first, as separate_tied_z
        # would, so a slot between them exists; sources keep their rank.
        tied = [_Unit(index=index, z=initial_z(layer), members=[layer],
                      pinned=(not isinstance(layer.get("id"), str) or not layer["id"]
                              or layer["id"] in source_ids or not _writable(layer)))
                for index, layer in members if holds[id(layer)]]
        tied.sort(key=lambda unit: (unit.z, unit.index))
        _separate(tied, changes)
        anchors = sorted((item for item in members if holds[id(item[1])]), key=now)
        intervals = [(None, anchors[0], slots[_BELOW])]
        for k, anchor in enumerate(anchors):
            upper = anchors[k + 1] if k + 1 < len(anchors) else None
            intervals.append((anchor, upper, slots[id(anchor[1])] + (slots[_ABOVE] if upper is None else [])))
        for lower, upper, items in intervals:
            if all((lower is None or now(lower) < now(item)) and (upper is None or now(item) < now(upper))
                   for item in items):
                continue
            movable = [layer for _, layer in items
                       if _writable(layer) and isinstance(layer.get("id"), str) and layer["id"]]
            distinct = sorted({initial_z(layer) for layer in movable})
            lo = initial_z(lower[1]) if lower is not None else None
            hi = initial_z(upper[1]) if upper is not None else None
            if not distinct or (lo is not None and hi is not None and not lo < hi):
                continue
            result = _run_values(lo, hi, len(distinct) if lo is not None else 0,
                                 0 if lo is not None else len(distinct))
            if result is None:
                continue
            values, decimals = result
            target = dict(zip(distinct, values))
            for layer in movable:
                old = initial_z(layer)
                _shift_z(layer, target[old], decimals)
                changes.append({"layer_id": layer["id"], "from_z": old, "to_z": target[old]})

    def visit(siblings):
        members = [(i, layer) for i, layer in enumerate(siblings if isinstance(siblings, list) else [])
                   if isinstance(layer, dict)]
        if any(holds[id(layer)] for _, layer in members) and not all(holds[id(layer)] for _, layer in members):
            place(members)
        for _, layer in members:
            visit(layer.get("children"))

    mark(dsl.get("layers"))
    visit(dsl.get("layers"))
    return changes


def _box(value: Any) -> Optional[List[float]]:
    if (isinstance(value, (list, tuple)) and len(value) == 4 and all(_finite(v) for v in value)
            and value[2] > 0 and value[3] > 0):
        return [float(v) for v in value]
    return None


def layer_order_report(
    dsl: Dict[str, Any], layer_urls: Sequence[str], layer_positions: Sequence[Any],
) -> Dict[str, Any]:
    """Overlapping requested boxes whose output stacking contradicts ``layer_urls``.

    ``layer_urls`` is bottom to top. Two input layers overlap when their
    ``layer_positions`` boxes intersect by more than ``OVERLAP_MIN_PX`` in both
    width and height; such a pair is inverted when the output renders the
    earlier one above the later one. Rendering order is the paint order of
    the whole tree (``layout_overlap._tree``: children above their parent), so
    rotation wrappers and groups count; output layers bind to inputs by exact asset URL.
    Callers skip requests with duplicate URLs.
    """
    _, _, ranks = _tree(dsl)    # id -> front-to-back rank, 0 = top

    rank_of_url: Dict[str, int] = {}

    def visit(layers: Any) -> None:
        if not isinstance(layers, list):
            return
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            asset = layer.get("asset")
            url = asset.get("url") if isinstance(asset, dict) else None
            lid = layer.get("id")
            if (layer.get("type") == "layer" and isinstance(url, str) and isinstance(lid, str)
                    and lid in ranks and url not in rank_of_url):
                rank_of_url[url] = ranks[lid]
            visit(layer.get("children"))

    visit(dsl.get("layers"))
    boxes = [_box(layer_positions[i]) if i < len(layer_positions) else None for i in range(len(layer_urls))]
    overlap_pairs = 0
    inverted: List[List[int]] = []
    for i in range(len(layer_urls)):
        for j in range(i + 1, len(layer_urls)):
            a, b = boxes[i], boxes[j]
            if a is None or b is None:
                continue
            width = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
            height = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            if width <= OVERLAP_MIN_PX or height <= OVERLAP_MIN_PX:
                continue
            overlap_pairs += 1
            rank_i, rank_j = rank_of_url.get(layer_urls[i]), rank_of_url.get(layer_urls[j])
            if rank_i is not None and rank_j is not None and rank_i < rank_j:
                inverted.append([i, j])
    return {
        "layer_count": len(layer_urls),
        "positioned_count": sum(box is not None for box in boxes),
        "unbound_count": sum(url not in rank_of_url for url in layer_urls),
        "overlap_pairs": overlap_pairs,
        "inverted_pairs": len(inverted),
        "inverted": inverted[:MAX_REPORTED_PAIRS],
    }
