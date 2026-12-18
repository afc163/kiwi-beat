"""Validate inline SVG assets (source=llm_svg).

Set ``allow_mixed=True`` when other layers may use ``source=user`` (mixed mode):
those will be skipped here and validated by ``user_assets.validate_user_assets``.

The SVG text is model output, checked as XML rather than by substring:
``<!DOCTYPE`` / ``<!ENTITY`` and processing instructions are refused before
parsing (so no entity is ever expanded), then the stdlib parser reads it; the
root must be ``<svg>`` in the SVG namespace, every element and attribute must
be on the whitelists below, event attributes are refused, and the only
references allowed are same-document ones (``href="#id"``, ``url(#id)``). A
violation raises (the model rewrites it); nothing is stripped. Prohibited
content raises ``SvgPatternError``; a malformed asset raises
``ValidationError``.

Whitelist: the 13 elements the prompts allow, ``text`` (the prompts' own
examples use it), the elements the design-bridge probes rendered in Lottie
and GE (``use``, ``clipPath``, ``mask``, ``filter`` with ``feGaussianBlur``),
``tspan`` and the non-rendering ``title``/``desc``. Never ``script``,
``style``, ``foreignObject``, ``image``, ``a``, ``animate*``, ``set``.
``data:`` URLs are refused too: real outputs never use them and the only
element that would carry one (``image``) is not allowed. ``inline_svg``
applies the same attribute rules to caller SVGs with a wider element list
and then runs this check, so a restored asset always passes here.

A root ``<svg>`` without the SVG namespace renders blank in browsers (Lottie
web, GE) although the rasteriser of a Lottie converter may still draw it:
``add_svg_namespace`` adds ``xmlns`` in place before this check runs (a safe,
deterministic repair: an un-namespaced SVG has no other meaning), and this
check rejects a root that still has none.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..errors import SvgPatternError, ValidationError

SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_XML_NS = "http://www.w3.org/XML/1998/namespace"

ALLOWED_ELEMENTS = (
    "svg", "g", "defs", "use", "title", "desc",
    "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan",
    "linearGradient", "radialGradient", "stop",
    "clipPath", "mask", "filter", "feGaussianBlur",
)
_ALLOWED_ELEMENTS = frozenset(ALLOWED_ELEMENTS)
# Geometry and presentation attributes of the elements above (SVG 1.1 / 2).
_ALLOWED_ATTRIBUTES = frozenset({
    # structure
    "id", "class", "style", "transform", "viewBox", "preserveAspectRatio", "version", "baseProfile",
    "x", "y", "width", "height", "href", "lang", "overflow",
    # shapes
    "d", "cx", "cy", "r", "rx", "ry", "x1", "y1", "x2", "y2", "points", "pathLength",
    # paint
    "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap",
    "stroke-linejoin", "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset", "opacity", "color",
    "display", "visibility", "paint-order", "vector-effect", "shape-rendering", "color-interpolation",
    "color-interpolation-filters", "mix-blend-mode",
    # gradients
    "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "spreadMethod",
    "fx", "fy", "fr",
    # clipping, masking, filters
    "clip-path", "clip-rule", "clipPathUnits", "mask", "maskUnits", "maskContentUnits",
    "filter", "filterUnits", "primitiveUnits", "stdDeviation", "in", "result", "edgeMode",
    # text
    "font-family", "font-size", "font-weight", "font-style", "font-variant", "font-stretch",
    "text-anchor", "dominant-baseline", "alignment-baseline", "baseline-shift", "letter-spacing",
    "word-spacing", "text-decoration", "writing-mode", "direction", "unicode-bidi", "dx", "dy",
    "rotate", "textLength", "lengthAdjust", "text-rendering",
})
_ALLOWED_NS_ATTRIBUTES = frozenset({(_XLINK_NS, "href"), (_XML_NS, "space"), (_XML_NS, "lang")})
# Checked against attribute values with whitespace/control characters removed
# (same rule as inline_svg). A backslash has no use in SVG attributes and would
# let CSS escapes such as ``u\72l(...)`` hide a reference.
_FORBIDDEN_VALUE_PARTS = ("javascript:", "vbscript:", "data:", "http:", "https:", "file:", "@import", "\\")
_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20]+")
_URL_FUNCTION = re.compile(r"url\(")
_SVG_START = re.compile(r"\s*<svg(?=[\s/>])")
_MAX_NAME_CHARS = 40


def _iter_layers(layers: Iterable[Dict[str, Any]]):
    for layer in layers or []:
        yield layer
        yield from _iter_layers(layer.get("children") or [])


def _split(name: str):
    """(namespace, local name) of an ElementTree tag or attribute name."""
    if name.startswith("{"):
        namespace, _, local = name[1:].partition("}")
        return namespace, local
    return "", name


def _short(name: str) -> str:
    return name[:_MAX_NAME_CHARS]


# A problem is an (English, Chinese) pair: the message and the model's diagnostic.
_Problem = Tuple[str, str]


def _pre_parse_problem(svg: str) -> Optional[_Problem]:
    """What must never reach the parser: entity declarations and processing instructions."""
    lowered = svg.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        return "has a DOCTYPE or ENTITY declaration", "含 DOCTYPE 或 ENTITY 声明"
    if "<?" in svg:
        return "has an XML processing instruction (<?...?>)", "含 XML 处理指令（<?...?>）"
    return None


def _parse(svg: str) -> Optional[ET.Element]:
    """Root element, or None when ``svg`` is unsafe to parse or not well-formed."""
    if _pre_parse_problem(svg) is not None:
        return None
    try:
        return ET.fromstring(svg.strip())
    except ET.ParseError:
        return None


def svg_with_namespace(svg: Any) -> Any:
    """``svg`` with ``xmlns`` added to a root ``<svg>`` that has no namespace;
    anything else (already namespaced, unsafe, not well-formed) unchanged."""
    if not isinstance(svg, str):
        return svg
    start = _SVG_START.match(svg)
    root = _parse(svg) if start else None
    if root is None or root.tag != "svg":
        return svg
    return svg[:start.end()] + f" xmlns='{SVG_NS}'" + svg[start.end():]


def _positive(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 and number != float("inf") else None


def svg_with_size(svg: Any, width: Any = None, height: Any = None) -> Any:
    """``svg`` with ``width`` and ``height`` added to a root ``<svg>`` that
    lacks either: the ``viewBox`` size, else the given layer size. Without an
    intrinsic size a WebGL player cannot upload the image (it draws a black
    box) while an SVG renderer still shows it. Anything else (sized already,
    no usable size, unsafe, not well-formed) is returned unchanged."""
    if not isinstance(svg, str):
        return svg
    start = _SVG_START.match(svg)
    root = _parse(svg) if start else None
    if root is None or root.tag not in ("svg", f"{{{SVG_NS}}}svg"):
        return svg
    missing = [name for name in ("width", "height") if name not in root.attrib]
    if not missing:
        return svg
    box = (root.attrib.get("viewBox") or "").replace(",", " ").split()
    size = {"width": _positive(box[2]) if len(box) == 4 else None,
            "height": _positive(box[3]) if len(box) == 4 else None}
    if size["width"] is None or size["height"] is None:
        size = {"width": _positive(width), "height": _positive(height)}
    if size["width"] is None or size["height"] is None:
        return svg
    added = "".join(f" {name}='{size[name]:g}'" for name in missing)
    return svg[:start.end()] + added + svg[start.end():]


def add_svg_size(dsl: Dict[str, Any]) -> List[str]:
    """Add a missing ``width`` / ``height`` to every ``source=llm_svg`` root
    ``<svg>`` in place (``svg_with_size``, the layer size as the fallback).
    Returns the repaired layer ids."""
    repaired: List[str] = []
    if not isinstance(dsl, dict) or not isinstance(dsl.get("layers"), list):
        return repaired
    for layer in _iter_layers(dsl["layers"]):
        if not isinstance(layer, dict):
            continue
        asset = layer.get("asset")
        if layer.get("type") != "layer" or not isinstance(asset, dict) or asset.get("source") != "llm_svg":
            continue
        fixed = svg_with_size(asset.get("svg"), layer.get("width"), layer.get("height"))
        if fixed is not asset.get("svg"):
            asset["svg"] = fixed
            repaired.append(str(layer.get("id")))
    return repaired


def add_svg_namespace(dsl: Dict[str, Any]) -> List[str]:
    """Add the missing SVG namespace to every ``source=llm_svg`` root ``<svg>``
    in place (``svg_with_namespace``). Returns the repaired layer ids."""
    repaired: List[str] = []
    if not isinstance(dsl, dict) or not isinstance(dsl.get("layers"), list):
        return repaired
    for layer in _iter_layers(dsl["layers"]):
        if not isinstance(layer, dict):
            continue
        asset = layer.get("asset")
        if layer.get("type") != "layer" or not isinstance(asset, dict) or asset.get("source") != "llm_svg":
            continue
        fixed = svg_with_namespace(asset.get("svg"))
        if fixed is not asset.get("svg"):
            asset["svg"] = fixed
            repaired.append(str(layer.get("id")))
    return repaired


def _attribute_problem(element: str, name: str, value: str) -> Optional[_Problem]:
    namespace, local = _split(name)
    tag, attr = _short(element), _short(local)
    if local.lower().startswith("on"):
        return f"<{tag}> has the event attribute {attr}", f"<{tag}> 含事件属性 {attr}"
    if namespace and (namespace, local) not in _ALLOWED_NS_ATTRIBUTES:
        return f"<{tag}> has the attribute {attr}, which is not allowed", f"<{tag}> 含不允许的属性 {attr}"
    if not namespace and local not in _ALLOWED_ATTRIBUTES:
        return f"<{tag}> has the attribute {attr}, which is not allowed", f"<{tag}> 含不允许的属性 {attr}"
    if local == "href" and not value.strip().startswith("#"):
        return (f"<{tag}> href points to an external resource (only #id inside this SVG)",
                f"<{tag}> 的 href 引用了外部资源（只能是本 SVG 内的 #id）")
    compact = _CONTROL_OR_SPACE.sub("", value).lower()
    if any(part in compact for part in _FORBIDDEN_VALUE_PARTS):
        return (f"<{tag}> {attr} holds an external link, a script or data: content",
                f"<{tag}> 的 {attr} 含外部链接、脚本或 data: 内容")
    for match in _URL_FUNCTION.finditer(compact):
        if not compact[match.end():].lstrip("'\"").startswith("#"):
            return (f"<{tag}> {attr} points to an external resource (only url(#id))",
                    f"<{tag}> 的 {attr} 引用了外部资源（只允许 url(#id)）")
    return None


def _use_problem(root: ET.Element) -> Optional[_Problem]:
    # A <use> whose target holds another <use> can expand exponentially (or
    # loop) at render time; keep expansion linear (same rule as inline_svg).
    by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
    for element in root.iter():
        if _split(element.tag)[1] != "use":
            continue
        href = next((v for k, v in element.attrib.items() if _split(k)[1] == "href"), "")
        target = by_id.get(href.strip()[1:])
        if target is not None and any(_split(el.tag)[1] == "use" for el in target.iter()):
            return "<use> must not point to an element that holds a <use>", "<use> 不能引用含 <use> 的元素"
    return None


def _svg_pattern_error(layer_id: Any, problem: _Problem) -> SvgPatternError:
    english, chinese = problem
    return SvgPatternError(f"Layer {layer_id} asset.svg {english}",
                           model_feedback=f"Layer {layer_id} asset.svg {chinese}")


def _check_svg_markup(layer_id: Any, svg: str) -> None:
    problem = _pre_parse_problem(svg)
    if problem is not None:
        raise _svg_pattern_error(layer_id, problem)
    try:
        root = ET.fromstring(svg.strip())
    except ET.ParseError as exc:
        raise ValidationError(
            f"Layer {layer_id} asset.svg is not well-formed XML ({str(exc)[:80]})",
            model_feedback=f"Layer {layer_id} asset.svg 不是格式正确的 XML（{str(exc)[:80]}）",
        ) from exc
    root_namespace, local = _split(root.tag)
    if local != "svg" or root_namespace not in ("", SVG_NS):
        raise ValidationError(f"Layer {layer_id} asset.svg root element must be an <svg> in the SVG namespace",
                              model_feedback=f"Layer {layer_id} asset.svg 的根元素必须是 SVG 命名空间的 <svg>")
    # Content first: an unsafe SVG is reported as such even without xmlns.
    namespaces = (SVG_NS,) if root_namespace else ("", SVG_NS)
    for element in root.iter():
        namespace, local = _split(element.tag)
        if namespace not in namespaces or local not in _ALLOWED_ELEMENTS:
            raise _svg_pattern_error(layer_id, (
                f"has the element <{_short(local)}>, which is not allowed (only {', '.join(ALLOWED_ELEMENTS)})",
                f"含不允许的元素 <{_short(local)}>（只允许 {'、'.join(ALLOWED_ELEMENTS)}）",
            ))
        for name, value in element.attrib.items():
            problem = _attribute_problem(local, name, value)
            if problem is not None:
                raise _svg_pattern_error(layer_id, problem)
    problem = _use_problem(root)
    if problem is not None:
        raise _svg_pattern_error(layer_id, problem)
    if not root_namespace:
        raise ValidationError(
            f"Layer {layer_id} asset.svg root <svg> must carry xmlns=\"{SVG_NS}\"",
            model_feedback=f"Layer {layer_id} asset.svg 的根元素 <svg> 必须带 xmlns=\"{SVG_NS}\"",
        )


def validate_svg_assets(dsl: Dict[str, Any], *, allow_mixed: bool = False) -> Dict[str, Any]:
    if not isinstance(dsl, dict):
        raise ValidationError(f"the DSL must be an object, got {type(dsl).__name__}",
                              model_feedback=f"DSL 顶层应为对象,实际: {type(dsl).__name__}")
    layers = dsl.get("layers") or []

    for layer in _iter_layers(layers):
        if layer.get("type") != "layer":
            continue
        layer_id = layer.get("id") or layer.get("name") or "<unknown>"
        asset = layer.get("asset")
        if not isinstance(asset, dict):
            raise ValidationError(f"Layer {layer_id} has no asset object",
                                  model_feedback=f"Layer {layer_id} 缺失 asset 对象")

        source = asset.get("source")
        if source == "user":
            if allow_mixed:
                continue
            raise ValidationError(
                f"Layer {layer_id} asset.source=user, but this mode does not allow mixed assets",
                model_feedback=f"Layer {layer_id} asset.source=user 但当前模式不允许混合资产",
            )
        if source != "llm_svg":
            raise ValidationError(
                f"Layer {layer_id} asset.source must be llm_svg (got {source!r})",
                model_feedback=f"Layer {layer_id} asset.source 必须为 llm_svg(实际:{source!r})",
            )
        if asset.get("format") != "svg":
            raise ValidationError(f"Layer {layer_id} asset.format must be svg",
                                  model_feedback=f"Layer {layer_id} asset.format 必须为 svg")

        svg = asset.get("svg")
        if not isinstance(svg, str) or not svg.lstrip().startswith("<svg"):
            raise ValidationError(f"Layer {layer_id} asset.svg must be a complete inline SVG string",
                                  model_feedback=f"Layer {layer_id} asset.svg 必须是完整的 inline SVG 字符串")
        lowered = svg.lower()
        if "<svg" not in lowered or "</svg>" not in lowered:
            raise ValidationError(f"Layer {layer_id} asset.svg must contain a complete <svg>...</svg>",
                                  model_feedback=f"Layer {layer_id} asset.svg 必须包含完整 <svg>...</svg>")
        _check_svg_markup(layer_id, svg)
    return dsl
