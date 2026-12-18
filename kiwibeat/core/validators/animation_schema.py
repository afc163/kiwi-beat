"""Normalize and validate animated transform properties in LLM-edited DSL."""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set, Union

from ..errors import ValidationError
from ..response_warnings import anchor_animation_unsupported_warning


_ANIM_PROPS = ("position", "rotation", "scale", "anchor", "opacity")
_CURVE_KEYS = {"t", "start", "end", "easing", "in", "out"}
_EPS = 1e-6


class _Path(NamedTuple):
    """Where a schema error is: English for the message, Chinese for the model's feedback."""

    en: str
    zh: str

    def __add__(self, suffix: str) -> "_Path":   # type: ignore[override]
        return _Path(self.en + suffix, self.zh + suffix)


def _path(where: Union[str, _Path]) -> _Path:
    return where if isinstance(where, _Path) else _Path(where, where)


def _schema_error(where: _Path, english: str, chinese: str) -> ValidationError:
    """``<where.en> <english>``; the model's diagnostic ``<where.zh> <chinese>``."""
    return ValidationError(f"{where.en} {english}", model_feedback=f"{where.zh} {chinese}")


def normalize_animation_schema(
    dsl: Dict[str, Any],
    *,
    layer_ids: Optional[Set[str]] = None,
) -> List[str]:
    """Normalize only unambiguous legacy curve aliases in place.

    Some LLM responses use ``start/end`` for time and ``from/to`` for values::

        {"start": 0, "end": 0.5, "from": [1, 1, 1], "to": [1.3, 1.3, 1]}

    The canonical DSL uses ``t`` for time and ``start/end`` for values.  The
    legacy shape is converted only when all four aliases are present and the
    two time values are numeric, so ambiguous malformed curves remain errors.
    Canonical scalar opacity endpoints are also wrapped as one-element arrays,
    matching the documented DSL representation. A missing or bare
    rotation/scale/opacity becomes its static form (``_static_identity_property``)
    and time gaps between curves are closed (``_fill_time_gaps``).

    Returns the paths of fields that were normalized.
    """
    normalized: List[str] = []
    meta = dsl.get("meta") if isinstance(dsl.get("meta"), dict) else {}
    fps = meta.get("fps")
    frame = 1.0 / float(fps) if _is_number(fps) and fps > 0 else 1.0 / 30.0
    for layer, layer_path in _iter_layers(dsl.get("layers"), "layers"):
        if layer_ids is not None and layer.get("id") not in layer_ids:
            continue
        for prop_name in _ANIM_PROPS:
            static = (None if layer.get("type") == "particle"
                      else _static_identity_property(prop_name, layer.get(prop_name)))
            if static is not None:
                layer[prop_name] = static
                normalized.append(f"{layer_path}.{prop_name}")
                continue
            prop = layer.get(prop_name)
            if not isinstance(prop, dict) or prop.get("a") is not True:
                continue
            curves = prop.get("animation")
            if not isinstance(curves, list):
                continue
            for index, curve in enumerate(curves):
                if not isinstance(curve, dict):
                    continue
                curve_path = f"{layer_path}.{prop_name}.animation[{index}]"
                if (
                    "t" not in curve
                    and "from" in curve
                    and "to" in curve
                    and _is_number(curve.get("start"))
                    and _is_number(curve.get("end"))
                ):
                    start_time = curve.pop("start")
                    end_time = curve.pop("end")
                    start_value = curve.pop("from")
                    end_value = curve.pop("to")
                    curve["t"] = [start_time, end_time]
                    curve["start"] = start_value
                    curve["end"] = end_value
                    normalized.append(curve_path)

                if prop_name == "opacity":
                    for endpoint in ("start", "end"):
                        if _is_number(curve.get(endpoint)):
                            curve[endpoint] = [curve[endpoint]]
                            normalized.append(f"{curve_path}.{endpoint}")
            filled = _fill_time_gaps(curves, frame)
            normalized.extend(f"{layer_path}.{prop_name}.animation[{i}].t" for i in filled)
    return normalized


# Identity value of a transform property the model left out or wrote bare.
# position and anchor have no safe default (they depend on the asset and the
# requested layout) and are never filled here.
_IDENTITY_DEFAULTS = {"rotation": [0, 0, 0], "scale": [1, 1, 1], "opacity": 1}


def _static_identity_property(prop_name: str, prop: Any) -> Optional[Dict[str, Any]]:
    """Static property for an unambiguous non-object value, else ``None``.

    A model answer with a non-object rotation ("rotation must be an object") can fail
    every attempt when the retry repeats it. Only shapes with a single reading
    are converted:

    - missing (or ``null``) rotation/scale/opacity -> the identity value;
    - rotation as a bare number ``v`` -> ``[0, 0, v]`` (Z, the only 2D axis);
    - rotation/scale as a bare ``[x, y, z]`` list -> that value;
    - opacity as a bare number in [0, 1] -> that value.
    """
    if isinstance(prop, dict) or prop_name not in _IDENTITY_DEFAULTS:
        return None
    if prop is None:
        value: Any = _IDENTITY_DEFAULTS[prop_name]
    elif prop_name == "rotation" and _is_number(prop):
        value = [0, 0, prop]
    elif (prop_name in ("rotation", "scale") and isinstance(prop, list) and len(prop) == 3
          and all(_is_number(v) for v in prop)):
        value = list(prop)
    elif prop_name == "opacity" and _is_number(prop) and 0.0 <= float(prop) <= 1.0:
        value = prop
    else:
        return None
    return {"a": False, "value": list(value) if isinstance(value, list) else value}


def _fill_time_gaps(curves: List[Any], frame: float) -> List[int]:
    """Close time gaps between adjacent curves in place; return new curve indices.

    A time gap ("opacity.animation[1].t does not start where the previous curve ends") can fail every
    attempt when the retry repeats the same answer. A gap reads as "hold
    the previous end value until the next curve starts": a gap longer than
    one frame gets a hold curve; a shorter one stretches the previous curve
    to meet the next. Overlapping curves have no single reading and are left
    for ``validate_animation_schema`` to report, as are malformed curves.
    """
    if len(curves) < 2 or not all(_timed_curve(c) for c in curves):
        return []
    out = [curves[0]]
    added: List[int] = []
    for curve in curves[1:]:
        prev = out[-1]
        gap = float(curve["t"][0]) - float(prev["t"][1])
        if gap > _EPS:
            if gap > frame + _EPS:
                added.append(len(out))
                out.append({
                    "t": [prev["t"][1], curve["t"][0]],
                    "start": list(prev["end"]),
                    "end": list(prev["end"]),
                    "easing": [0, 0, 1, 1],
                })
            else:
                prev["t"] = [prev["t"][0], curve["t"][0]]
                added.append(len(out) - 1)
        out.append(curve)
    curves[:] = out
    return added


def _timed_curve(curve: Any) -> bool:
    if not isinstance(curve, dict):
        return False
    t = curve.get("t")
    if not (isinstance(t, list) and len(t) == 2 and all(_is_number(x) for x in t)
            and float(t[1]) > float(t[0])):
        return False
    return isinstance(curve.get("end"), list) and bool(curve["end"])


def bridge_value_jumps(
    dsl: Dict[str, Any],
    *,
    layer_ids: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """Turn an instant value jump between adjacent curves into a 1-frame bridge.

    Models often write a loop restart as two back-to-back curves whose values do
    not meet (a ripple grows 0.5 -> 1.5, the next curve starts again at 0.5).
    Neither renderer can show that jump: lottie-web drops the first curve and GE
    drops the second. Inserting a linear 1-frame curve from the previous end to
    the next start renders the intended instant restart in both.

    Only curves whose times already meet are touched; time gaps, malformed
    curves and curves too short to give up one frame are left for
    ``validate_animation_schema`` to report. Returns one report per bridge.
    """
    meta = dsl.get("meta") if isinstance(dsl.get("meta"), dict) else {}
    fps = meta.get("fps")
    fps = float(fps) if _is_number(fps) and fps > 0 else 30.0
    frame = 1.0 / fps
    reports: List[Dict[str, Any]] = []
    try:
        entries = list(_iter_layers(dsl.get("layers"), "layers"))
    except ValidationError:
        return reports
    for layer, _ in entries:
        if layer_ids is not None and layer.get("id") not in layer_ids:
            continue
        for prop_name in _ANIM_PROPS:
            prop = layer.get(prop_name)
            if not isinstance(prop, dict) or prop.get("a") is not True:
                continue
            curves = prop.get("animation")
            if not isinstance(curves, list) or len(curves) < 2:
                continue
            if not all(_bridgeable_curve(curve) for curve in curves):
                continue
            out = [curves[0]]
            for curve in curves[1:]:
                prev = out[-1]
                t_join = float(prev["t"][1])
                if (abs(t_join - float(curve["t"][0])) > _EPS
                        or _numeric_lists_equal(prev["end"], curve["start"])
                        or len(prev["end"]) != len(curve["start"])):
                    out.append(curve)
                    continue
                if t_join - float(prev["t"][0]) > 2 * frame + _EPS:
                    bridge_t = [round(t_join - frame, 6), t_join]
                    prev["t"] = [prev["t"][0], bridge_t[0]]
                elif float(curve["t"][1]) - t_join > 2 * frame + _EPS:
                    bridge_t = [t_join, round(t_join + frame, 6)]
                    curve["t"] = [bridge_t[1], curve["t"][1]]
                else:
                    out.append(curve)
                    continue
                out.append({
                    "t": bridge_t,
                    "start": list(prev["end"]),
                    "end": list(curve["start"]),
                    "easing": [0, 0, 1, 1],
                })
                out.append(curve)
                reports.append({
                    "layer_id": layer.get("id"),
                    "property": prop_name,
                    "at": t_join,
                    "from": list(prev["end"]),
                    "to": list(curve["start"]),
                })
            prop["animation"] = out
    return reports


def _bridgeable_curve(curve: Any) -> bool:
    if not isinstance(curve, dict) or "in" in curve or "out" in curve:
        return False
    t = curve.get("t")
    if not (isinstance(t, list) and len(t) == 2 and all(_is_number(x) for x in t)):
        return False
    return all(
        isinstance(curve.get(key), list) and curve[key]
        and all(_is_number(x) for x in curve[key])
        for key in ("start", "end")
    )


def validate_animation_schema(
    dsl: Dict[str, Any],
    *,
    layer_ids: Optional[Set[str]] = None,
    anchor_base: Optional[Dict[str, Any]] = None,
) -> None:
    """Validate the canonical transform-property and animation-curve schema.

    An ``anchor`` animation whose value changes is an error too
    (``reject_anchor_motion``): design-bridge plays the anchor static.
    ``anchor_base`` (an edit's base DSL) allows it on the layers whose base
    version already had one.
    """
    meta = dsl.get("meta")
    if not isinstance(meta, dict):
        raise ValidationError("DSL.meta must be an object", model_feedback="DSL.meta 必须是对象")
    duration = meta.get("duration")
    if not _is_number(duration) or duration <= 0:
        raise ValidationError("DSL.meta.duration must be positive", model_feedback="DSL.meta.duration 必须为正数")
    duration = float(duration)

    for layer, layer_path in _iter_layers(dsl.get("layers"), "layers"):
        if layer_ids is not None and layer.get("id") not in layer_ids:
            continue
        layer_label = str(layer.get("id") or layer_path)
        for prop_name in _ANIM_PROPS:
            prop_path = _Path(f"layer {layer_label} {prop_name}", f"图层 {layer_label} 的 {prop_name}")
            prop = layer.get(prop_name)
            if not isinstance(prop, dict):
                raise _schema_error(prop_path, "must be an object", "必须是对象")
            if not isinstance(prop.get("a"), bool):
                raise _schema_error(prop_path + ".a", "must be a boolean", "必须是布尔值")

            if prop["a"] is False:
                if "value" not in prop:
                    raise _schema_error(prop_path, "needs value when a=false", "在 a=false 时必须包含 value")
                if "animation" in prop:
                    raise _schema_error(prop_path, "must not have animation when a=false",
                                        "在 a=false 时禁止包含 animation")
                _validate_property_value(prop["value"], prop_name, prop_path + ".value")
                continue

            if "value" in prop:
                raise _schema_error(prop_path, "must not have value when a=true", "在 a=true 时禁止包含 value")
            curves = prop.get("animation")
            if not isinstance(curves, list) or not curves:
                raise _schema_error(prop_path + ".animation", "must be a non-empty array", "必须是非空数组")
            _validate_curves(curves, prop_name, prop_path, duration)
    # After the schema checks: the curves are well formed here.
    reject_anchor_motion(dsl, layer_ids=layer_ids, base=anchor_base)


def reject_anchor_motion(
    dsl: Dict[str, Any],
    *,
    layer_ids: Optional[Set[str]] = None,
    base: Optional[Dict[str, Any]] = None,
) -> None:
    """Raise ``ValidationError`` when a layer's anchor animation changes value.

    design-bridge, the public converter, freezes an animated anchor at its
    first value (warning P015), so that motion would not play: the model has
    to write it with position / rotation / scale. An animation whose
    segments all hold one value is no error (it plays as that value). With
    ``base`` (an edit's base DSL) a layer whose base version (same id)
    already had a changing anchor animation keeps its own; only one the
    edit introduced is an error (``anchor_motion_warnings`` reports the kept ones).
    """
    moving = anchor_motion_layer_ids(dsl, layer_ids=layer_ids)
    if base is not None:
        inherited = set(anchor_motion_layer_ids(base, ids_only=True))
        moving = [label for label in moving if label not in inherited]
    if not moving:
        return
    shown = ", ".join(moving[:10]) + (f" and {len(moving) - 10} more" if len(moving) > 10 else "")
    shown_zh = "、".join(moving[:10]) + (f" 等 {len(moving)} 个" if len(moving) > 10 else "")
    english = (f"anchor animation is not supported: the anchor of layer(s) {shown} changes over time; "
               "design-bridge plays the anchor static at its first value, so write that motion with "
               "position, rotation or scale")
    if base is not None:
        english += " (the base DSL has no anchor animation on these layers)"
    origin = "在编辑结果里新增了" if base is not None else "写成了"
    raise ValidationError(
        english,
        model_feedback=(
            f"图层 {shown_zh} 的 anchor {origin}随时间变化的动画"
            + ("（基底 DSL 中这些图层的 anchor 没有动画）" if base is not None else "")
            + "。anchor 只能是静态值 {\"a\": false, \"value\": [x, y, z]}：转换器（design-bridge）只取 anchor 的"
            "第一个值，anchor 动画不会播放。请改用 position / rotation / scale 表达这段运动，anchor 保持静态。"
        ),
    )


def anchor_motion_layer_ids(
    dsl: Dict[str, Any],
    *,
    layer_ids: Optional[Set[str]] = None,
    ids_only: bool = False,
) -> List[str]:
    """Layers whose ``anchor`` is animated with a value that changes, in
    document order: their id, else their path (``layers[0].children[1]``);
    ``ids_only`` leaves out layers without a string id. Never raises
    (unreadable values count as changing)."""
    labels: List[str] = []
    try:
        entries = list(_iter_layers(dsl.get("layers"), "layers"))
    except ValidationError:
        return labels
    for layer, layer_path in entries:
        layer_id = layer.get("id")
        if layer_ids is not None and layer_id not in layer_ids:
            continue
        if not _anchor_moves(layer.get("anchor")):
            continue
        if isinstance(layer_id, str) and layer_id:
            labels.append(layer_id)
        elif not ids_only:
            labels.append(layer_path)
    return labels


def anchor_motion_warnings(
    dsl: Dict[str, Any],
    *,
    stage: str,
    layer_ids: Optional[Set[str]] = None,
) -> List[Dict[str, Any]]:
    """The caller-facing warning for the changing anchor animations ``dsl``
    still has (an edit's, which ``reject_anchor_motion`` let through because
    the base had them); ``[]`` when there are none."""
    moving = anchor_motion_layer_ids(dsl, layer_ids=layer_ids)
    return [anchor_animation_unsupported_warning(moving, stage=stage)] if moving else []


def _anchor_moves(prop: Any) -> bool:
    """``prop`` is an animated anchor whose curve endpoints are not all equal."""
    if not isinstance(prop, dict) or prop.get("a") is not True:
        return False
    curves = prop.get("animation")
    if not isinstance(curves, list):
        return False
    first: Any = None
    for curve in curves:
        if not isinstance(curve, dict):
            continue
        for key in ("start", "end"):
            value = curve.get(key)
            if first is None:
                first = value
                continue
            try:
                if not _numeric_lists_equal(first, value):
                    return True
            except (TypeError, ValueError):
                return True
    return False


def _validate_curves(
    curves: List[Any],
    prop_name: str,
    prop_path: Union[str, _Path],
    duration: float,
) -> None:
    previous: Optional[Dict[str, Any]] = None
    for index, curve in enumerate(curves):
        path = _path(prop_path) + f".animation[{index}]"
        if not isinstance(curve, dict):
            raise _schema_error(path, "must be an object", "必须是对象")

        unknown = set(curve) - _CURVE_KEYS
        if unknown:
            raise _schema_error(path, f"has unknown fields {sorted(unknown)}", f"包含非法字段 {sorted(unknown)}")
        missing = {"t", "start", "end", "easing"} - set(curve)
        if missing:
            raise _schema_error(path, f"is missing required fields {sorted(missing)}",
                                f"缺少必填字段 {sorted(missing)}")

        _validate_numeric_list(curve["t"], 2, path + ".t")
        start_time, end_time = (float(curve["t"][0]), float(curve["t"][1]))
        if start_time < -_EPS or end_time > duration + _EPS:
            raise ValidationError(f"{path.en}.t={curve['t']} is outside [0,{duration:g}]",
                                  model_feedback=f"{path.zh}.t={curve['t']} 超出 [0,{duration:g}]")
        if end_time - start_time <= _EPS:
            raise _schema_error(path + ".t", "must start before it ends", "起始时间必须小于结束时间")

        _validate_property_value(curve["start"], prop_name, path + ".start", animated=True)
        _validate_property_value(curve["end"], prop_name, path + ".end", animated=True)
        _validate_numeric_list(curve["easing"], 4, path + ".easing")
        if not (0.0 <= float(curve["easing"][0]) <= 1.0):
            raise _schema_error(path + ".easing", "x1 must be within [0,1]", "的 x1 必须在 [0,1] 内")
        if not (0.0 <= float(curve["easing"][2]) <= 1.0):
            raise _schema_error(path + ".easing", "x2 must be within [0,1]", "的 x2 必须在 [0,1] 内")

        for tangent_name in ("in", "out"):
            if tangent_name not in curve:
                continue
            if prop_name != "position":
                raise _schema_error(path + f".{tangent_name}", "is only allowed on position animations",
                                    "仅 position 动画允许使用")
            _validate_numeric_list(curve[tangent_name], 3, path + f".{tangent_name}")

        if previous is not None:
            prev_end_time = float(previous["t"][1])
            if abs(prev_end_time - start_time) > _EPS:
                raise _schema_error(path + ".t", "does not start where the previous curve ends",
                                    "与前一段时间不连续")
            if not _numeric_lists_equal(previous["end"], curve["start"]):
                raise _schema_error(path + ".start", "does not equal the previous curve's end",
                                    "与前一段 end 不连续")
        previous = curve


def _validate_property_value(
    value: Any,
    prop_name: str,
    path: _Path,
    *,
    animated: bool = False,
) -> None:
    if prop_name == "opacity" and not animated:
        if not _is_number(value):
            raise _schema_error(path, "must be a number", "必须是数值")
        if not 0.0 <= float(value) <= 1.0:
            raise _schema_error(path, "must be within [0,1]", "必须在 [0,1] 内")
        return
    expected = 1 if prop_name == "opacity" else 3
    _validate_numeric_list(value, expected, path)
    if prop_name == "opacity" and not 0.0 <= float(value[0]) <= 1.0:
        raise _schema_error(path + "[0]", "must be within [0,1]", "必须在 [0,1] 内")


def _validate_numeric_list(value: Any, length: int, path: _Path) -> None:
    if not isinstance(value, list) or len(value) != length:
        raise _schema_error(path, f"must be an array of length {length}", f"必须是长度为 {length} 的数组")
    if not all(_is_number(item) and math.isfinite(float(item)) for item in value):
        raise _schema_error(path, "must hold finite numbers only", "必须只包含有限数值")


def _numeric_lists_equal(left: Any, right: Any) -> bool:
    if not isinstance(left, list) or not isinstance(right, list) or len(left) != len(right):
        return False
    return all(abs(float(a) - float(b)) <= _EPS for a, b in zip(left, right))


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _iter_layers(
    layers: Any,
    path: str,
) -> Iterable[tuple[Dict[str, Any], str]]:
    if not isinstance(layers, list):
        raise ValidationError(f"{path} must be an array", model_feedback=f"{path} 必须是数组")
    for index, layer in enumerate(layers):
        layer_path = f"{path}[{index}]"
        if not isinstance(layer, dict):
            raise ValidationError(f"{layer_path} must be an object", model_feedback=f"{layer_path} 必须是对象")
        yield layer, layer_path
        children = layer.get("children", [])
        if children is None:
            children = []
        yield from _iter_layers(children, f"{layer_path}.children")
