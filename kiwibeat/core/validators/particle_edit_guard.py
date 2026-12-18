"""Keep Particle Layers of an edit base unchanged.

A base that came back from the converter (design-bridge) carries each particle
as a pair: an outer ``type: "null"`` wrapper named like the particle, with the
``type: "particle"`` layer as its child. Write-back matches by id and
parent/child relation (a removed, renamed or re-parented wrapper deletes the
particle downstream), and stacking follows the wrapper's ``position`` z. A
base that is our own un-round-tripped output has the particle at the root with
no wrapper.

Edits never change a particle: the pair is restored from the base and only
the wrapper's position z may differ. Callers use this module only when the
base contains a Particle Layer, so particle-free edits are unaffected.
"""

from __future__ import annotations

import copy
import math
from typing import Any, Dict, Iterator, List, Mapping, Optional, Set, Tuple

from ...prompts.particle_text import PROMPT_LINE_BARE, PROMPT_LINE_WRAPPED  # model-facing notes for edit_dsl
from ..errors import EditError, ValidationError
from ..response_warnings import particle_edit_ignored_warning

# Tree parent key of a layer whose parent has no usable id (never equals a real id or the root).
_ANONYMOUS = object()

# (layer, tree parent key: id / None for root / _ANONYMOUS, sibling list)
_Entry = Tuple[Dict[str, Any], Any, List[Any]]


def _sid(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value else None


def _walk(layers: Any, parent: Optional[Dict[str, Any]] = None) -> Iterator[Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[Any]]]:
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        yield layer, parent, layers
        yield from _walk(layer.get("children"), layer)


def _entries(layers: Any) -> List[_Entry]:
    return [(layer, None if parent is None else (_sid(parent.get("id")) or _ANONYMOUS), siblings)
            for layer, parent, siblings in _walk(layers)]


def has_particle_layers(dsl: Any) -> bool:
    """True when any layer at any depth has ``type == "particle"``."""
    return isinstance(dsl, Mapping) and any(
        layer.get("type") == "particle" for layer, _, _ in _walk(dsl.get("layers")))


def ordinary_layer_ids(dsl: Mapping[str, Any]) -> Set[str]:
    """Ids of every layer that is not a Particle Layer (validators' ``layer_ids``)."""
    return {layer["id"] for layer, _, _ in _walk(dsl.get("layers"))
            if layer.get("type") != "particle" and isinstance(layer.get("id"), str)}


def particle_free_projection(dsl: Mapping[str, Any]) -> Tuple[Dict[str, Any], Set[str]]:
    """Deep copy of *dsl* without Particle Layers at any depth, plus their ids.

    Recursive counterpart of ``particle_contract.ordinary_projection`` (which
    removes root Particle Layers only) for the IR/Lottie compile check.
    """
    roots = dsl.get("layers")
    if not isinstance(roots, list):
        raise ValidationError("DSL layers must be an array", model_feedback="DSL layers 必须是数组")
    removed = {str(layer.get("id")) for layer, _, _ in _walk(roots) if layer.get("type") == "particle"}

    def strip(layers: List[Any]) -> List[Any]:
        kept: List[Any] = []
        for layer in layers:
            if isinstance(layer, dict):
                if layer.get("type") == "particle":
                    continue
                if _sid(layer.get("parent")) in removed:
                    raise ValidationError(f"layer {layer.get('id')} cannot have a Particle Layer as parent",
                                          model_feedback=f"图层 {layer.get('id')} 不能以粒子图层为父层")
                if isinstance(layer.get("children"), list):
                    layer = dict(layer, children=strip(layer["children"]))
            kept.append(layer)
        return kept

    projected = copy.deepcopy({key: value for key, value in dsl.items() if key != "layers"})
    projected["layers"] = copy.deepcopy(strip(roots))
    return projected, removed


def prompt_line(base: Mapping[str, Any]) -> str:
    """Edit prompt note for a particle base; empty when the base has none."""
    wrapped = bare = False
    for layer, parent, _ in _walk(base.get("layers") if isinstance(base, Mapping) else None):
        if layer.get("type") == "particle":
            if parent is not None and parent.get("type") == "null":
                wrapped = True
            else:
                bare = True
    if wrapped:
        return PROMPT_LINE_WRAPPED
    return PROMPT_LINE_BARE if bare else ""


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _initial_z(position: Any) -> Optional[float]:
    """z that sets the stacking: the static value, else the first keyframe's start."""
    if not isinstance(position, Mapping):
        return None
    if position.get("a") is True:
        curves = position.get("animation")
        first = curves[0] if isinstance(curves, list) and curves else None
        point = first.get("start") if isinstance(first, Mapping) else None
    else:
        point = position.get("value")
    if isinstance(point, list) and len(point) >= 3 and _number(point[2]):
        return point[2]
    return None


def with_z_from(base_position: Any, model_position: Any) -> Any:
    """*base_position* (x, y, static/animated shape) carrying the model's z.

    An animated base moves every keyframe's z by the same amount.
    """
    result = copy.deepcopy(base_position)
    base_z, model_z = _initial_z(base_position), _initial_z(model_position)
    if base_z is None or model_z is None or model_z == base_z:
        return result
    if result.get("a") is True:
        delta = model_z - base_z
        for curve in result["animation"]:
            for key in ("start", "end"):
                point = curve.get(key) if isinstance(curve, dict) else None
                if isinstance(point, list) and len(point) >= 3 and _number(point[2]):
                    moved = point[2] + delta
                    point[2] = round(moved, 6) if isinstance(moved, float) else moved
    else:
        result["value"][2] = model_z
    return result


class ParticleEditGuard:
    """Particle Layers of one edit base and their wrappers, as deep copies."""

    def __init__(self, base: Mapping[str, Any]) -> None:
        self.particles: Dict[str, Dict[str, Any]] = {}
        self.wrappers: Dict[str, Dict[str, Any]] = {}
        self.wrapper_of: Dict[str, Optional[str]] = {}
        # Tree parent of each protected unit (the wrapper, or an unwrapped particle); None = root.
        self.container_of: Dict[str, Any] = {}
        # Base sibling ids around each protected unit, to put a dropped unit back in place.
        self.sibling_order: Dict[str, List[Any]] = {}

        walked = list(_walk(base.get("layers")))
        parent_key = {id(layer): key for (layer, key, _) in _entries(base.get("layers"))}
        for layer, parent, siblings in walked:
            if layer.get("type") != "particle":
                continue
            pid = _sid(layer.get("id"))
            if pid is None or pid in self.particles:
                raise EditError("Particle Layer ids of the base DSL must be non-empty, unique strings")
            if layer.get("children"):
                raise EditError(f"Particle Layer {pid} of the base DSL must not have children")
            self.particles[pid] = copy.deepcopy(layer)
            if parent is not None and parent.get("type") == "null":
                wid = _sid(parent.get("id"))
                if wid is None:
                    raise EditError(f"the wrapper group of Particle Layer {pid} in the base DSL has no id")
                self.wrapper_of[pid] = wid
                if wid not in self.wrappers:
                    self.wrappers[wid] = copy.deepcopy(parent)
                    self.container_of[wid] = parent_key[id(parent)]
                    self.sibling_order[wid] = next(
                        [s.get("id") for s in sibs if isinstance(s, dict)]
                        for candidate, _, sibs in walked if candidate is parent)
            else:
                self.wrapper_of[pid] = None
                self.container_of[pid] = parent_key[id(layer)]
                self.sibling_order[pid] = [s.get("id") for s in siblings if isinstance(s, dict)]
        for layer, _, _ in walked:
            if layer.get("type") != "particle" and _sid(layer.get("parent")) in self.particles:
                raise EditError(f"layer {layer.get('id')} of the base DSL cannot have a Particle Layer as parent")

    @property
    def protected_ids(self) -> Set[str]:
        return set(self.particles) | set(self.wrappers)

    # ------------------------------------------------------------- edit_dsl

    def restore(self, edited: Dict[str, Any], *, stage: str = "validate_dsl") -> List[Dict[str, Any]]:
        """Put every base particle pair back into *edited* (in place).

        Raises ``ValidationError`` (the model retries) when the output adds a
        Particle Layer, hangs a layer under one, or moves, renames or
        re-parents a pair. A pair the model dropped is reinserted at its base
        place. Returns ``particle_edit_ignored`` warnings for every particle
        whose pair differed from the base (apart from the wrapper's z).
        """
        roots = edited.get("layers")
        if not isinstance(roots, list):
            raise ValidationError("DSL layers must be an array", model_feedback="DSL layers 必须是数组")
        entries = _entries(roots)
        index: Dict[str, List[_Entry]] = {}
        for entry in entries:
            lid = _sid(entry[0].get("id"))
            if lid is not None:
                index.setdefault(lid, []).append(entry)

        members = {
            wid: {_sid(c.get("id")) for c in wrapper.get("children") or [] if isinstance(c, dict)} - {None}
            for wid, wrapper in self.wrappers.items()
        }
        for layer, _, _ in entries:
            lid = _sid(layer.get("id"))
            if layer.get("type") == "particle":
                if lid not in self.particles:
                    raise ValidationError(
                        f"the edit added Particle Layer {layer.get('id')}; edits cannot add type=particle layers",
                        model_feedback=f"编辑结果新增了粒子图层 {layer.get('id')}；编辑不能新增 type=particle 图层")
                if layer.get("children"):
                    raise ValidationError(f"Particle Layer {lid} must not have children",
                                          model_feedback=f"粒子图层 {lid} 下不能有子图层")
            parent = _sid(layer.get("parent"))
            if parent in self.particles and lid != parent:
                raise ValidationError(f"layer {layer.get('id')} cannot have Particle Layer {parent} as parent",
                                      model_feedback=f"图层 {layer.get('id')} 不能以粒子图层 {parent} 为父层")
            if parent in members and lid not in members[parent]:
                raise ValidationError(f"layer {layer.get('id')} cannot go into the particle wrapper group {parent}",
                                      model_feedback=f"图层 {layer.get('id')} 不能放进粒子外层编组 {parent}")
        for lid in self.protected_ids:
            if len(index.get(lid, ())) > 1:
                raise ValidationError(f"layer id {lid} is duplicated in the edit result",
                                      model_feedback=f"编辑结果的图层 id {lid} 重复")

        warnings: List[Dict[str, Any]] = []
        for wid, base_wrapper in self.wrappers.items():
            pids = [pid for pid, owner in self.wrapper_of.items() if owner == wid]
            found = index.get(wid)
            if found:
                reason = self._restore_wrapper(found[0], base_wrapper, pids, index, members[wid])
            else:
                self._reinsert_wrapper(roots, index, wid, base_wrapper, pids)
                reason = "reinserted"
            if reason:
                warnings += [particle_edit_ignored_warning(pid, stage=stage, reason=reason, wrapper_id=wid)
                             for pid in pids]
        for pid, base_particle in self.particles.items():
            if self.wrapper_of[pid] is not None:
                continue
            found = index.get(pid)
            container = self.container_of[pid]
            if found:
                layer, parent_key, _ = found[0]
                if parent_key != container:
                    raise ValidationError(f"Particle Layer {pid} cannot move or go into a new group",
                                          model_feedback=f"粒子图层 {pid} 不能移动或放进新的编组")
                if layer == base_particle:
                    continue
                layer.clear()
                layer.update(copy.deepcopy(base_particle))
                reason = "restored"
            else:
                _insert_in_base_order(_container_list(roots, index, container, pid),
                                      copy.deepcopy(base_particle), self.sibling_order[pid])
                reason = "reinserted"
            warnings.append(particle_edit_ignored_warning(pid, stage=stage, reason=reason))
        return warnings

    def _restore_wrapper(
        self, found: _Entry, base_wrapper: Dict[str, Any], pids: List[str],
        index: Dict[str, List[_Entry]], members: Set[Any],
    ) -> Optional[str]:
        layer, parent_key, _ = found
        wid = base_wrapper["id"]
        if layer.get("type") != "null":
            raise ValidationError(f"the particle wrapper group {wid} must keep type null",
                                  model_feedback=f"粒子外层编组 {wid} 的 type 必须保持 null")
        if parent_key != self.container_of[wid]:
            raise ValidationError(f"the particle wrapper group {wid} cannot change its parent or go into a new group",
                                  model_feedback=f"粒子外层编组 {wid} 不能改变父子关系或放进新的编组")
        children = layer.get("children") if isinstance(layer.get("children"), list) else []
        for child in children:
            cid = _sid(child.get("id")) if isinstance(child, dict) else None
            if cid not in members:
                raise ValidationError(f"layer {cid} cannot go into the particle wrapper group {wid}",
                                      model_feedback=f"图层 {cid} 不能放进粒子外层编组 {wid}")
        for pid in pids:
            hits = index.get(pid)
            if hits and hits[0][1] != wid:
                raise ValidationError(f"Particle Layer {pid} must stay in its wrapper group {wid}",
                                      model_feedback=f"粒子图层 {pid} 必须留在外层编组 {wid} 里")

        restored = copy.deepcopy(base_wrapper)
        restored["position"] = with_z_from(base_wrapper.get("position"), layer.get("position"))
        # Ordinary members keep the model's edit; Particle Layers come from the base.
        kept = [copy.deepcopy(self.particles[child["id"]]) if child["id"] in self.particles else child
                for child in children]
        base_order = [c.get("id") for c in base_wrapper.get("children") or [] if isinstance(c, dict)]
        for pid in pids:
            if not index.get(pid):
                _insert_in_base_order(kept, copy.deepcopy(self.particles[pid]), base_order)
        restored["children"] = kept
        if layer == restored:
            return None
        reason = "restored" if all(index.get(pid) for pid in pids) else "reinserted"
        layer.clear()
        layer.update(restored)
        return reason

    def _reinsert_wrapper(
        self, roots: List[Any], index: Dict[str, List[_Entry]], wid: str,
        base_wrapper: Dict[str, Any], pids: List[str],
    ) -> None:
        container = self.container_of[wid]
        for pid in pids:
            hits = index.get(pid)
            if not hits:
                continue
            layer, parent_key, siblings = hits[0]
            # A bare particle left where the wrapper was (or at the root) gives
            # way to the restored pair; anywhere else it was moved.
            if parent_key not in (None, container):
                raise ValidationError(
                    f"Particle Layer {pid} cannot go into a new group; its wrapper group {wid} must keep its id "
                    "and parent",
                    model_feedback=f"粒子图层 {pid} 不能放进新的编组；外层编组 {wid} 必须保留原 id 和父子关系")
            siblings[:] = [s for s in siblings if s is not layer]
        restored = copy.deepcopy(base_wrapper)
        # Ordinary members the model moved elsewhere stay there (no duplicate ids).
        restored["children"] = [c for c in restored.get("children") or []
                                if not isinstance(c, dict) or _sid(c.get("id")) in self.particles
                                or _sid(c.get("id")) not in index]
        _insert_in_base_order(_container_list(roots, index, container, wid),
                              restored, self.sibling_order[wid])

    # ---------------------------------------------------------- edit_layers

    def restore_wrapper_targets(
        self, result: Dict[str, Any], edited: Dict[str, Any], target_ids: Set[str],
        *, stage: str = "validate_dsl",
    ) -> List[Dict[str, Any]]:
        """Targeted wrappers keep only the model's position z (in place on *result*)."""
        warnings: List[Dict[str, Any]] = []
        targets = sorted(set(target_ids) & set(self.wrappers))
        if not targets:
            return warnings
        current = {_sid(layer.get("id")): layer for layer, _, _ in _walk(result.get("layers"))}
        model = {_sid(layer.get("id")): layer for layer, _, _ in _walk(edited.get("layers"))}
        for wid in targets:
            layer = current.get(wid)
            if layer is None:
                continue
            base_wrapper = self.wrappers[wid]
            restored = copy.deepcopy(base_wrapper)
            restored["position"] = with_z_from(
                base_wrapper.get("position"), (model.get(wid) or {}).get("position"))
            if layer == restored:
                continue
            layer.clear()
            layer.update(restored)
            warnings += [particle_edit_ignored_warning(pid, stage=stage, reason="restored", wrapper_id=wid)
                         for pid, owner in self.wrapper_of.items() if owner == wid]
        return warnings


def _container_list(
    roots: List[Any], index: Dict[str, List[_Entry]], container: Any, lid: str,
) -> List[Any]:
    if container is None:
        return roots
    hits = index.get(container) if isinstance(container, str) else None
    if not hits:
        raise ValidationError(f"the group {container} that held layer {lid} was deleted, so the Particle Layer "
                              "cannot be kept",
                              model_feedback=f"图层 {lid} 原来所在的编组 {container} 被删除，无法保留粒子图层")
    parent = hits[0][0]
    if not isinstance(parent.get("children"), list):
        parent["children"] = []
    return parent["children"]


def _insert_in_base_order(siblings: List[Any], layer: Dict[str, Any], base_order: List[Any]) -> None:
    """Insert *layer* right after its nearest preceding base sibling still present."""
    lid = layer.get("id")
    position = base_order.index(lid) if lid in base_order else len(base_order)
    present = {_sid(s.get("id")): i for i, s in enumerate(siblings) if isinstance(s, dict)}
    for previous in reversed(base_order[:position]):
        key = _sid(previous)
        if key is not None and key in present:
            siblings.insert(present[key] + 1, layer)
            return
    siblings.insert(0, layer)
