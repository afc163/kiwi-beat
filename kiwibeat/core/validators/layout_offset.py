"""Repair requested-layout offsets in a generated DSL (anchor / position mispairing).

Caller ``layer_positions`` are the layout contract: ``start_bbox=[x, y, w, h]``
is where each user image sits. The model sometimes writes a layer's position
under the wrong convention (its box's top-left while its anchor is the image
centre, the box centre under a bottom anchor, canvas coordinates inside a
translated group ...), so the layer renders far from where the caller put it.
``detect_layout_offsets`` finds those layers and the shift that repairs each
one; it never changes the DSL it is given. ``apply_proposals`` (a copy) and
``apply_proposals_in_place`` (used by the pipelines) apply the shifts
(and the natural-size fits described below).

Decisions use the exact coordinates the model wrote (keyframe witnesses),
never the sampled pose. For a bound image ``L`` with static anchor ``A``,
size ``S``, requested box ``B`` and authored position values ``k`` (the
static value or every curve start/end):

- ``O``: the parent frame's world origins over every authored ancestor state
  (each ancestor's authored positions minus its static anchor, combined over
  the chain; more than 64 combinations -> not judged), plus ``o_home``, the
  origin at the ancestors' rest pose (``_base_origin``; ``(0, 0)`` at the
  root). Every ancestor must have a static anchor, must not be a ``__rot``
  wrapper and must reach scale 1 and rotation 0 on every axis at some
  authored state, else ``L`` is not judged.
- ``L`` is *placed* when ``k - A + o == B.xy`` for some ``k`` and ``o`` in
  ``O`` (1.5 px). A placed layer is never edited: whatever else it does is
  intended motion.
- A layer that is not placed is repaired when one authored value equals its
  box under one specific wrong convention, read in the parent's home frame
  only (an off-canvas entry keyframe of a parent is no evidence), and the
  layer is the size of its box (an image fitted by ``scale`` at its natural
  size is not judged). Its whole position track is shifted (motion,
  tangents, z and timing are kept):

  ``anchor_pair_tl``      ``k + o_home == B.xy``, non-zero anchor       -> ``+A``
  ``anchor_pair_centre``  ``k + o_home == B.xy + S/2``, anchor not centred -> ``A - S/2``
  ``child_canvas``        ``k - A == B.xy``                             -> ``-o_home``
  ``child_canvas_tl``     ``k == B.xy``, non-zero anchor                -> ``A - o_home``
  ``child_canvas_centre`` ``k == B.xy + S/2``, anchor not centred       -> ``A - S/2 - o_home``
  (``child_canvas*``: parent translated by more than 20 px and the layer
  never within 20 px of the box, sampled; a parent bobbing a few px around
  its base must not drag its correct children.)
  ``axis_<x|y>_<tl|centre>``: one constant axis paired the wrong way while
  the other axis moves (falling leaves); only that axis is shifted.
  ``group_anchor_pair_tl`` / ``_centre``: two or more bound children of a
  null group, none placed or explained on its own, agree on one point for
  the group frame's top-left, and the group's position equals that point (or
  that point + the group's half size) while its anchor pairs with the other
  -> shift the group's position track; the children ride along.

  Several different shifts or boxes for one layer are ambiguous and
  declined; shifts under 4 px are ignored.

The witness itself is the proof, so three checks of an earlier observe-only
version are not made. "Never passes through its box": a layer written by its
centre under a top anchor can drop through its box on the way to a rest far
below it. Verifying each edit at the rest pose: a layer holding a tilt about
a non-centre anchor rests off its box centre even once correctly placed.
Rolling back every edit of a top-level group when one bound layer there stays
off: a lid repaired by its centre pairing stays repaired while two siblings
that the model relocated on purpose stay where they are.

Guards: the box must lie inside the canvas; a duplicate-URL layer is never
moved onto a box another layer of that URL already rests on; a child edit
needs every visible sibling to be bound (an image with a requested box or a
requested text; a user image left unbound only by its caller rotation does
not block it) and a group edit every visible descendant; a layer edit is
declined when it would drag visible unbound descendants or a placed bound
one (descendants of an edited node are not edited themselves), or when an
unexplained sibling is off its box by the same vector (the two moved
together); ``child_canvas*`` edits under one parent are all or nothing
(moving one child but not its sibling looks worse than leaving
both); an edit must leave each bound text below it within 20 px of
its requested position and no worse than before. Particle emitters are never
moved; layers with a non-zero ``layer_rotations`` entry are not judged.

Natural size (``natural_size``, a first stage before the rules above; only
with ``image_sizes``, the pixel size of each request image aligned with
``layer_urls``). The prompt lists each image's box and its pixel size; when
they differ the model sometimes writes the layer at the image's pixel size
with scale 1, and the converter draws the image at the layer's width/height
(a card written well over its box size; a highlight written at twice its
box; a decoration written slightly wider than its box, running into its
neighbour). A bound image with a single box is fitted when its width/height
differ from the box (2 px) but equal the image's size (1 px), the box and
the image have the same aspect ratio (5%), it has no children and a static
anchor; it is not sized through its scale (no authored scale matches box /
size on either axis within 0.03, and some authored scale is 1: an image
shown at 0.5 is correct as is, and one that never sits at 1 would shrink
twice); its image is used by no other layer of the DSL (a glow kept at full
size behind the main copy); the box is not a background holding at least
95% of the canvas on both axes while the layer is at least that large (bleed
for a camera pan); its parent frame is judged as above and the box lies
inside the canvas. Per axis, in the home frame, a position value reads as
``tl`` (``k - A + o_home == B.edge``), ``centre`` (the layer's middle on
the box's middle) or ``br`` (its far edge on the box's: a figure standing
on the bottom edge). The held position (``_home``) decides when it reads as
one of them, else the authored values when they read as exactly one kind
(a float that touches the top-left reading only at its peak must not move
the rest pose); otherwise the axis is ``free`` when its values move and
none reads as any kind, else ``unknown``. No axis may be unknown and one
must be aligned. The fit sets width/height to the box (and an asset
width/height the model wrote, which the converter would prefer), scales the
anchor by box / size and shifts the whole position track: an aligned axis
so the deciding value puts the fitted layer's top-left on the box edge
(keeping that edge or middle), a free axis so the layer's centre keeps its
path. The rules above then judge the fitted copy (a fitted layer is
normally placed), and the pair runs again on the repaired copy until a pass
proposes nothing (at most 3 passes): a child at its image's size that is
unreadable in its group's frame rides along with a group edit decided by
two or more siblings of their box's size, and is fitted in the repaired
frame on the next pass. Another layer of a size other than its box's that
is not fitted stays ``size_mismatch``, with the reason as ``detail``.

Geometry follows the DSL definition: transform order anchor -> scale ->
rotation -> position, a child's position is in its parent's frame. Sampled
world positions are used only for the report (``offset`` rows: error of the
longest-held pose and the minimum over visible time; ``unresolved``) and the
sampled guards (child_canvas never reaching its box, duplicate box taken,
siblings that never reach their box, bound texts).
"""
from __future__ import annotations

import copy
import math
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .text_blocks import text_fields

TOL = 1.0            # px, slack of the canvas-containment check of a requested box
WITNESS_TOL = 1.5    # px, an authored coordinate equals a box coordinate
SIZE_TOL = 2.0       # px, a layer's width/height equal its requested box's
NATURAL_TOL = 1.0    # px, a layer's width/height equal its image's pixel size
ASPECT_TOL = 0.05    # relative, the box and the image have the same aspect ratio
SCALE_FIT_TOL = 0.03  # an authored scale this close to box / size (either axis) already fits the layer to its box
COVER_RATIO = 0.95   # a box this large on both canvas axes holds a background (bleed for camera moves)
MAX_PASSES = 3       # size stage + offset rules, repeated until a pass proposes nothing
CONSENSUS_TOL = 2.5  # px, children agreeing on where their group frame must be
RIGID_TOL = 2.0      # px, two layers off their boxes by the same vector
MIN_SHIFT = 4.0      # px, smaller corrections are not worth an edit
OFFSET_MIN = 20.0    # px, a layer "reaches" its box within this distance
WORSE_TOL = 1.0      # px, a bound text may not get worse by more than this
DEDUP_TOL = 0.01     # px, authored values closer than this are one value
ORIGIN_CAP = 64      # more ancestor origin combinations than this: the layer is not judged
IDENTITY_SCALE_TOL = 0.02  # an authored scale this close to 1 is identity
IDENTITY_ROT_TOL = 0.5     # degrees, an authored rotation (every axis) this close to 0 is identity
GRID = 120           # samples over the duration
SCALE_LIMIT = 0.15   # ancestor rest scale within 1 +- this to use its frame (o_home)
ROT_LIMIT = 10.0     # degrees, ancestor rest rotation (o_home)
VISIBLE = 0.05       # opacity above which a layer counts as visible

NATURAL_SIZE = "natural_size"  # rule of a size fit proposal

Box = Sequence[float]
Point = Tuple[float, float]


# ------------------------------------------------------------------ evaluation

def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _bezier(x1: float, y1: float, x2: float, y2: float, x: float) -> float:
    if (x1, y1, x2, y2) == (0, 0, 1, 1):
        return x
    lo, hi = 0.0, 1.0
    for _ in range(30):
        m = (lo + hi) / 2
        bx = 3 * (1 - m) ** 2 * m * x1 + 3 * (1 - m) * m * m * x2 + m ** 3
        if bx < x:
            lo = m
        else:
            hi = m
    m = (lo + hi) / 2
    return 3 * (1 - m) ** 2 * m * y1 + 3 * (1 - m) * m * m * y2 + m ** 3


def _vec(v: Any, default: List[float]) -> List[float]:
    if _num(v):
        return [float(v)]
    if isinstance(v, list) and v and all(_num(x) for x in v):
        return [float(x) for x in v]
    return list(default)


def _at(prop: Any, t: float, default: List[float]) -> List[float]:
    """Property value at time ``t`` (the curve's eased value; tangents ignored)."""
    if not isinstance(prop, dict):
        return list(default)
    if not prop.get("a"):
        return _vec(prop.get("value"), default)
    curves = [c for c in prop.get("animation") or []
              if isinstance(c, dict) and isinstance(c.get("t"), list) and len(c["t"]) == 2]
    curves.sort(key=lambda c: c["t"][0])
    if not curves:
        return list(default)
    prev = _vec(curves[0].get("start"), default)
    for c in curves:
        t0, t1 = float(c["t"][0]), float(c["t"][1])
        start, end = _vec(c.get("start"), default), _vec(c.get("end"), default)
        if t < t0:
            return prev
        if t <= t1:
            k = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
            e = c.get("easing")
            if isinstance(e, list) and len(e) == 4 and all(_num(x) for x in e):
                k = _bezier(*[float(x) for x in e], k)
            return [a + (b - a) * k for a, b in zip(start, end)]
        prev = end
    return prev


def _z(r: List[float]) -> float:
    return r[2] if len(r) > 2 else r[0]


def _xy(v: List[float]) -> Tuple[float, float]:
    return (v[0], v[1] if len(v) > 1 else v[0])


def _opacity(node: dict, t: float) -> float:
    o = _at(node.get("opacity"), t, [1.0])[0]
    tr = node.get("time_range")
    if isinstance(tr, list) and len(tr) == 2 and all(_num(x) for x in tr):
        if not (tr[0] - 1e-6 <= t <= tr[1] + 1e-6):
            return 0.0
    return o


def _world(chain: Sequence[dict], t: float, pt: Tuple[float, float]) -> Tuple[float, float, float]:
    """World point of a leaf-local point and the chain's opacity; chain is leaf -> root."""
    x, y = pt
    op = 1.0
    for n in chain:
        p = _at(n.get("position"), t, [0, 0, 0])
        a = _at(n.get("anchor"), t, [0, 0, 0])
        s = _at(n.get("scale"), t, [1, 1, 1])
        r = _at(n.get("rotation"), t, [0, 0, 0])
        op *= _opacity(n, t)
        sx, sy = _xy(s)
        ax, ay = _xy(a)
        x, y = (x - ax) * sx, (y - ay) * sy
        ang = math.radians(_z(r))
        c, sn = math.cos(ang), math.sin(ang)
        px, py = _xy(p)
        x, y = px + c * x - sn * y, py + sn * x + c * y
    return x, y, op


def _grid(dur: float) -> List[float]:
    return [dur * i / GRID for i in range(GRID)] + [max(0.0, dur - 1e-6)]


def _samples(chain: Sequence[dict], dur: float, pt: Tuple[float, float]):
    samples = [(t, *_world(chain, t, pt)) for t in _grid(dur)]
    return [s for s in samples if s[3] > VISIBLE] or samples


def _rest_point(samples) -> Tuple[float, float]:
    """World point of the longest-held pose (3 px clusters) among visible samples."""
    best, best_n = samples[0], -1
    for s in samples:
        n = sum(1 for q in samples if abs(q[1] - s[1]) <= 3 and abs(q[2] - s[2]) <= 3)
        if n > best_n:
            best, best_n = s, n
    members = [q for q in samples if abs(q[1] - best[1]) <= 3 and abs(q[2] - best[2]) <= 3]
    mid = members[len(members) // 2]
    return mid[1], mid[2]


def _errors(chain: Sequence[dict], dur: float, pt: Tuple[float, float],
            target: Tuple[float, float]) -> Tuple[float, float]:
    """(rest error, min error over visible time) of a local point against a target."""
    samples = _samples(chain, dur, pt)
    rx, ry = _rest_point(samples)
    rest = math.hypot(rx - target[0], ry - target[1])
    mn = min(math.hypot(s[1] - target[0], s[2] - target[1]) for s in samples)
    return rest, mn


# ---------------------------------------------------------------- property homes

def _home_key(prop_name: str, v: List[float]) -> Tuple[Tuple[float, ...], float]:
    if prop_name == "rotation":
        return (_z(v),), 0.5
    if prop_name == "scale":
        return _xy(v), 0.01
    return _xy(v), 1.0


def _authored(prop: Any) -> List[List[float]]:
    if not isinstance(prop, dict):
        return []
    if prop.get("a"):
        out = []
        for c in prop.get("animation") or []:
            if isinstance(c, dict):
                for key in ("start", "end"):
                    if isinstance(c.get(key), list) and c[key] and all(_num(x) for x in c[key]):
                        out.append([float(x) for x in c[key]])
        return out
    v = prop.get("value")
    return [_vec(v, [0.0])] if (_num(v) or isinstance(v, list)) else []


def _home(prop_name: str, prop: Any, node: dict, dur: float, default: List[float]) -> List[float]:
    """Longest-held value of a node's own track while it exists.

    Compared on the components that matter (position x/y, scale x/y with a
    ratio tolerance, rotation Z), so a pop-in (scale 0 -> 1) or spin-in group
    resolves to the pose it then holds, and a group that turns to 90 degrees
    and stays there resolves to 90 degrees. Snapped to the authored keyframe
    the held pose came from.
    """
    if not isinstance(prop, dict) or not prop.get("a"):
        return _at(prop, 0, default)
    tr = node.get("time_range")
    lo, hi = (tr if isinstance(tr, list) and len(tr) == 2 and all(_num(x) for x in tr) else (0, dur))
    ts = [t for t in _grid(dur) if lo - 1e-6 <= t <= hi + 1e-6] or _grid(dur)
    vals = [_at(prop, t, default) for t in ts]
    keys = [_home_key(prop_name, v) for v in vals]

    def close(a, b, tol):
        return all(abs(x - y) <= tol for x, y in zip(a, b))

    best_i, best_n = 0, -1
    for i, (k, tol) in enumerate(keys):
        n = sum(1 for q, _ in keys if close(q, k, tol))
        if n > best_n:
            best_i, best_n = i, n
    best = vals[best_i]
    bk, tol = keys[best_i]
    near = [v for v in _authored(prop) if close(_home_key(prop_name, v)[0], bk, 1.5 * tol)]
    if near:
        return min(near, key=lambda v: sum((x - y) ** 2 for x, y in zip(_home_key(prop_name, v)[0], bk)))
    return best


def _static_anchor(node: dict) -> Optional[List[float]]:
    a = node.get("anchor")
    if not isinstance(a, dict) or a.get("a") is not False:
        return None
    v = a.get("value")
    if not (isinstance(v, list) and len(v) >= 2 and all(_num(x) for x in v[:2])):
        return None
    return [float(x) for x in v]


def _base_origin(ancestors: Sequence[dict], dur: float) -> Optional[Tuple[float, float]]:
    """Sum of (rest position - anchor) over ancestors, or None when the frame is
    not a near-translation at rest (animated anchor, rotation wrapper, real
    scale or tilt)."""
    ox = oy = 0.0
    for g in ancestors:
        if str(g.get("id", "")).endswith("__rot"):
            return None
        a = _static_anchor(g)
        if a is None:
            return None
        s = _home("scale", g.get("scale"), g, dur, [1, 1, 1])
        r = _home("rotation", g.get("rotation"), g, dur, [0, 0, 0])
        sx, sy = _xy(s)
        if abs(sx - 1) > SCALE_LIMIT or abs(sy - 1) > SCALE_LIMIT or abs(_z(r)) > ROT_LIMIT:
            return None
        p = _home("position", g.get("position"), g, dur, [0, 0, 0])
        px, py = _xy(p)
        ox += px - a[0]
        oy += py - a[1]
    return ox, oy


# ------------------------------------------------------------------ tree model

class _Tree:
    def __init__(self, dsl: dict):
        self.nodes: Dict[str, dict] = {}
        self.parent: Dict[str, str] = {}
        self.order: List[str] = []
        self._visit(dsl.get("layers"), None)
        self.kids: Dict[str, List[str]] = defaultdict(list)
        for c, p in self.parent.items():
            self.kids[p].append(c)

    def _visit(self, items: Any, par: Optional[str]) -> None:
        for n in items or []:
            if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"]:
                continue
            nid = n["id"]
            if nid not in self.nodes:
                self.nodes[nid] = n
                self.order.append(nid)
            if isinstance(n.get("parent"), str) and n["parent"]:
                self.parent[nid] = n["parent"]
            elif par is not None:
                self.parent.setdefault(nid, par)
            self._visit(n.get("children"), nid)

    def chain(self, nid: str) -> List[dict]:
        out, cur, seen = [], nid, set()
        while cur and cur in self.nodes and cur not in seen:
            seen.add(cur)
            out.append(self.nodes[cur])
            cur = self.parent.get(cur)
        return out

    def top(self, nid: str) -> str:
        return self.chain(nid)[-1]["id"]

    def descendants(self, nid: str) -> List[str]:
        out, stack = [], list(self.kids.get(nid, []))
        while stack:
            c = stack.pop()
            out.append(c)
            stack += self.kids.get(c, [])
        return out


def _user_url(node: dict) -> Optional[str]:
    asset = node.get("asset")
    if node.get("type") == "layer" and isinstance(asset, dict) and asset.get("source") == "user":
        url = asset.get("url")
        return url if isinstance(url, str) else None
    return None


def _box(raw: Any) -> Optional[List[float]]:
    if isinstance(raw, (list, tuple)) and len(raw) == 4 and all(_num(v) for v in raw) and raw[2] > 0 and raw[3] > 0:
        return [float(v) for v in raw]
    return None


def _inside(box: Box, canvas: Tuple[float, float]) -> bool:
    w, h = canvas
    return box[0] >= -TOL and box[1] >= -TOL and box[0] + box[2] <= w + TOL and box[1] + box[3] <= h + TOL


def _near(p: Sequence[float], q: Sequence[float], tol: float = TOL) -> bool:
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def _centre(box: Box) -> Tuple[float, float]:
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _shift_track(prop: dict, dx: float, dy: float) -> None:
    vecs: List[list] = []
    if prop.get("a"):
        for c in prop.get("animation") or []:
            if isinstance(c, dict):
                vecs += [c.get("start"), c.get("end")]
    else:
        vecs.append(prop.get("value"))
    seen = set()
    for v in vecs:
        if not isinstance(v, list) or len(v) < 2 or id(v) in seen:
            continue
        seen.add(id(v))
        v[0] = v[0] + dx
        v[1] = v[1] + dy


# ---------------------------------------------------------------- the detector

class _Model:
    """Bindings and per-target errors of one DSL state."""

    def __init__(self, dsl: dict, binds_by_url: Dict[str, List[Tuple[int, List[float]]]],
                 text_specs: Sequence[dict], dur: float):
        self.dsl = dsl
        self.tree = _Tree(dsl)
        self.dur = dur
        self.binds: Dict[str, List[Tuple[int, List[float]]]] = {}
        for nid in self.tree.order:
            url = _user_url(self.tree.nodes[nid])
            if url in binds_by_url:
                self.binds[nid] = binds_by_url[url]
        self.texts: Dict[str, dict] = {}
        texts = [nid for nid in self.tree.order if self.tree.nodes[nid].get("type") == "text"]
        for spec in text_specs:
            hit = [nid for nid in texts if nid == spec.get("id")] or [
                nid for nid in texts if text_fields(self.tree.nodes[nid]).get("content") == spec.get("content")]
            if len(hit) == 1 and hit[0] not in self.texts:
                self.texts[hit[0]] = spec
        self._cache: Dict[Tuple[str, int], Tuple[float, float]] = {}

    # error of an image layer against one of its candidate boxes
    def image_error(self, nid: str, box: Box) -> Tuple[float, float]:
        key = (nid, id(box))
        if key not in self._cache:
            n = self.tree.nodes[nid]
            w, h = n.get("width", 0), n.get("height", 0)
            pt = (float(w) / 2 if _num(w) else 0.0, float(h) / 2 if _num(h) else 0.0)
            self._cache[key] = _errors(self.tree.chain(nid), self.dur, pt, _centre(box))
        return self._cache[key]

    def text_error(self, nid: str) -> Tuple[float, float]:
        key = (nid, -1)
        if key not in self._cache:
            spec = self.texts[nid]
            target = (float(spec["position"][0]), float(spec["position"][1]))
            self._cache[key] = _errors(self.tree.chain(nid), self.dur, (0.0, 0.0), target)
        return self._cache[key]

    def best_error(self, nid: str) -> Tuple[float, float]:
        """(rest, min) against the candidate box with the smallest rest error."""
        if nid in self.texts:
            return self.text_error(nid)
        return min(self.image_error(nid, box) for _, box in self.binds[nid])

    def targets(self, ids: Iterable[str]) -> List[str]:
        return [nid for nid in ids if nid in self.binds or nid in self.texts]

    def unbound_visible(self, ids: Iterable[str]) -> List[str]:
        """Rendered layers among ``ids`` with no requested position to judge them by."""
        out = []
        for nid in ids:
            n = self.tree.nodes[nid]
            if n.get("type") in ("null", None) or nid in self.binds or nid in self.texts:
                continue
            out.append(nid)
        return out


# ------------------------------------------------------------- authored geometry

def _unique(points: Iterable[Point], tol: float = DEDUP_TOL) -> List[Point]:
    """``points`` without near-duplicates, first occurrences in order."""
    out: List[Point] = []
    for p in points:
        if not any(_near(p, q, tol) for q in out):
            out.append(p)
    return out


def _size(node: dict) -> Point:
    w, h = node.get("width"), node.get("height")
    return (float(w) if _num(w) else 0.0, float(h) if _num(h) else 0.0)


def _key_positions(node: dict) -> List[Point]:
    """Every x/y the model wrote for ``node``'s position (static value or curve ends)."""
    return _unique((v[0], v[1]) for v in _authored(node.get("position")) if len(v) >= 2)


def _identity_capable(node: dict) -> bool:
    """Scale 1 and rotation 0 (X, Y and Z of a 3-component rotation) are among
    ``node``'s authored states, a missing property counting as identity: its
    frame is a plain translation at least at some moment."""
    scales = _authored(node.get("scale")) or [[1.0, 1.0, 1.0]]
    rotations = _authored(node.get("rotation")) or [[0.0, 0.0, 0.0]]

    def flat(r: List[float]) -> bool:
        return abs(_z(r)) <= IDENTITY_ROT_TOL and (
            len(r) < 3 or (abs(r[0]) <= IDENTITY_ROT_TOL and abs(r[1]) <= IDENTITY_ROT_TOL))
    return (any(abs(_xy(s)[0] - 1) <= IDENTITY_SCALE_TOL and abs(_xy(s)[1] - 1) <= IDENTITY_SCALE_TOL
                for s in scales)
            and any(flat(r) for r in rotations))


def _frame_origins(ancestors: Sequence[dict]) -> Optional[List[Point]]:
    """World origins of a parent frame over its ancestors' authored states.

    Each ancestor contributes its authored positions minus its static anchor;
    the values are summed over the chain (all combinations). ``[(0, 0)]`` for
    a root layer. None when an ancestor is a ``__rot`` wrapper, has no static
    anchor or is never at identity scale and rotation, or when there are more
    than ``ORIGIN_CAP`` combinations (never truncated: a partial list would
    make "placed" depend on keyframe order).
    """
    origins: List[Point] = [(0.0, 0.0)]
    for g in ancestors:
        if str(g.get("id", "")).endswith("__rot"):
            return None
        anchor = _static_anchor(g)
        if anchor is None or not _identity_capable(g):
            return None
        keys = _key_positions(g) or [(0.0, 0.0)]
        merged: List[Point] = []
        for o in origins:
            for k in keys:
                p = (o[0] + k[0] - anchor[0], o[1] + k[1] - anchor[1])
                if not any(_near(p, q, DEDUP_TOL) for q in merged):
                    merged.append(p)
                    if len(merged) > ORIGIN_CAP:
                        return None
        origins = merged
    return origins


def _home_origin(ancestors: Sequence[dict], dur: float) -> Optional[Point]:
    """Parent frame origin at the ancestors' rest pose (``_base_origin``):
    ``(0, 0)`` for a root layer, None when an ancestor is never at identity or
    its rest pose is not a near-translation. The only frame a mispairing
    witness is read in (an off-canvas entry keyframe of the parent is no
    evidence)."""
    if not ancestors:
        return (0.0, 0.0)
    if any(not _identity_capable(g) for g in ancestors):
        return None
    return _base_origin(ancestors, dur)


@dataclass
class _Bound:
    """Authored geometry of one bound image layer: what the rules compare."""
    anchor: Point
    size: Point
    keys: List[Point]                    # authored position x/y values
    origins: List[Point]                 # parent frame origins: every authored ancestor state + home
    home_origin: Optional[Point]         # parent frame origin at the ancestors' rest pose
    cands: List[Tuple[int, List[float]]]  # (layer_urls index, requested box)

    def fits(self, box: Box) -> bool:
        """The layer is the size of the requested box (the layout basis is the unit pose)."""
        return abs(self.size[0] - box[2]) <= SIZE_TOL and abs(self.size[1] - box[3]) <= SIZE_TOL

    def placed(self) -> bool:
        """Some authored position, paired with the anchor and some parent frame, lands on a box."""
        ax, ay = self.anchor
        return any(_near((k[0] - ax + o[0], k[1] - ay + o[1]), (box[0], box[1]), WITNESS_TOL)
                   for _, box in self.cands for k in self.keys for o in self.origins)

    def displacements(self) -> List[Point]:
        """Offsets of the unit-pose top-left from the (single) box at each authored
        value, in the home frame; empty without a home frame or with several boxes."""
        if self.home_origin is None or len(self.cands) != 1:
            return []
        box = self.cands[0][1]
        (ax, ay), (hx, hy) = self.anchor, self.home_origin
        return [(k[0] - ax + hx - box[0], k[1] - ay + hy - box[1]) for k in self.keys]


@dataclass
class _Witness:
    """One wrong convention that explains a layer's authored position, and its repair."""
    idx: Optional[int]  # layer_urls index of the box (None for a group)
    rule: str
    dx: float
    dy: float


def _layer_witnesses(geo: _Bound, never_reaches: Callable[[Box], bool]) -> List[_Witness]:
    """Mispairing witnesses of one layer, read in its parent's home frame.

    Only boxes the layer's size fits count. ``child_canvas*`` also need a
    parent translated by more than 20 px and a layer that never comes within
    20 px of that box (``never_reaches``, sampled): a parent bobbing a few px
    around its base leaves its correct children "not placed" at its two
    extreme keyframes, and must not move them. The one-axis rule is tried
    when nothing else explains the layer.
    """
    home = geo.home_origin
    if home is None:
        return []
    (ax, ay), (w, h), (hx, hy) = geo.anchor, geo.size, home
    anchor_nonzero = math.hypot(ax, ay) > WITNESS_TOL
    anchor_centred = _near(geo.anchor, (w / 2, h / 2), WITNESS_TOL)
    far_parent = math.hypot(hx, hy) > OFFSET_MIN
    hits: List[_Witness] = []
    for idx, box in geo.cands:
        if not geo.fits(box):
            continue
        top_left = (box[0], box[1])
        centre = (box[0] + w / 2, box[1] + h / 2)
        canvas_rules = far_parent and never_reaches(box)
        for k in geo.keys:
            ko = (k[0] + hx, k[1] + hy)
            if anchor_nonzero and _near(ko, top_left, WITNESS_TOL):
                hits.append(_Witness(idx, "anchor_pair_tl", ax, ay))
            if not anchor_centred and _near(ko, centre, WITNESS_TOL):
                hits.append(_Witness(idx, "anchor_pair_centre", ax - w / 2, ay - h / 2))
            if canvas_rules:
                if _near((k[0] - ax, k[1] - ay), top_left, WITNESS_TOL):
                    hits.append(_Witness(idx, "child_canvas", -hx, -hy))
                if anchor_nonzero and _near(k, top_left, WITNESS_TOL):
                    hits.append(_Witness(idx, "child_canvas_tl", ax - hx, ay - hy))
                if not anchor_centred and _near(k, centre, WITNESS_TOL):
                    hits.append(_Witness(idx, "child_canvas_centre", ax - w / 2 - hx, ay - h / 2 - hy))
    if not hits:
        axis = _axis_witness(geo)
        if axis is not None:
            hits.append(axis)
    return hits


def _axis_witness(geo: _Bound) -> Optional[_Witness]:
    """One-axis rule for a layer with a single box it fits (falling leaves).

    An axis whose authored values are all equal is ``placed`` when some parent
    frame puts it on the box edge, else ``tl`` / ``centre`` when the home frame
    reads it as the box edge / middle under the other anchor convention, else
    ``unknown``; an axis whose values differ is ``free``. Fires when one axis
    is ``tl``/``centre``, none is ``unknown`` and one is ``free``; only the
    mispaired axis is shifted.
    """
    if len(geo.cands) != 1 or geo.home_origin is None:
        return None
    idx, box = geo.cands[0]
    if not geo.fits(box):
        return None
    anchor, size, home = geo.anchor, geo.size, geo.home_origin
    states: List[Tuple[str, float]] = []
    for ax in (0, 1):
        values = [k[ax] for k in geo.keys]
        if max(values) - min(values) > WITNESS_TOL:
            states.append(("free", 0.0))
            continue
        v, edge, middle = values[0], box[ax], box[ax] + size[ax] / 2
        if any(abs(v - anchor[ax] + o[ax] - edge) <= WITNESS_TOL for o in geo.origins):
            states.append(("placed", 0.0))
        elif abs(anchor[ax]) > WITNESS_TOL and abs(v + home[ax] - edge) <= WITNESS_TOL:
            states.append(("tl", anchor[ax]))
        elif abs(anchor[ax] - size[ax] / 2) > WITNESS_TOL and abs(v + home[ax] - middle) <= WITNESS_TOL:
            states.append(("centre", anchor[ax] - size[ax] / 2))
        else:
            states.append(("unknown", 0.0))
    kinds = {kind for kind, _ in states}
    fixed = [(ax, kind, shift) for ax, (kind, shift) in enumerate(states) if kind in ("tl", "centre")]
    if not fixed or "unknown" in kinds or "free" not in kinds:
        return None
    delta = [0.0, 0.0]
    for ax, _, shift in fixed:
        delta[ax] = shift
    rule = "axis_" + "_".join(("x" if ax == 0 else "y") + "_" + kind for ax, kind, _ in fixed)
    return _Witness(idx, rule, delta[0], delta[1])


def _group_witness(group: dict, anchor: Sequence[float], kids: Sequence[_Bound],
                   up_origins: Sequence[Point], up_home: Point) -> Optional[_Witness]:
    """Group rule: the children agree on one point for the group frame's
    top-left, and the group's authored position pairs with that point the
    wrong way (``tl``) or with its centre (``centre``).

    Each child implies ``box.xy - (k - anchor)`` for each of its authored
    values ``k``; the points every child implies (2.5 px), clustered, must be
    exactly one. None when some authored group position under some ancestor
    origin already puts the frame there (the children moved on purpose),
    when nothing explains the group in its parent's home frame, when the
    explanations disagree or when the shift is under ``MIN_SHIFT``.
    """
    implied = [_unique((g.cands[0][1][0] - (k[0] - g.anchor[0]), g.cands[0][1][1] - (k[1] - g.anchor[1]))
                       for k in g.keys) for g in kids]
    agreed = _unique((p for p in implied[0]
                      if all(any(_near(p, q, CONSENSUS_TOL) for q in other) for other in implied[1:])),
                     tol=CONSENSUS_TOL)
    if len(agreed) != 1:
        return None
    frame = agreed[0]
    gw, gh = _size(group)
    gx, gy = anchor[0], anchor[1]
    keys = _key_positions(group) or [(0.0, 0.0)]
    if any(_near((k[0] + o[0] - gx, k[1] + o[1] - gy), frame, CONSENSUS_TOL)
           for k in keys for o in list(up_origins) + [up_home]):
        return None
    found: List[_Witness] = []
    for k in keys:
        ko = (k[0] + up_home[0], k[1] + up_home[1])
        if math.hypot(gx, gy) > WITNESS_TOL and _near(ko, frame, CONSENSUS_TOL):
            found.append(_Witness(None, "group_anchor_pair_tl", gx, gy))
        if (not _near((gx, gy), (gw / 2, gh / 2), WITNESS_TOL)
                and _near(ko, (frame[0] + gw / 2, frame[1] + gh / 2), CONSENSUS_TOL)):
            found.append(_Witness(None, "group_anchor_pair_centre", gx - gw / 2, gy - gh / 2))
    shifts = _unique(((f.dx, f.dy) for f in found), tol=WITNESS_TOL)
    if len(shifts) != 1 or math.hypot(*shifts[0]) < MIN_SHIFT:
        return None
    return _Witness(None, found[0].rule, shifts[0][0], shifts[0][1])


def _shifted_model(model: _Model, node_id: str, dx: float, dy: float) -> _Model:
    """``model`` on a copy of its DSL with ``node_id``'s position track shifted."""
    trial = _Model(copy.deepcopy(model.dsl), {}, [], model.dur)
    trial.binds, trial.texts = model.binds, model.texts
    _shift_track(trial.tree.nodes[node_id]["position"], dx, dy)
    return trial


def _delta(dx: float, dy: float) -> List[float]:
    return [round(dx, 2) + 0.0, round(dy, 2) + 0.0]  # + 0.0: no "-0.0" in logs


# ------------------------------------------------------------------ natural size

def _tidy(v: float) -> Any:
    """``v`` rounded to 3 decimals, an int when whole (pixel sizes as the model writes them)."""
    v = round(float(v), 3) + 0.0
    return int(v) if v.is_integer() else v


def _natural_sizes(layer_urls: Sequence[str], image_sizes: Sequence[Any]) -> Dict[str, Point]:
    """Pixel size of each request image by URL (entries aligned with ``layer_urls``; unknown ones left out)."""
    out: Dict[str, Point] = {}
    for url, raw in zip(layer_urls, image_sizes):
        if (isinstance(raw, (list, tuple)) and len(raw) >= 2 and all(_num(v) for v in raw[:2])
                and raw[0] > 0 and raw[1] > 0):
            out.setdefault(url, (float(raw[0]), float(raw[1])))
    return out


def _natural_fit(node: dict, *, has_children: bool, shared_url: bool, ancestors: Sequence[dict], box: Box,
                 natural: Optional[Point], canvas: Point, dur: float) -> Any:
    """``(new anchor, delta)`` fitting a layer written at its image's pixel
    size to its box, or the reason (``detail``) it is not fitted.

    Per axis in the parent's home frame a position value reads as ``tl``
    (the layer's top/left edge on the box edge), ``centre`` (its middle on
    the box's middle) or ``br`` (its bottom/right edge on the box's: a figure
    standing on the bottom edge). The held position decides when it reads as
    one of them; else the authored values when they read as exactly one kind
    (its first value); several kinds and no held one: ``unknown``. That value
    is shifted so the fitted layer's top-left lands on the box edge (all three
    kinds keep their edge or middle). No kind at all: ``free`` when the
    values move (the shift keeps the layer's centre path), else ``unknown``.
    """
    size = _size(node)
    if natural is None:
        return "no_image_size"
    if abs(size[0] - natural[0]) > NATURAL_TOL or abs(size[1] - natural[1]) > NATURAL_TOL:
        return "not_natural_size"
    if min(size) <= 0 or abs((box[2] / box[3]) / (size[0] / size[1]) - 1) > ASPECT_TOL:
        return "aspect_differs"
    if has_children:
        return "has_children"
    ratio = (box[2] / size[0], box[3] / size[1])
    scales = [_xy(s) for s in _authored(node.get("scale")) or [[1.0, 1.0, 1.0]]]
    # Sized through its scale: some value matches box / size on either axis,
    # or it never sits at scale 1 (fitting width/height too would shrink it twice).
    if (any(abs(sx - ratio[0]) <= SCALE_FIT_TOL or abs(sy - ratio[1]) <= SCALE_FIT_TOL for sx, sy in scales)
            or not any(abs(sx - 1) <= IDENTITY_SCALE_TOL and abs(sy - 1) <= IDENTITY_SCALE_TOL for sx, sy in scales)):
        return "fitted_by_scale"
    if shared_url:  # a second copy (a glow kept at full size) or two layers sharing one image
        return "url_used_twice"
    if (box[2] >= canvas[0] * COVER_RATIO and box[3] >= canvas[1] * COVER_RATIO
            and size[0] >= box[2] and size[1] >= box[3]):
        return "covers_canvas"  # a background kept larger than the canvas so it can pan
    if not _inside(box, canvas):
        return "box_outside_canvas"
    anchor = _static_anchor(node)
    if anchor is None:
        return "anchor_not_static"
    if _frame_origins(ancestors) is None:
        return "parent_frame"
    home = _home_origin(ancestors, dur)
    if home is None:
        return "parent_frame"
    keys = _key_positions(node) if isinstance(node.get("position"), dict) else []
    if not keys:
        return "no_position"
    new_anchor = (anchor[0] * ratio[0], anchor[1] * ratio[1])
    held = _xy(_home("position", node.get("position"), node, dur, [0, 0, 0]))
    delta = [0.0, 0.0]
    align: List[str] = []
    for ax in (0, 1):
        edge, span, old = box[ax], box[2 + ax], size[ax]

        def kind(v: float) -> Optional[str]:
            e = v - anchor[ax] + home[ax]  # the unit-pose edge in the home frame
            if abs(e - edge) <= WITNESS_TOL:
                return "tl"
            if abs(e + old / 2 - (edge + span / 2)) <= WITNESS_TOL:
                return "centre"
            if abs(e + old - (edge + span)) <= WITNESS_TOL:
                return "br"
            return None

        kinds = [(kind(k[ax]), k[ax]) for k in keys]
        found = sorted({kd for kd, _ in kinds if kd})
        held_kind = kind(held[ax])
        chosen = held_kind or (found[0] if len(found) == 1 else None)
        if chosen:
            ref = held[ax] if held_kind else next(v for kd, v in kinds if kd == chosen)
            delta[ax] = edge - home[ax] + new_anchor[ax] - ref
            align.append(chosen)
        elif found:  # several readings, none of them held
            align.append("unknown")
        elif max(k[ax] for k in keys) - min(k[ax] for k in keys) > WITNESS_TOL:
            delta[ax] = new_anchor[ax] - anchor[ax] + (old - span) / 2
            align.append("free")
        else:
            align.append("unknown")
    if "unknown" in align or not {"tl", "centre", "br"} & set(align):
        return "placement_unexplained"
    return new_anchor, delta


def _fit_natural_sizes(model: _Model, canvas: Point, natural: Dict[str, Point],
                       deadline: float) -> Tuple[List[Dict[str, Any]], Dict[str, str], bool]:
    """``natural_size`` proposals of one DSL state, the ``detail`` of every
    other single-box image whose size is not its box's, and whether the time
    budget ran out."""
    tree = model.tree
    uses = Counter(_user_url(tree.nodes[nid]) for nid in tree.order)
    proposals: List[Dict[str, Any]] = []
    details: Dict[str, str] = {}
    for nid in tree.order:
        cands = model.binds.get(nid)
        if not cands or len(cands) != 1:
            continue
        if time.monotonic() > deadline:
            return proposals, details, True
        idx, box = cands[0]
        node = tree.nodes[nid]
        size = _size(node)
        if abs(size[0] - box[2]) <= SIZE_TOL and abs(size[1] - box[3]) <= SIZE_TOL:
            continue
        url = _user_url(node) or ""
        fit = _natural_fit(node, has_children=bool(tree.kids.get(nid)), shared_url=uses[url] != 1,
                           ancestors=tree.chain(nid)[1:], box=box, natural=natural.get(url),
                           canvas=canvas, dur=model.dur)
        if isinstance(fit, str):
            details[nid] = fit
            continue
        anchor, delta = fit
        proposals.append({"layer": nid, "rule": NATURAL_SIZE, "idx": idx,
                          "size_from": [_tidy(size[0]), _tidy(size[1])],
                          "size": [_tidy(box[2]), _tidy(box[3])],
                          "anchor": [_tidy(anchor[0]), _tidy(anchor[1])],
                          "delta": _delta(delta[0], delta[1]), "fixes": [nid]})
    return proposals, details, False


def _fit_node(node: dict, proposal: Dict[str, Any]) -> None:
    """Size and anchor of a ``natural_size`` proposal (the position shift is the caller's)."""
    width, height = proposal["size"]
    node["width"], node["height"] = width, height
    anchor = node["anchor"]["value"]
    anchor[0], anchor[1] = proposal["anchor"][0], proposal["anchor"][1]
    asset = node.get("asset")
    if isinstance(asset, dict):
        # The converter draws an image at the asset's width/height when the
        # model wrote them, else at the layer's: keep the two the same.
        for key, value in (("width", width), ("height", height)):
            if _num(asset.get(key)) and asset[key] > 0:
                asset[key] = value


# ------------------------------------------------------------------ the planner

# Outcomes of a bound image that leave its siblings' child_canvas edits standing.
_SETTLED = frozenset({"placed", "repair", "repair_via_group", "small_shift"})


@dataclass
class _Planner:
    """Decides the repair of one DSL state against its requested boxes.

    Every bound image is classified first (placed / witnessed / unexplained),
    then the group rule runs, then the per-layer rules (parents before
    children: descendants of an edited layer or group ride along and are
    not edited themselves).
    """
    model: _Model
    canvas: Point
    deadline: float
    rotated_ids: frozenset  # user images left unbound only because of a caller rotation
    size_details: Dict[str, str] = field(default_factory=dict)  # why the size stage did not fit a layer
    geometry: Dict[str, _Bound] = field(default_factory=dict)
    status: Dict[str, Tuple[str, List[_Witness]]] = field(default_factory=dict)
    outcome: Dict[str, str] = field(default_factory=dict)
    proposals: List[Dict[str, Any]] = field(default_factory=list)
    declined: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, Any]] = field(default_factory=list)
    timed_out: bool = False

    def run(self) -> None:
        self._measure()
        if not self._classify():
            return
        done = self._group_rule()
        self._layer_rules(done)

    def _expired(self) -> bool:
        if not self.timed_out and time.monotonic() > self.deadline:
            self.timed_out = True
        return self.timed_out

    def _skip(self, nid: str, reason: str, *, outcome: str = "skipped", **extra: Any) -> None:
        self.outcome[nid] = outcome
        self.skipped.append({"layer": nid, "reason": reason, **extra})

    def _decline(self, nid: str, rule: str, reason: str, **extra: Any) -> None:
        self.outcome[nid] = "declined"
        self.declined.append({"layer": nid, "rule": rule, "reason": reason, **extra})

    def _unbound(self, ids: Iterable[str], *, allow_rotated: bool = False) -> List[str]:
        """Visible layers with no requested position; with ``allow_rotated`` a
        user image excluded only by its caller rotation does not count (a
        layer edit does not move it)."""
        return [c for c in self.model.unbound_visible(ids) if not (allow_rotated and c in self.rotated_ids)]

    def _measure(self) -> None:
        """Authored geometry of every bound image the rules can judge."""
        tree, dur = self.model.tree, self.model.dur
        for nid in tree.order:
            if nid not in self.model.binds:
                continue
            node = tree.nodes[nid]
            anchor = _static_anchor(node)
            if anchor is None:
                self._skip(nid, "anchor_not_static")
                continue
            ancestors = tree.chain(nid)[1:]
            origins = _frame_origins(ancestors)
            if origins is None:
                self._skip(nid, "parent_frame")
                continue
            keys = _key_positions(node) if isinstance(node.get("position"), dict) else []
            if not keys:
                self._skip(nid, "no_position")
                continue
            home = _home_origin(ancestors, dur)
            self.geometry[nid] = _Bound(
                anchor=(anchor[0], anchor[1]), size=_size(node), keys=keys,
                origins=origins + ([home] if home is not None else []), home_origin=home,
                cands=self.model.binds[nid],
            )

    def _classify(self) -> bool:
        """placed / witnessed (with its witnesses) / unexplained; False when out of time."""
        for nid, geo in self.geometry.items():
            if self._expired():
                return False
            if geo.placed():
                self.status[nid] = ("placed", [])
                continue
            hits = _layer_witnesses(geo, lambda box, nid=nid: self.model.image_error(nid, box)[1] > OFFSET_MIN)
            self.status[nid] = ("witnessed", hits) if hits else ("unexplained", [])
        return True

    def _group_rule(self) -> set:
        """Group anchor pairing; returns the children it repairs.

        Needs two or more bound direct children of their box's size, none
        placed or explained on its own: with one child whose anchor equals the
        group's, "child written by its top-left" and "group written by its
        top-left" are the same point, and moving the group would break its
        scale/rotation pivot. A child at its image's pixel size that the size
        stage could not read in this frame (``placement_unexplained``) rides
        along: the size stage judges it in the repaired frame on the next pass.
        """
        model, tree = self.model, self.model.tree
        done: set = set()
        for gid in tree.order:
            if self._expired():
                break
            group = tree.nodes[gid]
            if group.get("type") != "null" or gid.endswith("__rot") or not isinstance(group.get("position"), dict):
                continue
            desc = tree.descendants(gid)
            kids = [c for c in tree.kids.get(gid, []) if c in self.geometry]
            bound = [c for c in desc if c in model.binds]
            if len(kids) < 2 or set(bound) != set(kids) or any(len(self.geometry[c].cands) != 1 for c in kids):
                continue
            if any(self.status[c][0] != "unexplained" or c in done for c in kids):
                continue
            judged = [c for c in kids if self.geometry[c].fits(self.geometry[c].cands[0][1])]
            riders = [c for c in kids if c not in judged]
            if len(judged) < 2 or any(self.size_details.get(c) != "placement_unexplained" for c in riders):
                continue
            anchor = _static_anchor(group)
            if anchor is None or not _identity_capable(group):
                continue
            up = tree.chain(gid)[1:]
            up_home, up_origins = _home_origin(up, model.dur), _frame_origins(up)
            if up_home is None or up_origins is None:
                continue
            geos = [self.geometry[c] for c in judged]
            hit = _group_witness(group, anchor, geos, up_origins, up_home)
            if hit is None:
                continue
            if not all(_inside(g.cands[0][1], self.canvas) for g in geos):
                self._decline(gid, hit.rule, "box_outside_canvas")
                continue
            unbound = self._unbound(desc)
            if unbound:
                self._decline(gid, hit.rule, "unbound_children", layers=unbound[:10])
                continue
            text_guard = self._text_guard(gid, hit, desc)
            if text_guard:
                self._decline(gid, hit.rule, text_guard[0], layers=text_guard[1][:10])
                continue
            self.proposals.append({"layer": gid, "rule": hit.rule, "delta": _delta(hit.dx, hit.dy),
                                   "fixes": judged})
            for c in judged:
                self.outcome[c] = "repair_via_group"
                done.add(c)
            for c in riders:
                self._skip(c, "rides_with_parent", outcome="rides_with_parent")
                done.add(c)
        return done

    def _text_guard(self, node_id: str, hit: _Witness, desc: Sequence[str]) -> Optional[Tuple[str, List[str]]]:
        """A bound text below the edited node must rest within 20 px of its
        position after the shift, and no more than 1 px worse than before."""
        texts = [nid for nid in desc if nid in self.model.texts]
        if not texts:
            return None
        trial = _shifted_model(self.model, node_id, hit.dx, hit.dy)
        off = [t for t in texts if trial.text_error(t)[0] > OFFSET_MIN]
        if off:
            return "text_stays_off", off
        worse = [t for t in texts if trial.text_error(t)[0] > self.model.text_error(t)[0] + WORSE_TOL]
        if worse:
            return "would_worsen", worse
        return None

    def _layer_rules(self, done: set) -> None:
        """Per-layer rules; ``child_canvas*`` edits are committed per parent, all or nothing."""
        model, tree = self.model, self.model.tree
        moved: set = set()  # descendants of edited nodes: they ride along
        for p in self.proposals:
            moved.update(tree.descendants(p["layer"]))
        roots = [x for x in tree.order if x not in tree.parent]
        by_parent: Dict[Optional[str], List[Dict[str, Any]]] = defaultdict(list)
        for nid in tree.order:
            if nid not in self.geometry or nid in done:
                continue
            if self._expired():
                break
            geo = self.geometry[nid]
            kind, hits = self.status[nid]
            if kind == "placed":
                self.outcome[nid] = "placed"
                continue
            if kind == "unexplained":
                if not any(geo.fits(box) for _, box in geo.cands):
                    detail = self.size_details.get(nid)
                    self._skip(nid, "size_mismatch", outcome="size_mismatch",
                               **({"detail": detail} if detail else {}))
                else:
                    self.outcome[nid] = "unexplained"
                continue
            if nid in moved:
                self._skip(nid, "rides_with_parent", outcome="rides_with_parent")
                continue
            shifts = _unique(((h.dx, h.dy) for h in hits), tol=WITNESS_TOL)
            if len(shifts) > 1 or len({h.idx for h in hits}) > 1:
                self._decline(nid, "ambiguous", "several_explanations", rules=sorted({h.rule for h in hits}))
                continue
            hit = hits[0]
            box = next(b for i, b in geo.cands if i == hit.idx)
            if math.hypot(hit.dx, hit.dy) < MIN_SHIFT:
                self._skip(nid, "small_shift", outcome="small_shift", rule=hit.rule, delta=_delta(hit.dx, hit.dy))
                continue
            if not _inside(box, self.canvas):
                self._decline(nid, hit.rule, "box_outside_canvas", idx=hit.idx)
                continue
            if len(geo.cands) > 1:
                taken = [other for other, cands in model.binds.items()
                         if other != nid and cands is geo.cands and model.image_error(other, box)[0] <= OFFSET_MIN]
                if taken:
                    self._decline(nid, hit.rule, "dup_box_taken", idx=hit.idx)
                    continue
            parent = tree.parent.get(nid)
            siblings = [c for c in (tree.kids.get(parent, []) if parent else roots) if c != nid]
            if parent:
                unbound = self._unbound(siblings, allow_rotated=True)
                if unbound:
                    self._decline(nid, hit.rule, "unbound_siblings", layers=unbound[:10])
                    continue
            desc = tree.descendants(nid)
            if desc:
                unbound = self._unbound(desc)
                if unbound:
                    self._decline(nid, hit.rule, "unbound_children", layers=unbound[:10])
                    continue
                # A placed descendant, or one already repaired through the group
                # rule, would be moved off its box (or shifted twice).
                hurt = [c for c in desc
                        if c in done or (c in self.geometry and self.status[c][0] == "placed")]
                if hurt:
                    self._decline(nid, hit.rule, "would_worsen", layers=hurt[:10])
                    continue
                text_guard = self._text_guard(nid, hit, desc)
                if text_guard:
                    self._decline(nid, hit.rule, text_guard[0], layers=text_guard[1][:10])
                    continue
            # Moved together as one unit: an unexplained sibling sits off its box
            # by the same vector, only this layer happens to have a witness.
            rigid = [c for c in siblings
                     if c in self.geometry and self.status[c][0] == "unexplained" and c not in done
                     and any(_near(d, (-hit.dx, -hit.dy), RIGID_TOL) for d in self.geometry[c].displacements())]
            if rigid:
                self._decline(nid, hit.rule, "moved_with_sibling", layers=rigid[:10])
                continue
            self.outcome[nid] = "repair"
            moved.update(desc)
            proposal = {"layer": nid, "rule": hit.rule, "idx": hit.idx, "delta": _delta(hit.dx, hit.dy),
                        "fixes": [nid]}
            if hit.rule.startswith("child_canvas"):
                by_parent[parent].append(proposal)
            else:
                self.proposals.append(proposal)
        for parent, proposals in by_parent.items():
            ids = {p["layer"] for p in proposals}
            stray = [c for c in tree.kids.get(parent, []) if c not in ids and self._never_reaches(c)]
            if stray:
                for p in proposals:
                    self._decline(p["layer"], p["rule"], "sibling_unexplained", layers=stray[:10])
            else:
                self.proposals.extend(proposals)

    def _never_reaches(self, nid: str) -> bool:
        """A bound sibling that is neither placed nor repaired and never comes
        within 20 px of its target (an image's box or a text's position)."""
        model = self.model
        if nid in model.binds:
            return self.outcome.get(nid) not in _SETTLED and model.best_error(nid)[1] > OFFSET_MIN
        if nid in model.texts:
            return model.text_error(nid)[1] > OFFSET_MIN
        return False


def _bindings(layer_urls: Sequence[str], layer_positions: Sequence[Any],
              rotations: Sequence[Any], canvas: Tuple[float, float]):
    by_url: Dict[str, List[Tuple[int, List[float]]]] = defaultdict(list)
    rotated_urls = set()
    for i, url in enumerate(layer_urls):
        if i < len(rotations) and _num(rotations[i]) and abs(float(rotations[i])) > 1e-6:
            rotated_urls.add(url)
        box = _box(layer_positions[i]) if i < len(layer_positions) else None
        if box is not None:
            by_url[url].append((i, box))
    return {u: v for u, v in by_url.items() if u not in rotated_urls}, sorted(rotated_urls)


def detect_layout_offsets(
    dsl: Dict[str, Any],
    *,
    layer_urls: Sequence[str],
    layer_positions: Sequence[Any],
    canvas_size: Optional[Sequence[float]] = None,
    text_specs: Sequence[Dict[str, Any]] = (),
    layer_rotations: Sequence[Any] = (),
    image_sizes: Sequence[Optional[Sequence[float]]] = (),
    time_budget_seconds: float = 3.0,
) -> Dict[str, Any]:
    """Report requested-layout offsets and the repair that fixes them.

    The input DSL is never modified. Returns a dict with ``offset`` (bound
    layers resting more than 20 px from their requested position, with the
    rest and min-over-time error), ``proposals`` (``{layer, rule, delta,
    fixes, idx}``: shift ``layer``'s position track by ``delta``; a group
    proposal lists the children it repairs in ``fixes``), ``declined`` (rule
    hits refused by a guard), ``skipped_layers`` (bound images not judged:
    ``anchor_not_static``, ``parent_frame``, ``no_position``, unexplained
    with a ``size_mismatch``; shifts under 4 px, ``small_shift``; layers
    that ride along with an edited ancestor, ``rides_with_parent``),
    ``would_fix`` (the bound layers the
    proposals repair), ``unresolved`` (bound layers that, with the proposals
    applied, still never come within 20 px of their target), counts, and
    ``rolled_back`` (always empty now, kept for log readers).
    Decisions stop after ``time_budget_seconds`` (``report["timed_out"]``);
    what was decided until then stands.

    ``image_sizes`` (the pixel size of each ``layer_urls`` image, entries
    may be None) enables the ``natural_size`` stage: its proposals
    (``{layer, rule: "natural_size", idx, size_from, size, anchor, delta,
    fixes}``: set ``layer``'s width/height to ``size``, its anchor x/y to
    ``anchor``, then shift its position track by ``delta``) come before the
    offset proposals of the same pass, which judge the DSL with them
    applied; passes repeat on the repaired DSL until one proposes nothing
    (at most ``MAX_PASSES``), and ``proposals`` lists every pass's in order
    (apply them in that order). ``declined`` and ``skipped_layers`` are those
    of the last pass; a ``size_mismatch`` row there carries the ``detail``
    of why the layer was not fitted. Without ``image_sizes`` the report is
    exactly as before (one pass, no size stage).
    """
    deadline = time.monotonic() + time_budget_seconds
    meta = dsl.get("meta") if isinstance(dsl.get("meta"), dict) else {}
    dur = meta.get("duration")
    if canvas_size and len(canvas_size) == 2:
        canvas = (float(canvas_size[0]), float(canvas_size[1]))
    else:
        canvas = (float(meta.get("width") or 0), float(meta.get("height") or 0))
    report: Dict[str, Any] = {"checked_images": 0, "checked_texts": 0, "offset": [], "proposals": [],
                              "rolled_back": [], "declined": [], "would_fix": [], "unresolved": []}
    if not _num(dur) or dur <= 0 or not any(_box(p) for p in layer_positions or []):
        report["skipped"] = "no_layer_positions_or_duration"
        return report
    dur = float(dur)
    binds_by_url, rotated = _bindings(list(layer_urls or []), list(layer_positions or []),
                                      list(layer_rotations or []), canvas)
    specs = [s for s in text_specs or [] if isinstance(s.get("position"), (list, tuple))
             and not (_num(s.get("rotation")) and abs(float(s["rotation"])) > 1e-6)]
    base = _Model(copy.deepcopy(dsl), binds_by_url, specs, dur)
    report["checked_images"] = len(base.binds)
    report["checked_texts"] = len(base.texts)
    if rotated:
        report["skipped_rotated_urls"] = len(rotated)
    particles = [nid for nid in base.tree.order if base.tree.nodes[nid].get("type") == "particle"]
    if particles:
        report["particle_layers_not_moved"] = len(particles)

    before = {nid: base.best_error(nid) for nid in base.targets(base.tree.order)}
    for nid, (rest, mn) in before.items():
        if rest <= OFFSET_MIN:
            continue
        row = {"id": nid, "kind": "text" if nid in base.texts else "image",
               "rest_px": round(rest, 1), "min_px": round(mn, 1)}
        if nid in base.binds:
            row["idx"] = [i for i, _ in base.binds[nid]]
        report["offset"].append(row)

    rotated_urls = set(rotated)
    rotated_ids = frozenset(nid for nid in base.tree.order if _user_url(base.tree.nodes[nid]) in rotated_urls)
    # With image sizes: natural-size fits, then the offset rules on the fitted
    # copy, repeated on the repaired copy until a pass proposes nothing (a
    # child of a repaired group is only readable for the size stage in the
    # repaired frame). Without: one pass of the offset rules, as before.
    natural = _natural_sizes(list(layer_urls or []), list(image_sizes)) if image_sizes else {}
    work, proposals, timed_out = base, [], False
    for _ in range(MAX_PASSES if image_sizes else 1):
        fits: List[Dict[str, Any]] = []
        details: Dict[str, str] = {}
        if image_sizes:
            fits, details, fit_timed_out = _fit_natural_sizes(work, canvas, natural, deadline)
            timed_out = timed_out or fit_timed_out
            if fits:
                work = _Model(apply_proposals(work.dsl, {"proposals": fits}), binds_by_url, specs, dur)
        planner = _Planner(work, canvas, deadline, rotated_ids, size_details=details)
        planner.run()
        timed_out = timed_out or planner.timed_out
        proposals += fits + planner.proposals
        if timed_out or not (fits or planner.proposals):
            break
        if planner.proposals:
            work = _Model(apply_proposals(work.dsl, {"proposals": planner.proposals}), binds_by_url, specs, dur)
    # declined / skipped_layers: the last pass, i.e. the state that is returned.
    report["proposals"] = proposals
    report["declined"] = planner.declined
    if planner.skipped:
        report["skipped_layers"] = planner.skipped
    if timed_out:
        report["timed_out"] = True
    report["would_fix"] = list(dict.fromkeys(nid for p in report["proposals"] for nid in p["fixes"]))
    if report["proposals"]:
        final = _Model(apply_proposals(dsl, report), binds_by_url, specs, dur)
        report["unresolved"] = [nid for nid in final.targets(final.tree.order) if final.best_error(nid)[1] > OFFSET_MIN]
    else:
        report["unresolved"] = [nid for nid, (_, mn) in before.items() if mn > OFFSET_MIN]
    return report


def apply_proposals(dsl: Dict[str, Any], report: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of ``dsl`` with the report's proposals applied, in order."""
    out = copy.deepcopy(dsl)
    tree = _Tree(out)
    for p in report.get("proposals") or []:
        node = tree.nodes[p["layer"]]
        if p.get("rule") == NATURAL_SIZE:
            _fit_node(node, p)
        _shift_track(node["position"], p["delta"][0], p["delta"][1])
    return out


def apply_proposals_in_place(
    dsl: Dict[str, Any],
    report: Dict[str, Any],
    *,
    check: Optional[Callable[[Dict[str, Any]], Any]] = None,
) -> List[Dict[str, Any]]:
    """Apply the report's proposals to ``dsl`` itself, all or nothing.

    The shifts are made, and ``check`` (e.g. the animation schema validator)
    run, on a copy; only when both succeed do the shifted position tracks
    replace the edited layers' ``position`` in ``dsl`` (and, for a
    ``natural_size`` fit, the layer's ``width``, ``height`` and ``anchor``
    and the asset's width/height the fit changed). Anything else in ``dsl``
    keeps its identity. On an exception ``dsl`` is unchanged and the
    exception propagates. Returns the applied proposals.
    """
    proposals = list(report.get("proposals") or [])
    if not proposals:
        return []
    repaired = apply_proposals(dsl, report)
    if check is not None:
        check(repaired)
    source, target = _Tree(repaired), _Tree(dsl)
    moves: List[Tuple[dict, str, Any]] = []
    for p in proposals:
        node, fixed = target.nodes[p["layer"]], source.nodes[p["layer"]]
        moves.append((node, "position", fixed["position"]))
        if p.get("rule") == NATURAL_SIZE:
            moves += [(node, key, fixed[key]) for key in ("width", "height", "anchor")]
            asset, fixed_asset = node.get("asset"), fixed.get("asset")
            if isinstance(asset, dict) and isinstance(fixed_asset, dict):
                moves += [(asset, key, fixed_asset[key]) for key in ("width", "height")
                          if key in fixed_asset and fixed_asset[key] != asset.get(key)]
    for obj, key, value in moves:
        obj[key] = value
    return proposals


def log_fields(report: Dict[str, Any], *, max_rows: int = 30) -> Dict[str, Any]:
    """Compact event fields for ``layout_offset_detected``."""
    out = {k: v for k, v in report.items() if not isinstance(v, list)}
    out.update(
        offset_count=sum(1 for row in report["offset"] if row["min_px"] > OFFSET_MIN),
        rest_offset_count=len(report["offset"]),
        would_fix_count=len(report["would_fix"]),
        unresolved_count=len(report["unresolved"]),
        offset=report["offset"][:max_rows],
        proposals=report["proposals"][:max_rows],
        rolled_back=report["rolled_back"][:max_rows],
        declined=report["declined"][:max_rows],
        unresolved=report["unresolved"][:max_rows],
    )
    if report.get("skipped_layers"):
        out["skipped_layers"] = report["skipped_layers"][:max_rows]
    return out
