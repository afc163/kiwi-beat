"""Model-drawn SVG layers are not allowed (``AgentConfig.allow_llm_svg`` False, the default)
in every pipeline except text_only (exempt: it keeps its SVG prompt and output),
with one exception: a single solid-colour rectangle (full-screen flash, colour
wash, solid mask) whose layer covers at least a quarter of the canvas,
recognised leniently and rewritten canonically in the layer's own size
(``canonical_solid_rect``).

The prompts forbid drawings (``kiwibeat/prompts/no_llm_svg.py``); ``clean_model_drawings``
enforces it on what the model still answers, before any other check, and never
fails or retries a request because of the ban:

- SVG layers the model added (other than a solid rect) and oversized
  shape-glyph text layers (█ ■ ● ⬛ ★ ... at >= 25% of the canvas short side)
  are removed; one whose descendants are not all removable becomes a
  ``type=null`` group (drawing dropped; id, transforms, timing and children
  kept); null groups the removal left empty are pruned.
- Caller images are never touched: a ``source=user`` layer whose URL is one
  the caller supplied stays, even if that URL is itself an SVG. Caller
  ``text_layers`` and an edit base's layers are never touched either.
- Edits keep the SVG layers of their base (``keep_ids``) and copies of them
  under a new id (``base_svg_assets``, compared after ``normalize_svg_text``).

``check_text_sizes`` is the independent sanity check for model-added text: a
font size above the canvas long side is a retryable ``OversizedTextError``
(it can crash the converter's rasteriser). In an edit, base text
is checked too when its size grew past that limit (``base_text_sizes``).

A layer counts as SVG when it is ``type=layer`` and its asset has
``source=llm_svg``, a non-empty ``svg`` string, or a ``data:image/svg`` URL
(the form GE returns our own SVG layers in).
"""

from __future__ import annotations

import copy
import math
import re
import xml.etree.ElementTree as ET
from typing import Any, Collection, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from PIL import ImageColor

from ..errors import ValidationError
from .text_blocks import TEXT_BLOCK_KEYS, text_fields

_SVG_DATA_URL = "data:image/svg"
_SVG_NS = "http://www.w3.org/2000/svg"
# A solid rect is ~150 characters; anything far longer is not one.
MAX_SOLID_RECT_SVG_CHARS = 2000
_IGNORED_ELEMENTS = frozenset({"title", "desc", "metadata"})
_FORBIDDEN_PROPS = ("transform", "filter", "mask", "clip-path", "clip")
_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
# Shape / block glyphs a model types to fake colour blocks and shapes.
_GLYPH_RANGES = ((0x2500, 0x25FF), (0x2B1B, 0x2B1C), (0x2B24, 0x2B24), (0x2B50, 0x2B50),
                 (0x2605, 0x2606), (0x1F7E0, 0x1F7EB))
_GLYPH_IGNORED = frozenset({0xFE0E, 0xFE0F, 0x200D})   # variation selectors, ZWJ
# A glyph text is a stand-in only when it renders this large (share of the
# canvas short side, font size x largest |scale| of it and its ancestors).
GLYPH_MIN_SHARE = 0.25
# A solid rect is the allowed flash/wash/mask only when its layer covers at
# least this share of the canvas area; a smaller one is a drawing.
SOLID_RECT_MIN_CANVAS_SHARE = 0.25
_TEXT_KEYS = tuple(TEXT_BLOCK_KEYS) + ("text", "line_height")


class OversizedTextError(ValidationError):
    """A model-added text layer is larger than the canvas (``check_text_sizes``)."""


def _walk(layers: Any) -> Iterator[Tuple[Dict[str, Any], list]]:
    """(layer, the list that holds it), depth first."""
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        yield layer, layers
        yield from _walk(layer.get("children"))


def _id(layer: Dict[str, Any]) -> Optional[str]:
    """The layer id when it is a string (list/dict ids never reach a set)."""
    lid = layer.get("id")
    return lid if isinstance(lid, str) else None


def _label(layer: Dict[str, Any]) -> str:
    lid, name = _id(layer), layer.get("name")
    if isinstance(name, str) and name and name != lid:
        return f"{lid}（{name}）"
    return str(lid if lid is not None else name or "<unknown>")


def _row(layer: Dict[str, Any], action: str) -> Dict[str, Any]:
    name = layer.get("name")
    return {"layer_id": _id(layer), "name": name if isinstance(name, str) else None, "action": action}


def is_svg_layer(layer: Any) -> bool:
    """``type=layer`` whose asset is self-drawn SVG (see the module docstring)."""
    if not isinstance(layer, dict) or layer.get("type") != "layer":
        return False
    asset = layer.get("asset")
    if not isinstance(asset, dict):
        return False
    if asset.get("source") == "llm_svg":
        return True
    svg = asset.get("svg")
    if isinstance(svg, str) and svg.strip():
        return True
    url = asset.get("url")
    return isinstance(url, str) and url[:len(_SVG_DATA_URL)].lower() == _SVG_DATA_URL


def svg_layer_ids(dsl: Any) -> set:
    """Ids of the SVG layers in ``dsl`` (an edit base's SVG layers stay allowed)."""
    layers = dsl.get("layers") if isinstance(dsl, dict) else None
    return {_id(layer) for layer, _ in _walk(layers) if is_svg_layer(layer) and _id(layer)}


def normalize_svg_text(svg: Any) -> Optional[str]:
    """``svg`` with quotes and whitespace normalised: equal for an echo of
    the same drawing re-quoted or re-spaced. None for a non-string."""
    if not isinstance(svg, str):
        return None
    text = svg.strip().lstrip("\ufeff").replace('"', "'")
    text = re.sub(r"\s+", " ", text)
    return re.sub(r"\s*([<>=/])\s*", r"\1", text)


def svg_asset_key(asset: Any) -> Optional[str]:
    """What identifies an SVG drawing: the normalised ``asset.svg``, else a
    ``data:image/svg`` URL (stripped); None when it has neither."""
    if not isinstance(asset, dict):
        return None
    key = normalize_svg_text(asset.get("svg"))
    if key:
        return key
    url = asset.get("url")
    if isinstance(url, str) and url.strip()[:len(_SVG_DATA_URL)].lower() == _SVG_DATA_URL:
        return url.strip()
    return None


def base_svg_assets(dsl: Any) -> Dict[str, Dict[str, Any]]:
    """``svg_asset_key`` -> asset of the SVG layers in an edit base."""
    found: Dict[str, Dict[str, Any]] = {}
    for layer, _ in _walk(dsl.get("layers") if isinstance(dsl, dict) else None):
        key = svg_asset_key(layer.get("asset")) if is_svg_layer(layer) else None
        if key:
            found.setdefault(key, layer["asset"])
    return found


# --------------------------------------------------------------- solid rect


def _local(tag: Any) -> Tuple[str, str]:
    """(namespace, lower-case local name) of an element tag."""
    if not isinstance(tag, str):
        return "", ""
    if tag.startswith("{"):
        namespace, _, local = tag[1:].partition("}")
        return namespace, local.lower()
    return "", tag.lower()


def _props(element: ET.Element) -> Dict[str, str]:
    """Presentation properties: attributes, then a simple ``style`` (wins)."""
    props = {_local(key)[1]: value.strip() for key, value in element.attrib.items() if _local(key)[1] != "style"}
    for item in (element.attrib.get("style") or "").split(";"):
        key, sep, value = item.partition(":")
        if sep:
            props[key.strip().lower()] = value.strip()
    return props


def _number(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text.endswith("px"):
        text = text[:-2].strip()
    if not _NUMBER.match(text):
        return None
    number = float(text)
    return number if math.isfinite(number) else None


def _length(value: Any, reference: Optional[float]) -> Optional[float]:
    """A number, ``px`` or a percentage of ``reference``."""
    if isinstance(value, str) and value.strip().endswith("%"):
        share = _number(value.strip()[:-1])
        return None if share is None or reference is None else share / 100.0 * reference
    return _number(value)


def _unit(value: Any) -> Optional[float]:
    """An opacity: a number or a percentage, clamped to [0, 1]."""
    if value is None:
        return 1.0
    text = value.strip() if isinstance(value, str) else ""
    number = _number(text[:-1]) / 100.0 if text.endswith("%") and _number(text[:-1]) is not None else _number(text)
    return None if number is None else min(1.0, max(0.0, number))


def _channel(text: str, limit: float) -> Optional[float]:
    if text.endswith("%"):
        number = _number(text[:-1])
        return None if number is None or not 0 <= number <= 100 else number / 100.0 * limit
    number = _number(text)
    return None if number is None or not 0 <= number <= limit else number


def _colour(value: Any) -> Optional[Tuple[int, int, int, float]]:
    """(r, g, b, alpha) of one solid CSS colour; None for none/url()/gradients."""
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text or text in ("none", "transparent", "currentcolor", "inherit") or "url(" in text:
        return None
    match = re.match(r"^rgba?\((.*)\)$", text)
    if match:
        parts = [part for part in re.split(r"[\s,/]+", match.group(1).strip()) if part]
        if len(parts) not in (3, 4):
            return None
        channels = [_channel(part, 255) for part in parts[:3]]
        alpha = _channel(parts[3], 1) if len(parts) == 4 else 1.0
        if any(c is None for c in channels) or alpha is None:
            return None
        return int(round(channels[0])), int(round(channels[1])), int(round(channels[2])), alpha
    try:
        rgb = ImageColor.getrgb(text)
    except (ValueError, AttributeError):
        return None
    alpha = rgb[3] / 255.0 if len(rgb) == 4 else 1.0
    return rgb[0], rgb[1], rgb[2], alpha


def _fmt(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _layer_size(width: Any, height: Any) -> Optional[Tuple[float, float]]:
    """(width, height) when both are positive finite numbers, else None."""
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0
           for v in (width, height)):
        return width, height
    return None


def _snap(value: float, size: float) -> float:
    """A scaled edge that lands within float noise of 0 or the layer size is exactly that."""
    for exact in (0, size, -size):
        if abs(value - exact) <= 1e-9 * max(1.0, abs(size)):
            return exact
    return value


def canonical_solid_rect(svg: Any, *, width: Any = None, height: Any = None) -> Optional[str]:
    """Our canonical SVG for a drawing that is one solid rectangle, else None.

    Recognised leniently: one root ``<svg>`` (SVG namespace or none; BOM, XML
    declaration, comments, ``title``/``desc``/``metadata`` ignored) whose only
    drawable child is one ``<rect>`` with a resolvable single solid fill
    (attribute or simple ``style``; hex, names, ``rgb()``/``rgba()`` in comma
    or space syntax, ``hsl()``; inherited from the root too). Rejected:
    DOCTYPE/ENTITY/CDATA, more than ``MAX_SOLID_RECT_SVG_CHARS``, a fill of
    ``none``/``url()``/gradient, a visible stroke, ``transform``/``filter``/
    ``mask``/``clip-path``, hidden elements, rounded corners (``rx``/``ry``:
    a rounded rect is a shape, not a flash) and an empty rect.

    Output, built from the parsed numbers only: ``<svg xmlns viewBox='0 0 W H'
    width='W' height='H'><rect [x y] width height fill='#RRGGBB'
    [fill-opacity]/></svg>`` in the layer's own size: W/H are
    ``width``/``height`` (the layer's) whenever both are positive numbers, the
    rect scaled from the parsed box to it (a rect covering the parsed box
    covers exactly W x H). Only without a usable layer size is the parsed box
    kept: the viewBox, else the svg width/height, else the rect's extent.
    Percentages resolved; ``opacity`` and colour alpha folded into
    ``fill-opacity``.
    """
    if not isinstance(svg, str) or len(svg) > MAX_SOLID_RECT_SVG_CHARS:
        return None
    body = svg.lstrip("\ufeff").strip()
    if not body:
        return None
    lowered = body.lower()
    if "<!doctype" in lowered or "<!entity" in lowered or "<![cdata[" in lowered:
        return None
    try:
        root = ET.fromstring(body)     # comments and processing instructions are dropped
    except ET.ParseError:
        return None
    namespace, name = _local(root.tag)
    if name != "svg" or namespace not in ("", _SVG_NS):
        return None
    drawables = [el for el in root if _local(el.tag)[1] not in _IGNORED_ELEMENTS]
    if len(drawables) != 1:
        return None
    rect = drawables[0]
    namespace, name = _local(rect.tag)
    if name != "rect" or namespace not in ("", _SVG_NS):
        return None
    if any(_local(el.tag)[1] not in _IGNORED_ELEMENTS for el in rect):
        return None
    root_props, rect_props = _props(root), _props(rect)
    for props in (root_props, rect_props):
        if any(key in props for key in _FORBIDDEN_PROPS):
            return None
        if props.get("display", "").lower() == "none" or props.get("visibility", "").lower() in ("hidden", "collapse"):
            return None
    stroke = rect_props.get("stroke", root_props.get("stroke", "none")).lower()
    stroke_width = _number(rect_props.get("stroke-width", root_props.get("stroke-width", "1")))
    if stroke not in ("none", "transparent") and stroke_width != 0:
        return None
    fill = rect_props.get("fill", root_props.get("fill"))
    colour = _colour(fill)
    if colour is None:
        return None
    for key in ("rx", "ry"):
        if key in rect_props:
            radius = _length(rect_props[key], 100.0)
            if radius is None or radius != 0:
                return None
    alpha = colour[3]
    for props in (root_props, rect_props):
        for key in ("opacity", "fill-opacity"):
            share = _unit(props.get(key))
            if share is None:
                return None
            alpha *= share

    layer_size = _layer_size(width, height)
    min_x = min_y = 0.0
    box_w = box_h = None
    if "viewbox" in root_props:
        values = [_number(v) for v in re.split(r"[\s,]+", root_props["viewbox"].strip()) if v]
        if len(values) != 4 or any(v is None for v in values) or values[2] <= 0 or values[3] <= 0:
            return None
        min_x, min_y, box_w, box_h = values
    else:
        box_w, box_h = _number(root_props.get("width")), _number(root_props.get("height"))
        if not (box_w and box_w > 0 and box_h and box_h > 0):
            box_w, box_h = layer_size or (None, None)
    x = _length(rect_props.get("x", "0"), box_w)
    y = _length(rect_props.get("y", "0"), box_h)
    w = _length(rect_props.get("width"), box_w)
    h = _length(rect_props.get("height"), box_h)
    if None in (x, y, w, h) or w <= 0 or h <= 0:
        return None
    if box_w is None:
        box_w, box_h = x + w, y + h
        if box_w <= 0 or box_h <= 0:
            return None
    x, y = x - min_x, y - min_y
    if layer_size is not None:
        # In the layer's own size: the parsed box maps onto it.
        sx, sy = layer_size[0] / box_w, layer_size[1] / box_h
        x, y, w, h = (_snap(x * sx, layer_size[0]), _snap(y * sy, layer_size[1]),
                      _snap(w * sx, layer_size[0]), _snap(h * sy, layer_size[1]))
        box_w, box_h = layer_size
    red, green, blue = colour[:3]
    position = f" x='{_fmt(x)}' y='{_fmt(y)}'" if x or y else ""
    opacity = f" fill-opacity='{_fmt(alpha)}'" if alpha < 1 else ""
    return (f"<svg xmlns='{_SVG_NS}' viewBox='0 0 {_fmt(box_w)} {_fmt(box_h)}' width='{_fmt(box_w)}' "
            f"height='{_fmt(box_h)}'><rect{position} width='{_fmt(w)}' height='{_fmt(h)}' "
            f"fill='#{red:02X}{green:02X}{blue:02X}'{opacity}/></svg>")


def is_solid_rect_svg(svg: Any) -> bool:
    """``canonical_solid_rect`` accepts ``svg`` (sizes resolvable on a 1x1 layer)."""
    return canonical_solid_rect(svg, width=1, height=1) is not None


def is_solid_rect_layer(layer: Any) -> bool:
    """A model SVG layer that stays as a solid rect (see ``_solid_rect_asset``)."""
    return isinstance(layer, dict) and layer.get("type") == "layer" and _solid_rect_asset(layer) is not None


def _solid_rect_asset(layer: Dict[str, Any]) -> Optional[str]:
    """The canonical svg of a model SVG layer that stays, else None: ``source``
    llm_svg (format svg or missing, no url) and a solid rect."""
    asset = layer.get("asset")
    if not (isinstance(asset, dict) and asset.get("source") == "llm_svg"
            and asset.get("format") in (None, "", "svg") and asset.get("url") in (None, "")):
        return None
    return canonical_solid_rect(asset.get("svg"), width=layer.get("width"), height=layer.get("height"))


# ------------------------------------------------------------------- glyphs


def _is_glyph(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _GLYPH_RANGES)


def is_glyph_text(content: Any) -> bool:
    """Non-blank text made only of shape / block glyphs (box drawing, block
    elements, geometric shapes, ⬛⬜⬤⭐★☆, 🟠..🟫) and whitespace."""
    if not isinstance(content, str):
        return False
    glyphs = [ch for ch in content if not ch.isspace() and ord(ch) not in _GLYPH_IGNORED]
    return bool(glyphs) and all(_is_glyph(ch) for ch in glyphs)


def _max_scale(layer: Dict[str, Any]) -> float:
    """Largest |x| or |y| scale over the static value or every keyframe.

    Read leniently (this runs before ``normalize_animation_schema``):
    a bare ``[x, y, z]`` list, curves without ``a``, and the legacy
    ``from``/``to`` value aliases all count, as they will after normalisation.
    """
    prop = layer.get("scale")
    if isinstance(prop, list):
        vectors = [prop]
    elif isinstance(prop, dict):
        animated = prop.get("a")
        curves = prop.get("animation") if animated is not False else None
        vectors = [prop.get("value")] if animated is not True else []
        for curve in curves if isinstance(curves, list) else []:
            if isinstance(curve, dict):
                vectors.extend(curve.get(key) for key in ("start", "end", "from", "to"))
    else:
        return 1.0
    found = [abs(v) for vector in vectors if isinstance(vector, list)
             for v in vector[:2] if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    return max(found) if found else 1.0


def text_sizes(dsl: Any) -> Dict[str, Optional[float]]:
    """Text layer id -> font size (None when unreadable), for ``base_text_sizes``."""
    layers = dsl.get("layers") if isinstance(dsl, dict) else None
    return {_id(layer): _text_size(layer) for layer, _ in _walk(layers)
            if layer.get("type") == "text" and _id(layer) is not None}


def _text_size(layer: Dict[str, Any]) -> Optional[float]:
    size = text_fields(layer).get("size")
    if isinstance(size, str):
        size = _number(size)
    if isinstance(size, (int, float)) and not isinstance(size, bool) and math.isfinite(size):
        return float(size)
    return None


def _canvas(dsl: Dict[str, Any]) -> Tuple[float, float]:
    meta = dsl.get("meta") if isinstance(dsl.get("meta"), dict) else {}
    sizes = []
    for key in ("width", "height"):
        value = meta.get(key)
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0
        sizes.append(float(value) if ok else 400.0)
    return sizes[0], sizes[1]


def _caller_texts(layers: Any, text_specs: Sequence[Mapping[str, Any]]) -> set:
    """``id()`` of the text layers that are the caller's ``text_layers``, one
    layer per spec: by spec id first, then, for a spec no layer has the
    id of, the first text layer with its content. Further copies of a
    caller's text are the model's own."""
    texts = [layer for layer, _ in _walk(layers) if layer.get("type") == "text"]
    specs = [spec for spec in text_specs if isinstance(spec, Mapping)]
    taken: set = set()
    unmatched = []
    for spec in specs:
        sid = spec.get("id")
        match = next((layer for layer in texts if isinstance(sid, str) and _id(layer) == sid
                      and id(layer) not in taken), None)
        if match is None:
            unmatched.append(spec)
        else:
            taken.add(id(match))
    spec_ids = {spec.get("id") for spec in specs if isinstance(spec.get("id"), str)}
    for spec in unmatched:
        content = spec.get("content")
        match = next((layer for layer in texts if id(layer) not in taken and _id(layer) not in spec_ids
                      and isinstance(content, str) and text_fields(layer).get("content") == content), None)
        if match is not None:
            taken.add(id(match))
    return taken


def _model_text(layer: Dict[str, Any], keep_text_ids: Collection[str], callers: set) -> Optional[str]:
    """Content of a model-added text layer (not the caller's, not the base's)."""
    lid = _id(layer)
    if layer.get("type") != "text" or id(layer) in callers or (lid is not None and lid in keep_text_ids):
        return None
    return text_fields(layer).get("content")


# ------------------------------------------------------------------ cleanup


def clean_model_drawings(
    dsl: Dict[str, Any],
    *,
    user_urls: Collection[str] = (),
    keep_ids: Collection[str] = (),
    base_svg_assets: Optional[Mapping[str, Dict[str, Any]]] = None,
    text_specs: Sequence[Mapping[str, Any]] = (),
    keep_text_ids: Collection[str] = (),
    protect_ids: Collection[str] = (),
    svgs: bool = True,
    glyphs: bool = True,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Remove what the model drew itself from ``dsl`` in place (see the module
    docstring); never raises for the ban.

    ``keep_ids``: SVG layers allowed to stay (an edit base's own);
    ``base_svg_assets`` (``base_svg_assets()``): a new-id SVG equal to one of
    them is base content (rename/copy) and gets the base asset verbatim;
    ``text_specs``/``keep_text_ids``: text never touched; ``protect_ids``:
    groups never pruned (an edit base's). A solid rect stays, its asset.svg
    rewritten to ``canonical_solid_rect``. ``svgs``/``glyphs`` limit the pass.

    A drawing goes with its subtree when every descendant goes too (other
    drawings, or null groups holding only such); otherwise it becomes a null
    group keeping id, transforms, timing and children. A layer another layer
    names as ``parent`` without being nested in it is not deleted while that
    layer stays (one named only by layers that go goes too). A solid
    rect whose layer covers less than ``SOLID_RECT_MIN_CANVAS_SHARE`` of the
    canvas area is a drawing like any other. Caller texts are exempt
    one layer per spec (``_caller_texts``).

    Returns ``(svg_rows, glyph_rows)``: ``[{"layer_id", "name", "action"}]``,
    action ``removed``, ``grouped`` or ``pruned`` (a null group the removal
    took with a subtree or left empty).
    """
    layers = dsl.get("layers") if isinstance(dsl, dict) else None
    if not isinstance(layers, list):
        return [], []
    user_urls, keep_ids = set(user_urls), set(keep_ids)
    keep_text_ids, protect_ids = set(keep_text_ids), set(protect_ids)
    base_assets = dict(base_svg_assets or {})
    callers = _caller_texts(layers, text_specs)
    canvas_w, canvas_h = _canvas(dsl)
    glyph_limit = GLYPH_MIN_SHARE * min(canvas_w, canvas_h)
    rect_limit = SOLID_RECT_MIN_CANVAS_SHARE * canvas_w * canvas_h
    kind: Dict[int, str] = {}         # id(layer) -> "svg" / "glyph": a drawing to take out

    def classify(siblings: Any, scale: float) -> None:
        for layer in siblings if isinstance(siblings, list) else []:
            if not isinstance(layer, dict):
                continue
            own = scale * _max_scale(layer)
            lid = _id(layer)
            if svgs and is_svg_layer(layer):
                asset = layer.get("asset") or {}
                key = svg_asset_key(asset)
                if (asset.get("source") == "user" and asset.get("url") in user_urls) or (lid is not None and lid in keep_ids):
                    pass
                elif key is not None and key in base_assets:
                    layer["asset"] = copy.deepcopy(base_assets[key])   # base content under a new id
                else:
                    rect = _solid_rect_asset(layer)
                    if rect is not None and _rect_area(layer, rect) >= rect_limit:
                        layer["asset"]["svg"], layer["asset"]["format"] = rect, "svg"
                    else:
                        kind[id(layer)] = "svg"
            elif glyphs and layer.get("type") == "text":
                content = _model_text(layer, keep_text_ids, callers)
                size = _text_size(layer)
                if is_glyph_text(content) and size is not None and size * own >= glyph_limit:
                    kind[id(layer)] = "glyph"
            classify(layer.get("children"), own)

    classify(layers, 1.0)
    if not kind:
        return [], []

    # Parents named by a layer that is not nested in them are never deleted,
    # unless every layer naming them goes too: counted on the layers
    # that survive, until nothing changes.
    flat_parents: set = set()
    while True:
        gone = _doomed(layers, kind, flat_parents, protect_ids)
        survivors_refs = _flat_refs(layers, gone)
        if survivors_refs == flat_parents:
            break
        flat_parents = survivors_refs

    def kept_by_others(layer: Dict[str, Any]) -> bool:
        lid = _id(layer)
        return lid is not None and lid in flat_parents

    def removable(layer: Dict[str, Any]) -> bool:
        lid = _id(layer)
        if kept_by_others(layer):
            return False
        if id(layer) not in kind and not (layer.get("type") == "null" and (lid is None or lid not in protect_ids)):
            return False
        return all(removable(child) for child in _children(layer))

    rows: Dict[str, List[Dict[str, Any]]] = {"svg": [], "glyph": []}

    def take_out(layer: Dict[str, Any], cause: str) -> None:
        rows[kind.get(id(layer), cause)].append(_row(layer, "removed" if id(layer) in kind else "pruned"))
        for child in _children(layer):
            take_out(child, cause)

    # Null groups that hold something now: pruned below if the removal empties them.
    holding = {id(layer) for layer, _ in _walk(layers) if layer.get("type") == "null" and _children(layer)}

    def visit(siblings: list) -> None:
        index = 0
        while index < len(siblings):
            layer = siblings[index]
            if isinstance(layer, dict) and id(layer) in kind:
                if removable(layer):
                    take_out(layer, kind[id(layer)])
                    del siblings[index]
                    continue
                rows[kind[id(layer)]].append(_row(layer, "grouped"))
                _to_group(layer)
            if isinstance(layer, dict) and isinstance(layer.get("children"), list):
                visit(layer["children"])
            index += 1

    def prune(siblings: list, cause: str) -> None:
        index = 0
        while index < len(siblings):
            layer = siblings[index]
            if isinstance(layer, dict):
                children = layer.get("children")
                if isinstance(children, list):
                    prune(children, cause)
                lid = _id(layer)
                if (layer.get("type") == "null" and id(layer) in holding and isinstance(children, list)
                        and not children and not kept_by_others(layer)
                        and (lid is None or lid not in protect_ids)):
                    rows[cause].append(_row(layer, "pruned"))
                    del siblings[index]
                    continue
            index += 1

    visit(layers)
    prune(layers, "svg" if rows["svg"] else "glyph")
    return rows["svg"], rows["glyph"]


def _children(layer: Dict[str, Any]) -> List[Dict[str, Any]]:
    children = layer.get("children")
    return [child for child in children if isinstance(child, dict)] if isinstance(children, list) else []


def _doomed(layers: list, kind: Mapping[int, str], refs: Collection[str], protect_ids: Collection[str]) -> set:
    """``id()`` of every layer ``clean_model_drawings`` deletes when the
    layers named in ``refs`` stay (the same rules, without changing anything)."""
    gone: set = set()
    holding = {id(layer) for layer, _ in _walk(layers) if layer.get("type") == "null" and _children(layer)}

    def removable(layer: Dict[str, Any]) -> bool:
        lid = _id(layer)
        if lid is not None and lid in refs:
            return False
        if id(layer) not in kind and not (layer.get("type") == "null" and (lid is None or lid not in protect_ids)):
            return False
        return all(removable(child) for child in _children(layer))

    def mark(layer: Dict[str, Any]) -> None:
        gone.add(id(layer))
        for child in _children(layer):
            mark(child)

    def visit(siblings: Any) -> None:
        for layer in siblings if isinstance(siblings, list) else []:
            if not isinstance(layer, dict):
                continue
            if id(layer) in kind and removable(layer):
                mark(layer)
                continue
            visit(layer.get("children"))

    def prune(siblings: Any) -> None:
        for layer in siblings if isinstance(siblings, list) else []:
            if not isinstance(layer, dict) or id(layer) in gone:
                continue
            children = layer.get("children")
            prune(children)
            lid = _id(layer)
            if (layer.get("type") == "null" and id(layer) in holding and isinstance(children, list)
                    and all(isinstance(child, dict) and id(child) in gone for child in children)
                    and (lid is None or (lid not in refs and lid not in protect_ids))):
                gone.add(id(layer))

    visit(layers)
    prune(layers)
    return gone


def _flat_refs(layers: list, gone: Collection[int]) -> set:
    """Ids named as ``parent`` by a surviving layer not nested in that parent."""
    refs: set = set()

    def visit(siblings: Any, nest: Optional[str]) -> None:
        for layer in siblings if isinstance(siblings, list) else []:
            if not isinstance(layer, dict) or id(layer) in gone:
                continue
            parent = layer.get("parent")
            if isinstance(parent, str) and parent != nest:
                refs.add(parent)
            visit(layer.get("children"), _id(layer))

    visit(layers, None)
    return refs


def _rect_area(layer: Dict[str, Any], rect: str) -> float:
    """Area a kept solid rect renders at: the layer's size, else the canonical svg's."""
    size = _layer_size(layer.get("width"), layer.get("height"))
    if size is None:
        match = re.search(r"viewBox='0 0 ([^ ']+) ([^ ']+)'", rect)
        size = (float(match.group(1)), float(match.group(2))) if match else (0.0, 0.0)
    return size[0] * size[1]


def _to_group(layer: Dict[str, Any]) -> None:
    """A drawing that keeps its children becomes a plain null group."""
    layer["type"] = "null"
    layer.pop("asset", None)
    for key in _TEXT_KEYS:
        layer.pop(key, None)


def drop_svg_layers(dsl: Dict[str, Any], **kwargs: Any) -> List[Dict[str, Any]]:
    """The SVG part of ``clean_model_drawings`` (text untouched): its rows."""
    return clean_model_drawings(dsl, glyphs=False, **kwargs)[0]


def drop_glyph_layers(dsl: Dict[str, Any], *, text_specs: Sequence[Mapping[str, Any]] = (),
                      keep_ids: Collection[str] = ()) -> List[Dict[str, Any]]:
    """The glyph part of ``clean_model_drawings`` (SVG untouched): its rows."""
    return clean_model_drawings(dsl, text_specs=text_specs, keep_text_ids=keep_ids, svgs=False)[1]


def check_text_sizes(
    dsl: Dict[str, Any],
    *,
    text_specs: Sequence[Mapping[str, Any]] = (),
    keep_text_ids: Collection[str] = (),
    base_text_sizes: Optional[Mapping[str, Optional[float]]] = None,
) -> None:
    """Model-added text whose font size exceeds the canvas long side raises
    ``OversizedTextError`` (retryable; never for caller text).

    ``keep_text_ids`` are exempt. ``base_text_sizes`` (an edit's base text
    id -> its size) replaces that exemption for text: a layer with one
    of those ids is exempt only while its size is not above its base size,
    so base text the model enlarged past the limit raises, base text that
    already was that large and did not grow does not, and every other text
    (new, or a base layer that was not text) is checked.
    """
    if not isinstance(dsl, dict):
        return
    callers = _caller_texts(dsl.get("layers"), text_specs)
    keep_text_ids = set(keep_text_ids) if base_text_sizes is None else set()
    longest = max(_canvas(dsl))
    for layer, _ in _walk(dsl.get("layers")):
        if layer.get("type") != "text":
            continue
        content = _model_text(layer, keep_text_ids, callers)
        size = _text_size(layer)
        lid = _id(layer)
        if base_text_sizes is not None and lid is not None and lid in base_text_sizes:
            base_size = base_text_sizes[lid]
            if size is not None and base_size is not None and size <= base_size:
                continue
        if content is not None and size is not None and size > longest:
            raise OversizedTextError(
                f"text layer {_label(layer)} has font size {_fmt(size)}, over the canvas's longer side "
                f"{_fmt(longest)}, which fails the conversion; size text to the canvas instead of using "
                "oversized text as a colour block or background",
                model_feedback=(
                    f"文字图层 {_label(layer)} 的字号 {_fmt(size)} 超过画布长边 {_fmt(longest)}，转换时会失败；"
                    "请按画布尺寸设置字号，不要用超大字号的文字充当色块或背景。"
                ),
            )
