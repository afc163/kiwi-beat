"""Preserve a trusted source stacking without changing grouping or x/y animation.

The source order is the layer splitter's, or the caller's bottom-to-top
``layer_urls`` when a request sets ``preserve_layer_order``.

Stacking model (``paint_order``): how the public renderer (design-bridge,
``@galacean/dsl-ir``) paints a DSL, read from the DSL itself; no compile is
needed. The order check uses it, the group z repair the same model without
time clipping (``_source_sequence``).

* Siblings (one ``children`` list, or the root ``layers``) paint by their
  initial ``position`` z (``initial_z``): the larger z is in front.
* Equal z: the renderer orders by id (JavaScript ``localeCompare``). Before
  the output, ``separate_tied_z`` gives tied siblings distinct z values in
  array order, the later sibling in front, so the model reads a tie that way
  (``ties="array"``, for checks before that step). On the returned DSL
  (``ties="reject"``) a tie still left between two siblings that both hold
  source layers is reported instead: the renderer's id collation is not
  reproduced here.
* Children paint directly above their parent, below the parent's next
  sibling: a nested group flattens in place, and a visible parent (an image
  or text layer with children) is painted below its children. Nesting
  decides this, never the ``parent`` field (it only moves the transform).
  ``null`` layers paint nothing.
* Time clipping: ``clip`` (the precomposition flag of the IR schema; the DSL
  spec does not define it) clips a group's subtree to the group's
  ``time_range``, nested clip groups intersect. A layer whose ``time_range``
  (default ``[0, meta.duration]``) does not intersect the window its clip
  ancestors leave is dropped with its subtree by a converter that implements
  ``clip``; design-bridge ignores ``clip`` and would show it. Either way a
  source layer so placed is an error with its own diagnostic.
* 3-D transforms (X/Y rotation, z scale, anchor z) do not change this order:
  the DSL-to-IR step uses position z for stacking only (it is 0 in the IR).
  Whether a player depth-sorts such layers is not decided here; as before,
  the group z repair does not move a group in a 3-D transform chain
  (``non_2d_group_order``) and an order error names such groups.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set

from ..errors import ValidationError
from ..types import LayerSplitResult

# Retry feedback (validation_error_feedback keeps 600 chars) must fit whole.
MAX_FEEDBACK_CHARS = 560
MAX_LISTED_LAYERS = 6
MAX_LISTED_POSITIONS = 8


class LayerOrderError(ValidationError):
    """The output cannot be bound to, or does not keep, the source order.

    Internal to the caller-order flow. The splitter source-layout path raises
    plain ``ValidationError`` with the same messages, as before this class
    existed (callers report ``error_type`` by class name).
    """


def _order_error(message: str, feedback: str, source_layout: bool) -> ValidationError:
    """English ``message``; ``feedback`` is the model's diagnostic (``model_feedback``)."""
    cls = ValidationError if source_layout else LayerOrderError
    return cls(message, model_feedback=feedback)


# Self-contained; same reading as z_order.initial_z.
def initial_z(layer: dict) -> float:
    """Stacking z as the renderer reads it: the static ``value[2]``, else the
    first keyframe's ``start[2]``; 0 when unreadable."""
    pos = layer.get("position")
    if not isinstance(pos, dict):
        return 0.0
    curves = pos.get("animation")
    point = (curves[0].get("start") if pos.get("a") and isinstance(curves, list) and curves
             and isinstance(curves[0], dict) else pos.get("value"))
    if (isinstance(point, list) and len(point) > 2 and isinstance(point[2], (int, float))
            and not isinstance(point[2], bool) and math.isfinite(point[2])):
        return point[2]
    return 0.0


def _writable(layer: dict) -> bool:
    pos = layer.get("position")
    if not isinstance(pos, dict):
        return False

    def ok(vector):
        return (isinstance(vector, list) and len(vector) == 3 and isinstance(vector[2], (int, float))
                and not isinstance(vector[2], bool) and math.isfinite(vector[2]))

    if pos.get("a") is False:
        return ok(pos.get("value"))
    curves = pos.get("animation")
    return (pos.get("a") is True and isinstance(curves, list) and bool(curves)
            and all(isinstance(c, dict) and ok(c.get("start")) and ok(c.get("end")) for c in curves))


def _shift_z(layer: dict, new_z: float) -> None:
    """Move the layer's z to *new_z*; an animation moves every keyframe's z by
    the same amount (tangents untouched)."""
    pos = layer["position"]
    if pos["a"] is False:
        pos["value"] = list(pos["value"])
        pos["value"][2] = new_z
        return
    delta = new_z - initial_z(layer)
    for index, curve in enumerate(pos["animation"]):
        for key in ("start", "end"):
            moved = list(curve[key])
            moved[2] = new_z if index == 0 and key == "start" else moved[2] + delta
            curve[key] = moved


def restore_source_layer_order(dsl: dict, metas: Sequence[LayerSplitResult], *, source_layout: bool = False) -> list[dict]:
    """Bind by exact URL, never model name/ID/order; return a compact audit trail.

    ``source_layout``: errors are plain ``ValidationError`` (the splitter
    source-layout path's external error type); else ``LayerOrderError``.

    Run after curve alias normalization and before animation validation, so z
    discontinuities are repaired but missing x/y or malformed curves still fail.
    """
    urls = [meta.url for meta in metas]
    if not urls or len(set(urls)) != len(urls):
        raise _order_error("keeping the source order needs non-empty, unique source URLs; the binding is "
                           "never guessed", "保留源层序要求非空且唯一的源素材 URL，不能猜测对应关系", source_layout)
    expected = set(urls)
    by_url = {}
    ids = set()
    for layer in _walk(dsl.get("layers")):
        lid = layer.get("id")
        if not isinstance(lid, str) or not lid or lid in ids:
            raise _order_error("keeping the source order needs non-empty, unique ids on all layers",
                               "保留源层序要求所有图层 id 非空且唯一", source_layout)
        ids.add(lid)
        asset = layer.get("asset")
        if not isinstance(asset, dict):
            continue
        url = asset.get("url")
        if not isinstance(url, str) or url not in expected:
            continue
        if layer.get("type") != "layer" or asset.get("source") != "user":
            raise _order_error(f"source asset {lid} must use type=layer and asset.source=user",
                               f"源素材 {lid} 必须使用 type=layer、asset.source=user", source_layout)
        if url in by_url:
            raise _order_error(f"a source URL is used more than once, so its place in the order is unknown: {lid}",
                               f"源素材 URL 被重复使用，不能确定层序: {lid}", source_layout)
        by_url[url] = layer
    if set(by_url) != expected:
        raise _order_error("keeping the source order failed: the result lacks source assets, which are never "
                           "matched by name or position", "保留源层序失败：生成结果缺少源素材，不能按名称或顺序补配",
                           source_layout)

    reports = []
    for z, meta in enumerate(metas):
        layer = by_url[meta.url]
        prop = layer.get("position")
        paths = []

        def set_z(vector, value, path):
            if not isinstance(vector, list) or len(vector) != 3:
                raise _order_error(f"layer {layer['id']}: {path} must be a 3-D vector",
                                   f"图层 {layer['id']} 的 {path} 必须是三维向量", source_layout)
            if vector[2] != value or type(vector[2]) is not int:
                paths.append(path + "[2]")
            vector[2] = value

        if not isinstance(prop, dict):
            raise _order_error(f"layer {layer['id']} has no position; the order alone cannot restore one",
                               f"图层 {layer['id']} 缺少 position，不能只靠层序恢复位置", source_layout)
        if prop.get("a") is False:
            set_z(prop.get("value"), z, "position.value")
        elif prop.get("a") is True:
            curves = prop.get("animation")
            if not isinstance(curves, list) or not curves:
                raise _order_error(f"layer {layer['id']}: position.animation must be a non-empty array",
                                   f"图层 {layer['id']} 的 position.animation 必须是非空数组", source_layout)
            for i, curve in enumerate(curves):
                if not isinstance(curve, dict):
                    raise _order_error(f"layer {layer['id']}: position curves must be objects",
                                       f"图层 {layer['id']} 的位置动画段必须是对象", source_layout)
                for key in ("start", "end"):
                    set_z(curve.get(key), z, f"position.animation[{i}].{key}")
                for key in ("in", "out"):
                    if key in curve:
                        set_z(curve[key], 0, f"position.animation[{i}].{key}")
        else:
            raise _order_error(f"layer {layer['id']}: position.a must be a boolean",
                               f"图层 {layer['id']} 的 position.a 必须是布尔值", source_layout)
        reports.append({
            "source_index": meta.extra.get("source_index", z),
            "source_layer_id": meta.extra.get("layer_id"),
            "layer_id": layer["id"],
            "bbox": list(meta.bbox) if meta.bbox else None,
            "expected_z": z,
            "restored": bool(paths),
            "restored_paths": paths,
        })
    return reports


# ``ties`` of validate_source_layer_order: read in array order / reject.
_TIES = ("array", "reject")
MAX_ENGLISH_IDS = 12


@dataclass
class PaintOrder:
    """What ``paint_order`` reads from a DSL."""

    # Ids of the painted (non-null) layers that are kept, front to back.
    front_to_back: List[str] = field(default_factory=list)
    # One row per dropped subtree: {"layer_id", "time_range" (its own),
    # "window" (what its clip ancestors leave), "clip_ids" (those ancestors,
    # outermost first), "subtree_ids" (it and every descendant)}.
    dropped: List[dict] = field(default_factory=list)
    # Ids of siblings that share an initial z, one list per tie, array order.
    ties: List[List[str]] = field(default_factory=list)


def paint_order(dsl: dict) -> PaintOrder:
    """Front-to-back paint order of ``dsl`` (the module docstring has the
    model). Equal z is read in array order (the later sibling in front, as
    ``separate_tied_z`` writes it) and listed in ``ties``; a subtree that a
    clip window drops is left out and listed in ``dropped``. Lenient: never
    raises on a malformed tree and never changes ``dsl``."""
    meta = dsl.get("meta") if isinstance(dsl, dict) else None
    duration = meta.get("duration") if isinstance(meta, dict) else None
    default_end = float(duration) if _finite_number(duration) and duration > 0 else math.inf
    result = PaintOrder()

    def span(layer: dict) -> tuple:
        own = _time_range(layer)
        return (float(own[0]), float(own[1])) if own is not None else (0.0, default_end)

    def visit(siblings, window: Optional[tuple], clip_ids: List) -> None:
        items = [(index, layer) for index, layer in enumerate(siblings if isinstance(siblings, list) else [])
                 if isinstance(layer, dict)]
        by_z: Dict[float, list] = {}
        for _, layer in items:
            by_z.setdefault(initial_z(layer), []).append(layer.get("id"))
        result.ties.extend(ids for ids in by_z.values() if len(ids) > 1)
        for _, layer in sorted(items, key=lambda item: (initial_z(item[1]), item[0]), reverse=True):
            own = span(layer)
            start, end = own
            if window is not None:
                start, end = max(start, window[0]), min(end, window[1])
                if start >= end:
                    result.dropped.append({"layer_id": layer.get("id"), "time_range": list(own),
                                           "window": list(window), "clip_ids": list(clip_ids),
                                           "subtree_ids": list(_subtree_ids(layer))})
                    continue
            if layer.get("clip"):
                visit(layer.get("children"), (start, end), clip_ids + [layer.get("id")])
            else:
                visit(layer.get("children"), window, clip_ids)
            lid = layer.get("id")
            if layer.get("type") != "null" and isinstance(lid, str):
                result.front_to_back.append(lid)

    visit(dsl.get("layers") if isinstance(dsl, dict) else None, None, [])
    return result


def validate_source_layer_order(dsl: dict, reports: Sequence[dict], *, source_layout: bool = True,
                                ties: str = "array") -> None:
    """Check that the sources paint in their order, on ``dsl`` itself.

    ``reports`` has one row per source, bottom to top, with ``layer_id``
    (and ``expected_z`` for the diagnostic): ``restore_source_layer_order``'s
    audit or ``bound_source_rows``. The order compared is ``paint_order``'s,
    so it covers what z alone does not: a group moves its whole subtree, a
    visible parent paints below its children, and a clip group can drop a
    source. Such conflicts are rejected, never repaired by deparenting (that
    would change coordinates).

    ``ties``: ``"array"`` reads equal z in array order, as ``separate_tied_z``
    will write it (checks before that step); ``"reject"`` (on the returned
    DSL, after it) also rejects equal z left between two siblings that both
    hold sources, whose order the renderer decides by id.

    ``source_layout=False`` raises ``LayerOrderError`` for a caller-supplied order,
    with a diagnostic for the model that fits the retry feedback; the
    splitter source-layout path raises ``ValidationError`` with its own
    diagnostic. The message is
    English; the diagnostic for the model is ``model_feedback``.
    """
    if ties not in _TIES:
        raise ValueError(f"ties must be one of {_TIES}, not {ties!r}")
    order = paint_order(dsl)
    expected = [row.get("layer_id") for row in reversed(reports)]
    sources = {lid for lid in expected if isinstance(lid, str)}
    actual = [lid for lid in order.front_to_back if lid in sources]
    tied = _tied_holders(dsl, order, sources) if ties == "reject" else []
    if actual == expected and not tied:
        return
    dropped = []
    for row in order.dropped:
        inside = set(row["subtree_ids"])
        held = [lid for lid in expected if lid in inside]
        if held:
            dropped.append(dict(row, sources=held))
    english = _english_message(expected, actual, dropped, tied, source_layout=source_layout)
    if source_layout:
        raise ValidationError(english, model_feedback=_source_layout_feedback(expected, actual, dropped, tied, reports))
    raise LayerOrderError(english, model_feedback=_conflict_message(
        expected, actual, reports, dsl, dropped=dropped, tied=tied))


def _finite_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _subtree_ids(layer: dict):
    """String ids of ``layer`` and its descendants (lenient)."""
    stack = [layer]
    while stack:
        node = stack.pop()
        if isinstance(node.get("id"), str):
            yield node["id"]
        children = node.get("children")
        stack.extend(child for child in (children if isinstance(children, list) else [])
                     if isinstance(child, dict))


def _tied_holders(dsl: dict, order: PaintOrder, sources: Set[str]) -> List[List[str]]:
    """The ties of ``order`` with at least two members that hold a source
    (are one, or contain one), only those members."""
    holders: Set[str] = set()

    def visit(layers) -> bool:
        found = False
        for layer in layers if isinstance(layers, list) else []:
            if not isinstance(layer, dict):
                continue
            lid = layer.get("id")
            holds = visit(layer.get("children")) or (isinstance(lid, str) and lid in sources)
            if holds and isinstance(lid, str):
                holders.add(lid)
            found = found or holds
        return found

    visit(dsl.get("layers") if isinstance(dsl, dict) else None)
    tied = [[lid for lid in ids if isinstance(lid, str) and lid in holders] for ids in order.ties]
    return [ids for ids in tied if len(ids) > 1]


def _ids_text(ids: Sequence) -> str:
    shown = ", ".join(str(lid) for lid in list(ids)[:MAX_ENGLISH_IDS])
    more = f", ... ({len(ids)} in all)" if len(ids) > MAX_ENGLISH_IDS else ""
    return f"[{shown}{more}]"


def _range_text(span: Sequence[float]) -> str:
    return f"[{span[0]:g}, {span[1]:g}]"


def _english_message(expected: List, actual: List, dropped: List[dict], tied: List[List[str]], *,
                     source_layout: bool) -> str:
    head = "Ming source layer order check failed" if source_layout else "requested layer order not kept"
    text = f"{head}: front to back expected {_ids_text(expected)}, got {_ids_text(actual)}"
    if dropped:
        text += ("; never visible, outside the time window of a clip group: "
                 + _ids_text([lid for row in dropped for lid in row["sources"]]))
    if tied:
        text += ("; sibling layers holding sources share a z, so the renderer orders them by id: "
                 + ", ".join(_ids_text(ids) for ids in tied[:3]))
    return text


def _clip_feedback(row: dict, ranks: Dict[str, int]) -> str:
    """Retry diagnostic for one dropped subtree that holds sources."""
    clips = "、".join(str(lid) for lid in row["clip_ids"])
    own, window = _range_text(row["time_range"]), _range_text(row["window"])
    root = row["layer_id"]
    if row["sources"] == [root]:
        return (f"传入图层 {_listed([(root, ranks.get(root))])} 的 time_range {own} 和开启 clip 的上级编组 {clips} "
                f"留下的时间窗 {window} 没有交集，会被整个裁掉、始终不可见；"
                "请让它的 time_range 落在这个时间窗内，或去掉编组的 clip。")
    return (f"图层 {root} 的 time_range {own} 和开启 clip 的上级编组 {clips} 留下的时间窗 {window} 没有交集，"
            f"它和其中的传入图层 {_listed([(lid, ranks.get(lid)) for lid in row['sources']])} 会被整个裁掉、始终不可见；"
            "请调整 time_range，或去掉编组的 clip。")


def _tie_feedback(ids: List[str]) -> str:
    return (f"同级图层 {'、'.join(ids[:MAX_LISTED_LAYERS])} 都含传入图层，但 position z 相同，"
            "渲染器按 id 决定它们的上下，层序无法保证；请给它们不同的 z。")


def _source_layout_feedback(expected: List, actual: List, dropped: List[dict], tied: List[List[str]],
                   reports: Sequence[dict]) -> str:
    ranks = _report_ranks(reports)
    return ("Ming 源层序校验失败：分组展开顺序冲突或源层被裁剪丢失；"
            f"期望从前到后 {[f'img_{lid}' for lid in expected]}，实际 {[f'img_{lid}' for lid in actual]}。"
            "请保持源层序或使用根层。"
            + "".join(_clip_feedback(row, ranks) for row in dropped[:2])
            + "".join(_tie_feedback(ids) for ids in tied[:1]))


def _report_ranks(reports: Sequence[dict]) -> Dict[str, int]:
    return {row["layer_id"]: row["expected_z"] for row in reports
            if isinstance(row.get("layer_id"), str) and isinstance(row.get("expected_z"), int)}


def _conflict_message(expected: List, actual: List, reports: Sequence[dict], dsl: Optional[dict], *,
                      dropped: Sequence[dict] = (), tied: Sequence[List[str]] = ()) -> str:
    """Hint first, then the dropped sources, an unresolved tie, the offending
    groups and at most a few mismatched positions; never the full id lists
    (it must fit the retry feedback).

    The "contiguous runs only" hint is given only when a group is really
    interleaved; otherwise the layers that keep the order are named with the
    reason (``_order_problems``). Positions are compared without the dropped
    sources, which get their own sentence (``_clip_feedback``)."""
    ranks = _report_ranks(reports)
    gone = {lid for row in dropped for lid in row["sources"]}
    kept = [lid for lid in expected if lid not in gone]
    order_wrong = kept != actual
    groups = _interleaved_groups(dsl, ranks) if order_wrong and isinstance(dsl, dict) else []
    if groups:
        parts = ["传入图层顺序校验失败：source_z 越大越靠前；只有 source_z 连续的传入图层才能放进同一编组，"
                 "不连续的请放在根层或分开编组。"]
    else:
        parts = ["传入图层顺序校验失败：source_z 越大越靠前。"]
    parts.extend(_clip_feedback(row, ranks) for row in dropped[:2])
    parts.extend(_tie_feedback(ids) for ids in tied[:1])
    for group in groups[:2]:
        parts.append(f"编组 {group['group_id']} 含 {_listed(group['members'])}，但 source_z 在它们之间的 "
                     f"{_listed(group['between'])} 不在该组内。")
    if order_wrong and not groups and isinstance(dsl, dict):
        for problem in _order_problems(dsl, ranks)[:2]:
            parts.append(_PROBLEM_MESSAGES[problem["reason"]].format(
                layer=problem["layer_id"], members=_listed(problem["members"]), target=problem.get("target")))
    missing = [lid for lid in kept if lid not in actual]
    if missing:
        parts.append(f"结果中缺少：{_listed([(lid, ranks.get(lid)) for lid in missing])}。")
    wrong = [(k, want, got) for k, (want, got) in enumerate(zip(kept, actual)) if want != got]
    shown = []
    for k, want, got in wrong[:MAX_LISTED_POSITIONS]:
        shown.append(f"第{k + 1}个应为 {want}，实际 {got}")
    if shown:
        parts.append("从前到后：" + "；".join(shown) + ("等" if len(wrong) > len(shown) else "") + "。")
    message = ""
    for part in parts:
        if len(message) + len(part) > MAX_FEEDBACK_CHARS:
            break
        message += part
    return message


def _listed(rows) -> str:
    rows = list(rows)
    text = "、".join(f"{lid}(source_z={rank})" if rank is not None else str(lid)
                    for lid, rank in rows[:MAX_LISTED_LAYERS])
    return text + (f" 等 {len(rows)} 个" if len(rows) > MAX_LISTED_LAYERS else "")


def _contained(layer: dict, ranks: Dict[str, int]) -> List[int]:
    """Source ranks in ``layer``'s subtree (itself included)."""
    lid = layer.get("id")
    found = [ranks[lid]] if isinstance(lid, str) and lid in ranks else []
    for child in layer.get("children") or []:
        if isinstance(child, dict):
            found.extend(_contained(child, ranks))
    return found


def _interleaved_groups(dsl: dict, ranks: Dict[str, int]) -> List[dict]:
    """Holders whose source range strictly contains a rank held by a sibling
    block: no z edit can order them (``{"group_id", "members", "between"}``)."""
    by_rank = {rank: lid for lid, rank in ranks.items()}
    found = []

    def visit(siblings):
        blocks = []
        for layer in siblings if isinstance(siblings, list) else []:
            if not isinstance(layer, dict):
                continue
            visit(layer.get("children"))
            contained = _contained(layer, ranks)
            if contained:
                blocks.append((layer, contained))
        for layer, contained in blocks:
            if len(contained) < 2 or (isinstance(layer.get("id"), str) and layer["id"] in ranks):
                continue
            lo, hi = min(contained), max(contained)
            between = sorted(rank for other, ranks_of in blocks if other is not layer
                             for rank in ranks_of if lo < rank < hi)
            if between:
                found.append({"group_id": layer.get("id"),
                              "members": [(by_rank[r], r) for r in sorted(contained)],
                              "between": [(by_rank[r], r) for r in between]})

    visit(dsl.get("layers"))
    return found


# Retry feedback per problem: what keeps the order when no group is interleaved.
_PROBLEM_MESSAGES = {
    "source_parent": "传入图层 {layer} 是 {members} 的上级图层，子层总画在父层前面；"
                     "请把它们放成同级，或一起放进同一个 null 编组。",
    "non_2d": "编组 {layer} 含 {members}，它或它的上下级图层有 X/Y 轴旋转或 z 向锚点/缩放，系统不改它的层级；"
              "请把它的 position z 设为 {target}（组内最大 source_z），或去掉这些三维变换。",
    "not_null": "图层 {layer} 不是 null 编组却包含 {members}，系统不改它的层级；"
                "请把它的 position z 设为 {target}（所含最大 source_z），或改用 null 编组。",
    "z": "编组 {layer} 含 {members}，它的 position z 应为 {target}（组内最大 source_z）。",
}
_PROBLEM_RANK = {"source_parent": 0, "non_2d": 1, "not_null": 2, "z": 3}


def _order_problems(dsl: dict, ranks: Dict[str, int]) -> List[dict]:
    """Why the sources do not paint in order (``paint_order``) when no group
    is interleaved: ``{"layer_id", "reason", "members", "target"}`` rows, those
    the system cannot repair itself first. ``layer_id`` is display text.

    ``source_parent``: a source holds sources ranked below it, but children
    always paint in front of their parent."""
    problems = []

    def label(lid):
        return f"{lid}(source_z={ranks[lid]})" if isinstance(lid, str) and lid in ranks else str(lid)

    def visit(siblings):
        blocks = []
        for index, layer in enumerate(siblings if isinstance(siblings, list) else []):
            if not isinstance(layer, dict):
                continue
            visit(layer.get("children"))
            contained = _contained(layer, ranks)
            if contained:
                blocks.append((index, layer, contained))
        for _, layer, contained in blocks:
            lid = layer.get("id")
            if isinstance(lid, str) and lid in ranks and min(contained) < ranks[lid]:
                below = sorted(rank for rank in contained if rank < ranks[lid])
                problems.append({"layer_id": label(lid), "reason": "source_parent",
                                 "members": [(by_rank[rank], rank) for rank in below]})
        actual = [id(b[1]) for b in sorted(blocks, key=lambda b: (initial_z(b[1]), b[0]), reverse=True)]
        desired = [id(b[1]) for b in sorted(blocks, key=lambda b: max(b[2]), reverse=True)]
        if actual == desired:
            return
        for _, layer, contained in blocks:
            lid = layer.get("id")
            target = max(contained)
            if (isinstance(lid, str) and lid in ranks) or initial_z(layer) == target:
                continue
            reason = ("not_null" if layer.get("type") != "null"
                      else "non_2d" if isinstance(lid, str) and _non_2d_groups(dsl, [lid]) else "z")
            problems.append({"layer_id": label(lid), "reason": reason, "target": target,
                             "members": [(by_rank[rank], rank) for rank in sorted(contained)]})

    by_rank = {rank: lid for lid, rank in ranks.items()}
    visit(dsl.get("layers"))
    return sorted(problems, key=lambda row: _PROBLEM_RANK[row["reason"]])


def _layer_non_2d(layer: dict) -> bool:
    """X/Y rotation, anchor z or scale z other than 1 in any of the layer's
    values (read leniently; ``_non_2d`` is the strict whole-scene reading)."""
    for name in ("rotation", "anchor", "scale"):
        prop = layer.get(name)
        if not isinstance(prop, dict):
            continue
        curves = prop.get("animation") if prop.get("a") else None
        values = ([curve.get(key) for curve in curves if isinstance(curve, dict) for key in ("start", "end")]
                  if isinstance(curves, list) else [prop.get("value")])
        for value in values:
            if not isinstance(value, list) or len(value) < 3:
                continue
            if ((name == "rotation" and value[:2] != [0, 0]) or (name == "anchor" and value[2] != 0)
                    or (name == "scale" and value[2] != 1)):
                return True
    return False


def _non_2d_groups(dsl: dict, group_ids: Sequence[str]) -> List[str]:
    """Of ``group_ids``, those whose own layer, a transform ancestor or a
    transform descendant is not 2D (a 3D layer elsewhere in the scene does
    not stop a group's z repair). Transform parent: the ``parent`` field when
    it names a layer, else the nesting."""
    by_id, tree_parent = {}, {}

    def walk(layers, parent):
        for layer in layers if isinstance(layers, list) else []:
            if not isinstance(layer, dict):
                continue
            lid = layer.get("id")
            if isinstance(lid, str) and lid not in by_id:
                by_id[lid], tree_parent[lid] = layer, parent
            walk(layer.get("children"), lid if isinstance(lid, str) else parent)

    walk(dsl.get("layers"), None)
    parent_of = {lid: layer["parent"] if isinstance(layer.get("parent"), str) and layer["parent"] in by_id
                 else tree_parent[lid] for lid, layer in by_id.items()}

    def chain(lid):
        """``lid`` and its transform ancestors."""
        seen = []
        while isinstance(lid, str) and lid in by_id and lid not in seen:
            seen.append(lid)
            lid = parent_of.get(lid)
        return seen

    flat_3d = {lid for lid, layer in by_id.items() if _layer_non_2d(layer)}
    above_3d = {ancestor for lid in flat_3d for ancestor in chain(lid)}   # holds a 3D layer
    return [gid for gid in group_ids if gid in above_3d or any(a in flat_3d for a in chain(gid))]


def bound_source_rows(dsl: dict, metas: Sequence[LayerSplitResult]) -> list[dict]:
    """``{"layer_id", "expected_z"}`` per source meta (bottom to top), bound
    by exact URL.

    Rows for re-running ``validate_source_layer_order`` on a DSL whose source
    order was restored earlier (the restore report may belong to another
    attempt); ``expected_z`` lets a conflict message name the source ranks.
    """
    by_url = {}
    for layer in _walk(dsl.get("layers")):
        asset = layer.get("asset")
        if isinstance(asset, dict) and isinstance(asset.get("url"), str):
            by_url.setdefault(asset["url"], layer.get("id"))
    return [{"layer_id": by_url.get(meta.url), "expected_z": z} for z, meta in enumerate(metas)]


def restore_source_group_order(dsl: dict, reports: Sequence[dict]) -> list[dict]:
    """Give groups the z that stacks the restored sources in order.

    Source ranks are already restored. Returns the z edits, ``[]`` when the
    paint order (``_source_sequence``) is already right, or one ``{"restored": False,
    "reason"}`` row when no z edit can order the sources (``non_2d_group_order``,
    or ``group_order_requires_restructuring`` with the interleaved groups);
    ``validate_source_layer_order`` still runs afterwards. Call after animation
    validation; only 2D scenes are eligible.

    Repair: the earlier partial repair (``_legacy_group_repair``) is
    kept when its result stacks right under the array-order tie rule, so a
    source-layout answer that passed before gets the identical DSL. Otherwise every
    null group holding sources gets z = its largest source rank, in every
    sibling list (nested groups too), so all source-holding siblings are
    strictly ordered by their (disjoint) source ranges; an animated position
    moves all keyframes' z together. Only genuinely interleaved groups (a
    sibling's source rank strictly between a group's min and max) remain.

    3D guard: a group is not re-ranked when it, a transform ancestor
    or a transform descendant has an X/Y rotation, anchor z or scale z other
    than 1 (``non_2d_group_order`` with those ``groups``); a 3D layer
    elsewhere does not stop it. When the paint order is already right,
    a scene with any 3D layer gets no edit (as with the earlier repair).
    """
    ranks = {row["layer_id"]: row["expected_z"] for row in reports}
    expected = [row["layer_id"] for row in reversed(reports)]
    order_ok = _source_sequence(dsl["layers"], ranks) == expected
    if _legacy_sequence(dsl["layers"], ranks) == expected:
        return [] if order_ok else _complete_group_repair(dsl, ranks, expected)
    if order_ok and _non_2d(dsl):
        return [{"restored": False, "reason": "non_2d_group_order"}]
    legacy = _legacy_group_repair(dsl, ranks, expected)
    if legacy is not None:
        changes, candidate = legacy
        if (_source_sequence(candidate["layers"], ranks) == expected
                and not _non_2d_groups(dsl, [change["group_id"] for change in changes])):
            by_id = {layer["id"]: layer for layer in _walk(dsl["layers"])}
            for change in changes:
                _set_group_z(by_id[change["group_id"]], change["after_z"])
            return changes
    elif order_ok:
        # As before: nothing to repair, and the paint order is right.
        return [{"restored": False, "reason": "group_order_requires_restructuring"}]
    return _complete_group_repair(dsl, ranks, expected)


def _painted(layers, key):
    """Every layer object of ``layers`` front to back: siblings by ``key(index,
    layer)`` descending, each one behind its own subtree (children paint in
    front of their parent). Tree order only; no time clipping."""
    items = [(index, layer) for index, layer in enumerate(layers if isinstance(layers, list) else [])
             if isinstance(layer, dict)]
    for index, layer in sorted(items, key=lambda item: key(*item), reverse=True):
        yield from _painted(layer.get("children"), key)
        yield layer


def _source_sequence(layers, ranks) -> list:
    """Source ids front to back in the paint order (``paint_order``, without
    time clipping; equal z: the later sibling in front)."""
    return [layer["id"] for layer in _painted(layers, lambda index, layer: (initial_z(layer), index))
            if isinstance(layer.get("id"), str) and layer["id"] in ranks]


def _non_2d(dsl: dict) -> bool:
    for layer in _walk(dsl["layers"]):
        for name in ("rotation", "anchor", "scale"):
            prop = layer[name]
            values = ([prop["value"]] if not prop["a"] else
                      [curve[key] for curve in prop["animation"] for key in ("start", "end")])
            if any((name == "rotation" and value[:2] != [0, 0])
                   or (name == "anchor" and value[2] != 0)
                   or (name == "scale" and value[2] != 1) for value in values):
                return True
    return False


def _complete_group_repair(dsl: dict, ranks: Dict[str, int], expected: list) -> list[dict]:
    interleaved = _interleaved_groups(dsl, ranks)
    if interleaved:
        return [{"restored": False, "reason": "group_order_requires_restructuring",
                 "groups": [{"group_id": g["group_id"], "members": [lid for lid, _ in g["members"]],
                             "between": [lid for lid, _ in g["between"]]} for g in interleaved[:5]]}]

    def attempt(skip):
        candidate = copy.deepcopy(dsl)
        changes = []

        def visit(siblings):
            for layer in siblings:
                visit(layer.get("children") or [])
                if (layer["id"] in ranks or layer["id"] in skip or layer.get("type") != "null"
                        or not _writable(layer)):
                    continue
                contained = _contained(layer, ranks)
                if not contained:
                    continue
                before, target = initial_z(layer), max(contained)
                if before != target:
                    _shift_z(layer, target)
                    changes.append({"group_id": layer["id"], "before_z": before, "after_z": target,
                                    "source_z_range": [min(contained), max(contained)],
                                    "restored": True, "reason": "source_subtree_order"})

        visit(candidate["layers"])
        return candidate, changes

    candidate, changes = attempt(())
    # 3D groups keep their z; the others are still placed.
    blocked = _non_2d_groups(dsl, [change["group_id"] for change in changes])
    if blocked:
        candidate, changes = attempt(set(blocked))
    if _source_sequence(candidate["layers"], ranks) != expected:
        if blocked:
            return [{"restored": False, "reason": "non_2d_group_order", "groups": blocked[:5]}]
        return [{"restored": False, "reason": "group_order_requires_restructuring"}]
    by_id = {layer["id"]: layer for layer in _walk(dsl["layers"])}
    for change in changes:
        _shift_z(by_id[change["group_id"]], change["after_z"])
    return changes


def _legacy_sequence(layers, ranks) -> list:
    """The earlier tie reading (equal z: the earlier sibling in front), with
    the same parent/children painting as ``_source_sequence``. Only used to
    reproduce that repair; correctness is always judged by
    ``_source_sequence``."""
    # (z, -index) descending: on equal z the earlier sibling comes first (in front).
    return [layer["id"] for layer in _painted(layers, lambda index, layer: (initial_z(layer), -index))
            if isinstance(layer.get("id"), str) and layer["id"] in ranks]


def _legacy_group_repair(dsl: dict, ranks: Dict[str, int], expected: list) -> Optional[tuple]:
    """The earlier partial repair, on a copy: ``(changes, candidate)``,
    or None where it gave up (``group_order_requires_restructuring``)."""
    candidate = copy.deepcopy(dsl)
    changes = []

    def visit(siblings):
        for layer in siblings:
            visit(layer.get("children") or [])
        blocks = [(layer, _contained(layer, ranks)) for layer in siblings]
        blocks = [(layer, contained) for layer, contained in blocks if contained]
        actual = sorted(blocks, key=lambda item: initial_z(item[0]), reverse=True)
        desired = sorted(blocks, key=lambda item: max(item[1]), reverse=True)
        positions = {layer["id"]: i for i, (layer, _) in enumerate(actual)}
        for i, (layer, contained) in enumerate(desired):
            target = max(contained)
            if layer["type"] == "null" and positions[layer["id"]] != i and initial_z(layer) != target:
                changes.append({"group_id": layer["id"], "before_z": initial_z(layer), "after_z": target,
                                "source_z_range": [min(contained), max(contained)],
                                "restored": True, "reason": "source_subtree_order"})
                _set_group_z(layer, target)

    visit(candidate["layers"])
    if _legacy_sequence(candidate["layers"], ranks) != expected:
        return None
    return changes, candidate


def _set_group_z(layer, z):
    prop = layer["position"]
    if not prop["a"]:
        prop["value"][2] = z
        return
    for curve in prop["animation"]:
        curve["start"][2] = curve["end"][2] = z
        for key in ("in", "out"):
            if key in curve:
                curve[key][2] = 0


def separate_text_ref_ids(dsl: dict) -> list[dict]:
    """Rename image layers whose converter refId collides with a text layer's.

    A text layer renders as ``img_text_<id>`` and an image as ``img_<id>``,
    so an image ``text_x`` and a text ``x`` share a ref. Each such image
    (``type=layer``) gets ``<id>_img`` (``_img2``, ... when taken), and flat
    ``parent`` references follow. Caller-order flow only, before the source
    order is restored. Returns ``[{"from", "to"}]``.
    """
    layers = list(_walk(dsl.get("layers")))
    ids = {layer.get("id") for layer in layers if isinstance(layer.get("id"), str)}
    text_refs = {"text_" + layer["id"] for layer in layers
                 if layer.get("type") == "text" and isinstance(layer.get("id"), str)}
    renames = {}
    for layer in layers:
        lid = layer.get("id")
        if layer.get("type") != "layer" or not isinstance(lid, str) or lid not in text_refs:
            continue
        number = 1
        new = f"{lid}_img"
        while new in ids or new in text_refs:
            number += 1
            new = f"{lid}_img{number}"
        ids.add(new)
        renames[lid] = new
        layer["id"] = new
    if renames:
        for layer in layers:
            if isinstance(layer.get("parent"), str) and layer["parent"] in renames:
                layer["parent"] = renames[layer["parent"]]
    return [{"from": old, "to": new} for old, new in renames.items()]


_IDENTITY = {"rotation": [0, 0, 0], "scale": [1, 1, 1]}


def dissolve_static_groups(dsl: dict, reports: Sequence[dict]) -> list[dict]:
    """Dissolve interleaved groups that are pure containers, in place.

    Only groups ``_interleaved_groups`` reports (no z edit can order them),
    and only a ``type=null`` group that changes nothing about its children:
    static position and anchor, rotation ``[0, 0, 0]``, scale ``[1, 1, 1]``,
    opacity 1, no animated property, no ``clip``, no ``parent`` naming
    another layer, a ``time_range`` covering every child's, no other layer
    naming it as ``parent``, and children nested only (their ``parent`` is
    the group or unset) with ``[x, y, z]`` positions. The children take the
    group's place in its parent's list (array order kept), each child's x/y
    gains ``position - anchor`` of the group (every keyframe alike), so its
    world placement is unchanged; z, timing and animation stay the child's.
    Anything else keeps the group (the retry stays). Returns
    ``[{"group_id", "member_count"}]`` per dissolved group.
    """
    ranks = {row["layer_id"]: row["expected_z"] for row in reports}
    dissolved = []
    tried = set()
    while True:
        candidates = [g["group_id"] for g in _interleaved_groups(dsl, ranks)
                      if isinstance(g["group_id"], str) and g["group_id"] not in tried]
        if not candidates:
            return dissolved
        gid = candidates[0]
        tried.add(gid)
        found = _find_with_parent(dsl, gid)
        if found is None:
            continue
        siblings, index, holder = found
        group = siblings[index]
        if not _pure_container(dsl, group, holder):
            continue
        dx = group["position"]["value"][0] - group["anchor"]["value"][0]
        dy = group["position"]["value"][1] - group["anchor"]["value"][1]
        children = group.get("children") or []
        for child in children:
            _offset_xy(child["position"], dx, dy)
            if "parent" in child:
                if holder is None:
                    child.pop("parent")
                else:
                    child["parent"] = holder["id"]
        siblings[index:index + 1] = children
        dissolved.append({"group_id": gid, "member_count": len(children)})


def _find_with_parent(dsl: dict, lid: str):
    """(sibling list, index, holding layer or None) of the layer ``lid``."""
    def visit(siblings, holder):
        for index, layer in enumerate(siblings if isinstance(siblings, list) else []):
            if not isinstance(layer, dict):
                continue
            if layer.get("id") == lid:
                return siblings, index, holder
            found = visit(layer.get("children"), layer)
            if found is not None:
                return found
        return None

    return visit(dsl.get("layers"), None)


def _static_vector(prop, size=3) -> bool:
    if not isinstance(prop, dict) or prop.get("a") is not False:
        return False
    value = prop.get("value")
    return (isinstance(value, list) and len(value) == size
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value))


def _xy_writable(prop) -> bool:
    def ok(vector):
        return (isinstance(vector, list) and len(vector) == 3
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                        for v in vector))

    if not isinstance(prop, dict):
        return False
    if prop.get("a") is False:
        return ok(prop.get("value"))
    curves = prop.get("animation")
    return (prop.get("a") is True and isinstance(curves, list) and bool(curves)
            and all(isinstance(c, dict) and ok(c.get("start")) and ok(c.get("end")) for c in curves))


def _offset_xy(prop: dict, dx: float, dy: float) -> None:
    """Shift x/y of a position (every keyframe; tangents are relative and stay)."""
    vectors = [prop["value"]] if prop["a"] is False else [
        curve[key] for curve in prop["animation"] for key in ("start", "end")]
    seen = set()
    for vector in vectors:
        if id(vector) in seen:      # one list shared by two keyframes moves once
            continue
        seen.add(id(vector))
        vector[0] += dx
        vector[1] += dy


def _time_range(layer: dict) -> Optional[tuple]:
    value = layer.get("time_range")
    if (isinstance(value, list) and len(value) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)):
        return value[0], value[1]
    return None


def _pure_container(dsl: dict, group: dict, holder: Optional[dict]) -> bool:
    if group.get("type") != "null" or group.get("clip"):
        return False
    if not (_static_vector(group.get("position")) and _static_vector(group.get("anchor"))):
        return False
    for name, identity in _IDENTITY.items():
        if not _static_vector(group.get(name)) or list(group[name]["value"]) != identity:
            return False
    opacity = group.get("opacity")
    value = opacity.get("value") if isinstance(opacity, dict) and opacity.get("a") is False else None
    if (value[0] if isinstance(value, list) and len(value) == 1 else value) != 1:
        return False
    if any(isinstance(prop, dict) and prop.get("a") is True for prop in group.values()):
        return False
    gid, holder_id = group["id"], holder.get("id") if holder is not None else None
    if group.get("parent") not in (None, holder_id):
        return False
    span = _time_range(group)
    children = group.get("children")
    if span is None or not isinstance(children, list) or not children:
        return False
    for child in children:
        if not isinstance(child, dict) or child.get("parent") not in (None, gid):
            return False
        child_span = _time_range(child)
        if child_span is None or child_span[0] < span[0] or child_span[1] > span[1]:
            return False
        if not _xy_writable(child.get("position")):
            return False
    return not any(layer is not group and layer.get("parent") == gid
                   and not any(layer is child for child in children)
                   for layer in _walk(dsl.get("layers")))


def _walk(layers):
    if not isinstance(layers, list):
        raise ValidationError("layers/children must be arrays", model_feedback="layers/children 必须是数组")
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValidationError("layers must be objects", model_feedback="图层必须是对象")
        yield layer
        yield from _walk(layer.get("children") or [])
