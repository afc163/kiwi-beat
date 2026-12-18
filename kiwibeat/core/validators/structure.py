"""Structural checks of a whole DSL that used to fall to the final compile.

With a converter, the compile (DSL -> IR -> Lottie) failed on some broken
trees; without one (the default) nothing did, and a cyclic parent, a
dangling parent or duplicate ids were returned as success. This module checks
the tree itself, on every attempt, and raises a plain ``ValidationError``
(retried with the diagnostic, never downgraded to a warning):

- every layer, ``children`` walked recursively, is an object with a
  non-empty string ``id``, unique over the whole tree, and a ``type`` in
  ``LAYER_TYPES`` (``particle`` included: a Particle Layer may sit at the
  root, or inside its wrapper in a round-tripped edit base);
- ``children``, when present, is a list;
- ``parent``, when not null, names an existing layer; a layer nested in
  another layer's ``children`` names that layer or nothing (the parent field
  and the nesting are the same relation in this DSL); the effective parent
  (``parent`` if set, else the nesting) has no cycle. A root layer may name
  another layer as ``parent`` without being nested in it;
- ``meta.width/height/fps/duration`` are positive finite numbers; a layer's
  ``width``/``height`` are finite numbers when present; ``time_range``, when
  present, is two finite numbers with start <= end (absent means the whole
  duration, as for Particle Layers).

Each problem is kept as an (English, Chinese) pair: the message lists the
English ones, ``model_feedback`` the Chinese ones the retry sends the model.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from ..errors import ValidationError

LAYER_TYPES = ("null", "layer", "text", "particle")
# Problems named in one diagnostic; it must fit the retry feedback (600 chars).
MAX_LISTED_PROBLEMS = 6
_MAX_LABEL_CHARS = 40

_Entry = Tuple[Dict[str, Any], Optional[Dict[str, Any]], str]   # (layer, holding layer, path)
_Problem = Tuple[str, str]   # (English, Chinese for the model)


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= _MAX_LABEL_CHARS else text[:_MAX_LABEL_CHARS] + "…"


def _valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _label(layer: Dict[str, Any], path: str) -> str:
    lid = layer.get("id")
    return _short(lid) if _valid_id(lid) else path


def _walk(layers: List[Any], holder: Optional[Dict[str, Any]], path: str,
          entries: List[_Entry], problems: List[_Problem]) -> None:
    for index, layer in enumerate(layers):
        here = f"{path}[{index}]"
        if not isinstance(layer, dict):
            problems.append((f"{here} must be a layer object", f"{here} 必须是图层对象"))
            continue
        entries.append((layer, holder, here))
        if "children" not in layer:
            continue
        children = layer["children"]
        if not isinstance(children, list):
            label = _label(layer, here)
            problems.append((f"layer {label}: children must be an array ([] without children)",
                             f"图层 {label} 的 children 必须是数组（无子层时为 []）"))
            continue
        _walk(children, layer, here + ".children", entries, problems)


def _meta_problems(meta: Any) -> List[_Problem]:
    if not isinstance(meta, dict):
        return [("meta must be an object", "meta 必须是对象")]
    return [(f"meta.{key} must be a positive number (now {_short(meta.get(key))})",
             f"meta.{key} 必须是正数（当前 {_short(meta.get(key))}）")
            for key in ("width", "height", "fps", "duration")
            if not (_finite(meta.get(key)) and meta[key] > 0)]


def _cycles(entries: List[_Entry]) -> List[List[str]]:
    """Cycles of the effective parent relation (ids are unique and resolve)."""
    up: Dict[str, str] = {}
    for layer, holder, _ in entries:
        parent = layer.get("parent")
        if isinstance(parent, str):
            up[layer["id"]] = parent
        elif holder is not None:
            up[layer["id"]] = holder["id"]
    found: List[List[str]] = []
    done: set = set()
    for start in up:
        chain: List[str] = []
        node: Optional[str] = start
        while node is not None and node not in done and node not in chain:
            chain.append(node)
            node = up.get(node)
        if node is not None and node in chain:
            found.append(chain[chain.index(node):] + [node])
        done.update(chain)
    return found


def validate_dsl_structure(dsl: Any) -> None:
    """Raise ``ValidationError`` naming the structural problems of ``dsl``
    (at most ``MAX_LISTED_PROBLEMS``); see the module docstring."""
    if not isinstance(dsl, dict):
        raise ValidationError(f"the DSL must be an object (now {type(dsl).__name__})",
                              model_feedback=f"DSL 顶层必须是对象（当前 {type(dsl).__name__}）")
    problems: List[_Problem] = []
    layers = dsl.get("layers")
    entries: List[_Entry] = []
    if isinstance(layers, list):
        _walk(layers, None, "layers", entries, problems)
    else:
        problems.append(("layers must be an array", "layers 必须是数组"))
    problems.extend(_meta_problems(dsl.get("meta")))

    counts: Counter = Counter()
    for layer, _, here in entries:
        lid = layer.get("id")
        if _valid_id(lid):
            counts[lid] += 1
        else:
            problems.append((f"{here} has no id (it must be a non-empty string)",
                             f"{here} 缺少 id（必须是非空字符串）"))
    ids_ok = len(counts) == len(entries) and all(count == 1 for count in counts.values())
    for lid, count in counts.items():
        if count > 1:
            problems.append((f"layer id {_short(lid)} is used {count} times (ids must be unique)",
                             f"图层 id {_short(lid)} 出现 {count} 次（id 必须全局唯一）"))

    parents_ok = True
    for layer, holder, here in entries:
        label = _label(layer, here)
        kind = layer.get("type")
        if not isinstance(kind, str) or kind not in LAYER_TYPES:
            problems.append((f"layer {label}: type={_short(kind)} is invalid (one of {', '.join(LAYER_TYPES)})",
                             f"图层 {label} 的 type={_short(kind)} 无效（只能是 {'、'.join(LAYER_TYPES)}）"))
        parent = layer.get("parent")
        holder_id = holder.get("id") if holder is not None else None
        if parent is None:
            pass
        elif not _valid_id(parent):
            parents_ok = False
            problems.append((f"layer {label}: parent={_short(parent)} is invalid (an existing layer id, or null "
                             "without a parent)",
                             f"图层 {label} 的 parent={_short(parent)} 无效（填已有图层的 id，无父层时为 null）"))
        elif holder is not None and _valid_id(holder_id) and parent != holder_id:
            parents_ok = False
            problems.append((f"layer {label} is nested in the children of {_short(holder_id)} but its parent is "
                             f"{_short(parent)} (should be {_short(holder_id)})",
                             f"图层 {label} 嵌套在 {_short(holder_id)} 的 children 中，"
                             f"parent 却是 {_short(parent)}（应为 {_short(holder_id)}）"))
        elif parent not in counts:
            parents_ok = False
            problems.append((f"layer {label}: parent names a missing layer {_short(parent)}",
                             f"图层 {label} 的 parent 指向不存在的图层 {_short(parent)}"))
        for key in ("width", "height"):
            if key in layer and not _finite(layer[key]):
                problems.append((f"layer {label}: {key} must be a finite number (now {_short(layer[key])})",
                                 f"图层 {label} 的 {key} 必须是有限数值（当前 {_short(layer[key])}）"))
        if "time_range" in layer:
            span = layer["time_range"]
            if not (isinstance(span, list) and len(span) == 2 and all(_finite(v) for v in span)):
                problems.append((f"layer {label}: time_range must be two finite numbers [start s, end s] "
                                 f"(now {_short(span)})",
                                 f"图层 {label} 的 time_range 必须是 [起始秒, 结束秒] 两个有限数值"
                                 f"（当前 {_short(span)}）"))
            elif span[0] > span[1]:
                problems.append((f"layer {label}: time_range starts at {span[0]:g}, after its end {span[1]:g}",
                                 f"图层 {label} 的 time_range 起点 {span[0]:g} 晚于终点 {span[1]:g}"))
    if ids_ok and parents_ok:
        for cycle in _cycles(entries):
            chain = " → ".join(_short(lid) for lid in cycle)
            problems.append(("parent forms a cycle: " + chain, "parent 形成循环：" + chain))

    if problems:
        shown = problems[:MAX_LISTED_PROBLEMS]
        more = len(problems) - len(shown)
        raise ValidationError(
            "DSL structure errors: " + "; ".join(english for english, _ in shown)
            + (f"; and {more} more of the same kind" if more else "") + ".",
            model_feedback="DSL 结构错误：" + "；".join(chinese for _, chinese in shown)
            + (f"；另有 {more} 处同类问题" if more else "") + "。",
        )
