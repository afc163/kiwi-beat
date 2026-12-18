"""Apply caller-supplied initial rotations to user image layers (and rotated text).

The request field ``layer_rotations`` (one Z-axis angle per ``layer_urls``
entry, degrees, clockwise) is never shown to the animator as a DSL value: the
model plans a normal unrotated layer from ``start_bbox``. After every
validation and repair step has run, ``apply_rotations`` rewrites each rotated
*unit* into

    <id>__rot (null)   position = model's position (every keyframe shifted by v),
                       anchor = v, rotation = [0, 0, angle] fixed, scale 1
      └ <id>           position = [0, 0, 0]; anchor / scale / rotation / opacity /
                       time_range exactly as the model wrote them

where ``v`` is the vector from the unit's anchor to its visual centre. Reading
the chain inside-out: the model's scale and rotation animations happen first,
in the unit's own axes (a squash on a tilted button squashes along the
button), then the fixed tilt is applied about the centre, then the model's
position animation moves the result in canvas axes (a bounce still goes up, an
entrance from the left still comes from the left).

The *unit* is the rotated layer itself, or, when the model grouped only
same-angle rotated layers under a null and animates that null, the group: the
wrapper then sits outside the group so the group's animation is tilted too.
Inside such a group each leaf is pre-rotated the other way about the group
centre so its centre still lands where the caller's bbox says.

Nothing is baked into pixels: the image keeps its URL and id. Null parents do
not pass opacity or in/out points to children in Lottie or GE, so those stay
on the original layer.

When a rotated image has no ``start_bbox`` the model chose the layout from the
unrotated size, so ``clamp_rotated_layers`` afterwards nudges the wrapper
until the rotated footprint lies inside the canvas. Layers with a
caller-supplied ``start_bbox`` are never moved.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..types import LayerSplitResult

WRAPPER_SUFFIX = "__rot"
# Name of a wrapper: the unit's name plus this suffix. Wrappers are recognised
# by their id (WRAPPER_SUFFIX), never by name, so wrappers named by an older
# version (another suffix) in an edit base are handled the same way.
WRAPPER_NAME_SUFFIX = " rotation wrapper"
_EPS = 1e-6
_ANGLE_EPS = 1e-3

Entry = Tuple[List[Any], int, Dict[str, Any], Optional[str]]


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


# --- request field -------------------------------------------------------------

def parse_layer_rotations(raw: Any, layer_count: int) -> List[float]:
    """Validate the request field and return one angle per layer (0 when absent).

    Each item is a number or ``[0, 0, z]``; ``null`` means no rotation. Only
    Z-axis rotation is meaningful for 2D output, so X/Y components must be 0.
    """
    if raw is None:
        return [0.0] * layer_count
    if not isinstance(raw, (list, tuple)):
        raise ValueError("layer_rotations must be an array matching layer_urls by index")
    if len(raw) > layer_count:
        raise ValueError(f"layer_rotations has {len(raw)} items, more than the {layer_count} of layer_urls")
    angles: List[float] = []
    for idx, item in enumerate(raw):
        if item is None:
            angles.append(0.0)
            continue
        if isinstance(item, (list, tuple)):
            if len(item) != 3 or not all(_number(v) for v in item):
                raise ValueError(f"layer_rotations[{idx}] must be a number or [0, 0, z]")
            if abs(item[0]) > _EPS or abs(item[1]) > _EPS:
                raise ValueError(f"layer_rotations[{idx}] supports Z-axis rotation only: X/Y must be 0")
            item = item[2]
        if not _number(item):
            raise ValueError(f"layer_rotations[{idx}] must be a number or [0, 0, z]")
        angles.append(float(item))
    angles.extend([0.0] * (layer_count - len(angles)))
    return angles


def rotated_bounds(bbox: Sequence[float], angle_deg: float) -> List[float]:
    """Axis-aligned footprint ``[x, y, w, h]`` of ``bbox`` rotated about its centre."""
    x, y, w, h = (float(v) for v in bbox)
    rad = math.radians(angle_deg)
    cos_a, sin_a = abs(math.cos(rad)), abs(math.sin(rad))
    width = w * cos_a + h * sin_a
    height = w * sin_a + h * cos_a
    cx, cy = x + w / 2.0, y + h / 2.0
    return [round(cx - width / 2.0, 2), round(cy - height / 2.0, 2), round(width, 2), round(height, 2)]


# --- DSL helpers ---------------------------------------------------------------

def _static(value: Any) -> Dict[str, Any]:
    return {"a": False, "value": value}


def _rest_xy(prop: Any, default: Tuple[float, float]) -> Optional[Tuple[float, float]]:
    """Resting x/y of a transform property: the static value, else the longest
    held segment (start == end), else the end of the last segment."""
    if not isinstance(prop, dict):
        return default
    if not prop.get("a"):
        value = prop.get("value")
        if isinstance(value, list) and len(value) >= 2 and all(_number(v) for v in value[:2]):
            return float(value[0]), float(value[1])
        return default
    curves = [c for c in prop.get("animation") or [] if isinstance(c, dict)]
    if not curves:
        return None
    best: Optional[Tuple[float, Tuple[float, float]]] = None
    for curve in curves:
        start, end, t = curve.get("start"), curve.get("end"), curve.get("t")
        if not (isinstance(start, list) and isinstance(end, list) and len(start) >= 2 and len(end) >= 2):
            return None
        if not all(_number(v) for v in (*start[:2], *end[:2])):
            return None
        held = abs(start[0] - end[0]) < _EPS and abs(start[1] - end[1]) < _EPS
        if held and isinstance(t, list) and len(t) == 2 and all(_number(v) for v in t):
            duration = float(t[1]) - float(t[0])
            if best is None or duration > best[0]:
                best = (duration, (float(end[0]), float(end[1])))
    if best is not None:
        return best[1]
    last = curves[-1]["end"]
    return float(last[0]), float(last[1])


def _rest_rotation_z(prop: Any) -> Optional[float]:
    if not isinstance(prop, dict):
        return 0.0
    if not prop.get("a"):
        value = prop.get("value")
        if isinstance(value, list) and len(value) >= 3 and _number(value[2]):
            return float(value[2])
        return 0.0
    return None   # animated rotation: footprint depends on time, leave alone


def _is_plain_at_rest(node: Dict[str, Any]) -> bool:
    """Translation-only container at rest: scale 1 and rotation 0, static."""
    scale, rot = node.get("scale"), node.get("rotation")
    if isinstance(scale, dict) and scale.get("a"):
        return False
    if isinstance(rot, dict) and rot.get("a"):
        return False
    s = _rest_xy(scale, (1.0, 1.0))
    r = _rest_rotation_z(rot)
    return s is not None and r is not None and abs(s[0] - 1) < 1e-3 and abs(s[1] - 1) < 1e-3 and abs(r) < _EPS


def _shift_position(prop: Dict[str, Any], dx: float, dy: float) -> None:
    """Translate a position property, every keyframe included (shape unchanged)."""
    if not prop.get("a"):
        value = prop["value"]
        value[0] = round(value[0] + dx, 3)
        value[1] = round(value[1] + dy, 3)
        return
    for curve in prop.get("animation") or []:
        for key in ("start", "end"):
            point = curve[key]
            point[0] = round(point[0] + dx, 3)
            point[1] = round(point[1] + dy, 3)


def _rest_top_left(layer: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """Top-left of the layer at rest, for pairing duplicate URLs to start_bbox."""
    def first(prop: Any) -> Optional[List[float]]:
        if not isinstance(prop, dict):
            return None
        if prop.get("a"):
            curves = prop.get("animation") or []
            start = curves[0].get("start") if curves and isinstance(curves[0], dict) else None
            return list(start) if isinstance(start, list) else None
        value = prop.get("value")
        return list(value) if isinstance(value, list) else None

    position, anchor = first(layer.get("position")), first(layer.get("anchor"))
    if not position or len(position) < 2 or not all(_number(v) for v in position[:2]):
        return None
    ax, ay = 0.0, 0.0
    if anchor and len(anchor) >= 2 and all(_number(v) for v in anchor[:2]):
        ax, ay = float(anchor[0]), float(anchor[1])
    return float(position[0]) - ax, float(position[1]) - ay


def _walk(container: List[Any], parent_id: Optional[str], out: List[Entry]) -> None:
    for index, layer in enumerate(container):
        if not isinstance(layer, dict):
            continue
        out.append((container, index, layer, parent_id))
        children = layer.get("children")
        if isinstance(children, list):
            _walk(children, layer.get("id"), out)


def _entries(dsl: Dict[str, Any]) -> List[Entry]:
    found: List[Entry] = []
    _walk(dsl.get("layers") or [], None, found)
    return found


def _all_ids(dsl: Dict[str, Any]) -> set:
    return {layer.get("id") for _, _, layer, _ in _entries(dsl) if isinstance(layer.get("id"), str)}


def _pair_layers(
    entries: List[Entry],
    metas: List[Tuple[int, LayerSplitResult, float]],
) -> List[Tuple[Entry, int, float]]:
    """Match DSL layers of one URL to the request slots of that URL."""
    if len(metas) == 1:
        idx, _, angle = metas[0]
        return [(entry, idx, angle) for entry in entries]
    # Duplicate URL: pair each layer with the nearest unused start_bbox, falling
    # back to document order when geometry is missing.
    scored = []
    for e_pos, entry in enumerate(entries):
        rest = _rest_top_left(entry[2])
        for m_pos, (idx, meta, angle) in enumerate(metas):
            if rest is not None and meta.bbox:
                distance = math.hypot(rest[0] - float(meta.bbox[0]), rest[1] - float(meta.bbox[1]))
            else:
                distance = 1e9 + abs(e_pos - m_pos)
            scored.append((distance, e_pos, m_pos, idx, angle))
    scored.sort()
    used_entries, used_metas, pairs = set(), set(), []
    for _, e_pos, m_pos, idx, angle in scored:
        if e_pos in used_entries or m_pos in used_metas:
            continue
        used_entries.add(e_pos)
        used_metas.add(m_pos)
        pairs.append((entries[e_pos], idx, angle))
    return pairs


def _is_user_image(layer: Dict[str, Any]) -> bool:
    asset = layer.get("asset")
    return layer.get("type") == "layer" and isinstance(asset, dict) and asset.get("source") == "user"


def _subtree(layer: Dict[str, Any]):
    children = layer.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, dict):
                yield child
                yield from _subtree(child)


# --- the rewrite ---------------------------------------------------------------

class _Leaf:
    """A rotated layer with its geometry in its own frame."""

    def __init__(self, entry: Entry, angle: float, box: List[float], anchor: Tuple[float, float],
                 *, idx: Optional[int] = None, has_layout: bool = True) -> None:
        self.entry = entry
        self.layer = entry[2]
        self.angle = angle
        self.box = box              # content box [x, y, w, h] relative to the layer origin
        self.anchor = anchor        # rest anchor (same frame)
        self.idx = idx
        self.has_layout = has_layout

    @property
    def centre(self) -> Tuple[float, float]:
        return self.box[0] + self.box[2] / 2.0, self.box[1] + self.box[3] / 2.0


def apply_rotations(
    dsl: Dict[str, Any],
    metas: Sequence[LayerSplitResult] = (),
    text_specs: Sequence[Dict[str, Any]] = (),
) -> List[Dict[str, Any]]:
    """Wrap every rotated unit. Call once, after all validation and repair
    passes; the rewrite is deterministic and idempotent (already wrapped layers
    are skipped). Returns one report row per rotated leaf."""
    entries = _entries(dsl)
    by_id: Dict[str, Entry] = {e[2]["id"]: e for e in entries if isinstance(e[2].get("id"), str)}
    parent_of: Dict[str, Optional[str]] = {e[2].get("id"): e[3] for e in entries}

    # Angle of every rotatable leaf (user images incl. 0°, text from specs).
    wanted: Dict[str, List[Tuple[int, LayerSplitResult, float]]] = {}
    for idx, meta in enumerate(metas):
        angle = float((meta.extra or {}).get("rotation") or 0.0)
        wanted.setdefault(meta.url, []).append((idx, meta, angle))
    by_url: Dict[str, List[Entry]] = {}
    for entry in entries:
        if _is_user_image(entry[2]) and entry[2]["asset"].get("url") in wanted:
            by_url.setdefault(entry[2]["asset"]["url"], []).append(entry)
    leaf_angle: Dict[str, float] = {}
    leaves: List[_Leaf] = []
    reports: List[Dict[str, Any]] = []
    rotated_rows: List[Tuple[_Leaf, Dict[str, Any]]] = []

    for url, slots in wanted.items():
        for entry, idx, angle in _pair_layers(by_url.get(url, []), slots):
            layer = entry[2]
            leaf_angle[layer["id"]] = angle
            if abs(angle) <= _EPS:
                continue
            row: Dict[str, Any] = {"layer_id": layer["id"], "idx": idx, "rotation": angle, "parent": entry[3]}
            width, height = layer.get("width"), layer.get("height")
            if not (_number(width) and _number(height) and width > 0 and height > 0):
                reports.append({**row, "wrapped": False, "reason": "missing_size"})
                continue
            anchor = _rest_xy(layer.get("anchor"), (0.0, 0.0)) or (0.0, 0.0)
            meta = metas[idx]
            has_layout = bool(meta.bbox or (meta.extra or {}).get("start_bbox"))
            leaf = _Leaf(entry, angle, [0.0, 0.0, float(width), float(height)], anchor, idx=idx, has_layout=has_layout)
            leaves.append(leaf)
            rotated_rows.append((leaf, row))

    specs_by_id = {str(s["id"]): s for s in text_specs}
    for entry in entries:
        layer = entry[2]
        spec = specs_by_id.get(str(layer.get("id"))) if layer.get("type") == "text" else None
        if spec is None:
            continue
        angle = float(spec.get("rotation") or 0.0)
        leaf_angle[layer["id"]] = angle
        if abs(angle) <= _EPS:
            continue
        x, y, w, h = (float(v) for v in spec["bbox"])
        px, py = (float(v) for v in spec["position"])
        row = {"layer_id": layer["id"], "rotation": angle, "parent": entry[3]}
        # The box is measured from the text origin (align point x baseline); the
        # anchor is the text's own one, converted to that frame by
        # ``text_pivot.convert_text_anchors`` (usually 0, or the box centre when
        # the model pivots on it), so the wrapper keeps the origin where
        # ``rest_position`` puts it either way.
        anchor = _rest_xy(layer.get("anchor"), (0.0, 0.0)) or (0.0, 0.0)
        leaf = _Leaf(entry, angle, [x - px, y - py, w, h], anchor)
        leaves.append(leaf)
        rotated_rows.append((leaf, row))

    if not rotated_rows:
        return reports

    def ancestors(layer_id: str) -> List[str]:
        chain: List[str] = []
        parent = parent_of.get(layer_id)
        while isinstance(parent, str) and parent in by_id:
            chain.append(parent)
            parent = parent_of.get(parent)
        return chain

    def plain_path(top_id: str, leaf_id: str) -> bool:
        """Every node strictly between ``top_id`` and ``leaf_id`` is a translation-only null."""
        for mid in ancestors(leaf_id):
            if mid == top_id:
                return True
            node = by_id[mid][2]
            if node.get("type") != "null" or not _is_plain_at_rest(node):
                return False
        return False

    # Unit detection: climb while the parent is a model-made null whose rotatable
    # leaves all share this angle and hang below it through translation-only nulls.
    # Every leaf under such a null then climbs to the same unit, so a group is
    # wrapped once and its leaves are never wrapped twice.
    def unit_for(leaf: _Leaf) -> Tuple[str, List[str]]:
        leaf_id = leaf.layer["id"]
        unit_id = leaf_id
        while True:
            parent = parent_of.get(unit_id)
            if not isinstance(parent, str) or parent not in by_id:
                break
            node = by_id[parent][2]
            if node.get("type") != "null" or parent.endswith(WRAPPER_SUFFIX):
                break
            subtree_leaves = [sub.get("id") for sub in _subtree(node) if sub.get("id") in leaf_angle]
            if any(abs(leaf_angle[sid] - leaf.angle) > _ANGLE_EPS for sid in subtree_leaves):
                break
            if not all(plain_path(parent, sid) for sid in subtree_leaves):
                break
            unit_id = parent
        chain: List[str] = []   # nodes strictly between the unit and the leaf, top first
        if unit_id != leaf_id:
            for mid in ancestors(leaf_id):
                if mid == unit_id:
                    break
                chain.insert(0, mid)
        return unit_id, chain

    ids = _all_ids(dsl)
    units: Dict[str, List[Tuple[_Leaf, Dict[str, Any], List[str]]]] = {}
    order: List[str] = []
    for leaf, row in rotated_rows:
        if any(a.endswith(WRAPPER_SUFFIX) for a in ancestors(leaf.layer["id"])):
            reports.append({**row, "wrapped": False, "reason": "already_wrapped"})
            continue
        unit_id, chain = unit_for(leaf)
        if unit_id not in units:
            order.append(unit_id)
        units.setdefault(unit_id, []).append((leaf, row, chain))

    for unit_id in order:
        members = units[unit_id]
        container, index, unit, parent_id = by_id[unit_id]
        angle = members[0][0].angle
        if unit_id == members[0][0].layer["id"] and len(members) == 1:
            leaf = members[0][0]
            cx, cy = leaf.centre
            v = (cx - leaf.anchor[0], cy - leaf.anchor[1])
            content_box = list(leaf.box)
            kind = "layer"
        else:
            # Group unit: leaf boxes in the unit's frame (chain nodes are translation-only).
            boxes: List[Tuple[_Leaf, List[float]]] = []
            for leaf, _, chain in members:
                ox, oy = 0.0, 0.0
                for mid in chain:
                    node = by_id[mid][2]
                    pos = _rest_xy(node.get("position"), (0.0, 0.0)) or (0.0, 0.0)
                    anc = _rest_xy(node.get("anchor"), (0.0, 0.0)) or (0.0, 0.0)
                    ox += pos[0] - anc[0]
                    oy += pos[1] - anc[1]
                pos = _rest_xy(leaf.layer.get("position"), (0.0, 0.0)) or (0.0, 0.0)
                boxes.append((leaf, [ox + pos[0] - leaf.anchor[0] + leaf.box[0], oy + pos[1] - leaf.anchor[1] + leaf.box[1],
                                     leaf.box[2], leaf.box[3]]))
            x0 = min(b[0] for _, b in boxes)
            y0 = min(b[1] for _, b in boxes)
            x1 = max(b[0] + b[2] for _, b in boxes)
            y1 = max(b[1] + b[3] for _, b in boxes)
            content_box = [x0, y0, x1 - x0, y1 - y0]
            cx, cy = x0 + (x1 - x0) / 2.0, y0 + (y1 - y0) / 2.0
            unit_anchor = _rest_xy(unit.get("anchor"), (0.0, 0.0)) or (0.0, 0.0)
            v = (cx - unit_anchor[0], cy - unit_anchor[1])
            kind = "group"
            # Pre-rotate each leaf the other way about the group centre so that the
            # wrapper's rotation puts its centre back where the caller placed it.
            rad = math.radians(-angle)
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            for leaf, box in boxes:
                lx, ly = box[0] + box[2] / 2.0 - cx, box[1] + box[3] / 2.0 - cy
                dx = (lx * cos_a - ly * sin_a) - lx
                dy = (lx * sin_a + ly * cos_a) - ly
                if abs(dx) > 1e-3 or abs(dy) > 1e-3:
                    _shift_position(leaf.layer["position"], dx, dy)
                    for m_leaf, m_row, _ in members:
                        if m_leaf is leaf:
                            m_row["shift"] = [round(dx, 3), round(dy, 3)]

        wrapper_id = wrap_with_rotation(container, index, unit, parent_id, angle, ids, v)
        for leaf, row, _ in members:
            reports.append({**row, "wrapped": True, "wrapper_id": wrapper_id, "unit_id": unit_id, "unit_kind": kind,
                            "content_box": [round(c, 3) for c in content_box],
                            "has_layout": leaf.has_layout})
    return reports


def apply_layer_rotations(dsl: Dict[str, Any], metas: Sequence[LayerSplitResult]) -> List[Dict[str, Any]]:
    """Image-only entry point (see ``apply_rotations``)."""
    return apply_rotations(dsl, metas, ())


def wrap_with_rotation(
    container: List[Any],
    index: int,
    unit: Dict[str, Any],
    parent_id: Optional[str],
    angle: float,
    ids: set,
    centre_offset: Tuple[float, float],
) -> str:
    """Replace ``container[index]`` with a null that tilts the unit about its centre.

    ``centre_offset`` is the vector from the unit's anchor to its visual centre
    in the unit's own frame. The wrapper takes the unit's position (every
    keyframe shifted by that vector) and the fixed angle; the unit keeps its
    anchor, scale, rotation, opacity and time_range and sits at position 0.
    Returns the wrapper id.
    """
    unit_id = unit.get("id")
    wrapper_id = f"{unit_id}{WRAPPER_SUFFIX}"
    n = 2
    while wrapper_id in ids:
        wrapper_id = f"{unit_id}{WRAPPER_SUFFIX}{n}"
        n += 1
    ids.add(wrapper_id)
    vx, vy = round(float(centre_offset[0]), 3), round(float(centre_offset[1]), 3)
    name = unit.get("name") or unit_id
    description = unit.get("description") if isinstance(unit.get("description"), dict) else {}
    position = unit.get("position")
    if not isinstance(position, dict):
        position = _static([0, 0, 0])
    wrapper_position = copy.deepcopy(position)   # keeps the model's z (stacking order)
    _shift_position(wrapper_position, vx, vy)
    wrapper: Dict[str, Any] = {
        "id": wrapper_id,
        "name": f"{name}{WRAPPER_NAME_SUFFIX}",
        "type": "null",
        "width": unit.get("width"),
        "height": unit.get("height"),
        "description": {
            "self": (f"Invisible control layer: tilts \"{name}\" by {angle}° about its centre; the position "
                     "animation is here, the transform animations stay on the child"),
            "composite": description.get("composite") or description.get("self") or str(name),
        },
        "parent": parent_id,
    }
    if "time_range" in unit:
        wrapper["time_range"] = list(unit["time_range"]) if isinstance(unit["time_range"], list) else unit["time_range"]
    wrapper["position"] = wrapper_position
    wrapper["rotation"] = _static([0, 0, angle])
    wrapper["scale"] = _static([1, 1, 1])
    wrapper["anchor"] = _static([vx, vy, 0])
    wrapper["opacity"] = _static(1)
    wrapper["children"] = [unit]

    unit["parent"] = wrapper_id
    unit["position"] = _static([0, 0, 0])
    container[index] = wrapper
    return wrapper_id


# --- canvas clamp for model-placed rotated units --------------------------------

def clamp_rotated_layers(
    dsl: Dict[str, Any],
    metas: Sequence[LayerSplitResult],
    rotation_report: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Keep model-placed rotated units inside the canvas.

    Only units whose leaves all lack a caller layout (no ``start_bbox``, no
    text spec) are considered: the model laid those out from the unrotated
    size, so the rotated footprint may poke out of the canvas. The wrapper's
    position (every keyframe, so the animation shape is unchanged) is shifted
    by the smallest offset that brings the rest footprint inside. Returns one
    report row per unit that was moved or could not be assessed.
    """
    meta_w, meta_h = dsl.get("meta", {}).get("width"), dsl.get("meta", {}).get("height")
    if not (_number(meta_w) and _number(meta_h) and meta_w > 0 and meta_h > 0):
        return []
    entries = _entries(dsl)
    by_id = {layer.get("id"): layer for _, _, layer, _ in entries if isinstance(layer.get("id"), str)}
    parent_of = {layer.get("id"): parent_id for _, _, layer, parent_id in entries}

    per_unit: Dict[str, List[Dict[str, Any]]] = {}
    for row in rotation_report:
        if row.get("wrapped") and isinstance(row.get("wrapper_id"), str):
            per_unit.setdefault(row["wrapper_id"], []).append(row)

    reports: List[Dict[str, Any]] = []
    for wrapper_id, rows in per_unit.items():
        if any(r.get("has_layout", True) for r in rows):
            continue   # caller-supplied layout: respect it
        wrapper = by_id.get(wrapper_id)
        unit = by_id.get(rows[0].get("unit_id"))
        if not isinstance(wrapper, dict) or not isinstance(unit, dict):
            continue
        report: Dict[str, Any] = {"layer_id": rows[0].get("layer_id"), "unit_id": rows[0].get("unit_id"),
                                  "wrapper_id": wrapper_id, "shifted": False}

        # Canvas-space offset contributed by the ancestors (translation-only at rest).
        offset_x, offset_y, skip = 0.0, 0.0, None
        ancestor = parent_of.get(wrapper_id)
        while isinstance(ancestor, str):
            node = by_id.get(ancestor)
            if not isinstance(node, dict):
                break
            pos = _rest_xy(node.get("position"), (0.0, 0.0))
            anc = _rest_xy(node.get("anchor"), (0.0, 0.0))
            if pos is None or anc is None or not _is_plain_at_rest(node):
                skip = f"parent_transform:{ancestor}"
                break
            offset_x += pos[0] - anc[0]
            offset_y += pos[1] - anc[1]
            ancestor = parent_of.get(ancestor)
        if skip:
            reports.append({**report, "reason": skip})
            continue

        pos = _rest_xy(wrapper.get("position"), (0.0, 0.0))
        anc = _rest_xy(wrapper.get("anchor"), (0.0, 0.0))
        unit_anchor = _rest_xy(unit.get("anchor"), (0.0, 0.0))
        unit_scale = _rest_xy(unit.get("scale"), (1.0, 1.0))
        unit_rot = _rest_rotation_z(unit.get("rotation"))
        box = rows[0].get("content_box")
        if pos is None or anc is None or unit_anchor is None or unit_scale is None or unit_rot is None \
                or not (isinstance(box, list) and len(box) == 4):
            reports.append({**report, "reason": "unreadable_rest_pose"})
            continue
        if abs(unit_rot) > _EPS or abs(unit_scale[0] - 1) > 1e-3 or abs(unit_scale[1] - 1) > 1e-3:
            reports.append({**report, "reason": "unit_transformed_at_rest"})
            continue
        canvas_box = [offset_x + pos[0] - anc[0] - unit_anchor[0] + box[0],
                      offset_y + pos[1] - anc[1] - unit_anchor[1] + box[1], box[2], box[3]]
        footprint = rotated_bounds(canvas_box, float(rows[0].get("rotation") or 0.0))
        fx, fy, fw, fh = footprint
        if fw > meta_w + 1e-6 or fh > meta_h + 1e-6:
            reports.append({**report, "reason": "larger_than_canvas", "footprint": footprint})
            continue
        dx = -fx if fx < 0 else (meta_w - (fx + fw) if fx + fw > meta_w else 0.0)
        dy = -fy if fy < 0 else (meta_h - (fy + fh) if fy + fh > meta_h else 0.0)
        if abs(dx) < 1e-3 and abs(dy) < 1e-3:
            continue
        _shift_position(wrapper["position"], dx, dy)
        reports.append({**report, "shifted": True, "shift": [round(dx, 3), round(dy, 3)], "footprint": footprint})
    return reports
