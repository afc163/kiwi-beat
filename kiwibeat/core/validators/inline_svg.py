"""Restore self-drawn SVG layers that come back inside an edit base as data URIs.

Edit callers round-trip our output through GE -> IR -> DSL, which turns every
``source=llm_svg`` layer into ``source=user`` with
``url=data:image/svg+xml[;charset=utf-8|;base64],...``. ``ImageResources`` only
publishes raster data URIs, so these layers are turned back into our own
``llm_svg`` form before image normalisation.

The SVG is untrusted caller input here. This module parses the XML and checks
it against its own (wider) element whitelist plus attribute rules first, then
adds a missing ``xmlns`` and runs ``svg_assets.validate_svg_assets`` (the model
output check) on the result, so a restored asset is never rejected later as
invalid model output. Every failure is an ``EditError`` (the caller's
request is unusable, not retryable), never a ``ValidationError``.
"""

from __future__ import annotations

import base64
import binascii
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterator, List, Tuple
from urllib.parse import unquote_to_bytes

from ..errors import EditError, ValidationError
from .svg_assets import svg_with_namespace, validate_svg_assets

MAX_INLINE_SVG_BYTES = 128 * 1024
_DATA_URI_PREFIX = "data:image/svg+xml"
_SVG_NS = "http://www.w3.org/2000/svg"

# Superset of what our prompts allow (the SVG rules and the <text> examples
# in kiwibeat/prompts/dsl_gen_*.txt) plus static structure, paint
# servers, clipping/masking and filters. Never script, style, foreignObject,
# image, feImage, a, iframe, animate*, set.
_ALLOWED_ELEMENTS = frozenset({
    "svg", "g", "defs", "symbol", "use", "title", "desc",
    "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan",
    "linearGradient", "radialGradient", "stop", "pattern", "marker",
    "clipPath", "mask", "filter",
    "feBlend", "feColorMatrix", "feComponentTransfer", "feComposite",
    "feConvolveMatrix", "feDiffuseLighting", "feDisplacementMap",
    "feDistantLight", "feDropShadow", "feFlood", "feFuncA", "feFuncB",
    "feFuncG", "feFuncR", "feGaussianBlur", "feMerge", "feMergeNode",
    "feMorphology", "feOffset", "fePointLight", "feSpecularLighting",
    "feSpotLight", "feTile", "feTurbulence",
})
# Checked against attribute values with whitespace/control characters removed.
# A backslash has no use in SVG attributes and would let CSS escapes such as
# ``u\72l(...)`` hide a reference.
_FORBIDDEN_VALUE_PARTS = ("http:", "https:", "file:", "data:", "javascript:", "@import", "\\")
_XML_DECLARATION = re.compile(r"<\?xml\s[^>]*?\?>")
_SVG_START = re.compile(r"<svg[\s>/]")
_URL_FUNCTION = re.compile(r"url\(")
_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20]+")


def _iter_layers(layers: Any) -> Iterator[Dict[str, Any]]:
    if not isinstance(layers, list):
        return
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        yield layer
        yield from _iter_layers(layer.get("children"))


def _is_inline_svg_url(url: Any) -> bool:
    return isinstance(url, str) and url[:len(_DATA_URI_PREFIX)].lower() == _DATA_URI_PREFIX


def _fail(layer_id: str, reason: str) -> EditError:
    # Never echo the SVG text or the data URI into the error (it reaches callers and logs).
    return EditError(f"the inline SVG of base_dsl layer {layer_id} cannot be used: {reason}")


def _short(name: str) -> str:
    return name[:40]


def _decode_data_uri(url: str, layer_id: str) -> str:
    """RFC 2397: ``data:image/svg+xml[;param]*[;base64],<payload>``."""
    header, sep, payload = url.partition(",")
    if not sep:
        raise _fail(layer_id, "not a valid data URI (no data part)")
    params = header[len("data:"):].split(";")
    if params[0].strip().lower() != "image/svg+xml":
        raise _fail(layer_id, "the data URI media type is not image/svg+xml")
    is_base64 = False
    for raw_param in params[1:]:
        param = raw_param.strip().lower()
        if param == "base64":
            is_base64 = True
        elif param.startswith("charset="):
            if param[len("charset="):].strip("\"' ") not in ("utf-8", "utf8"):
                raise _fail(layer_id, "only UTF-8 is supported")
        elif param in ("", "utf8", "utf-8") or "=" in param:
            # Other key=value parameters carry no meaning for an SVG payload.
            continue
        else:
            raise _fail(layer_id, "the data URI has an unknown parameter")
    # Neither base64 (4/3) nor percent-encoding (3x) expands beyond 4x.
    if len(payload) > 4 * MAX_INLINE_SVG_BYTES:
        raise _fail(layer_id, "over the 128 KiB per-layer limit")
    raw = unquote_to_bytes(payload)
    if is_base64:
        try:
            raw = base64.b64decode(b"".join(raw.split()), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise _fail(layer_id, "invalid Base64") from exc
    if len(raw) > MAX_INLINE_SVG_BYTES:
        raise _fail(layer_id, "over the 128 KiB per-layer limit")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _fail(layer_id, "not valid UTF-8 text") from exc


def _split_tag(tag: str) -> Tuple[str, str]:
    if tag.startswith("{"):
        namespace, _, local = tag[1:].partition("}")
        return namespace, local
    return "", tag


def _check_attribute(layer_id: str, element: str, name: str, value: str) -> None:
    local = _split_tag(name)[1]
    lowered = local.lower()
    if lowered.startswith("on"):
        raise _fail(layer_id, f"has the event attribute {_short(local)}")
    if lowered == "base":
        raise _fail(layer_id, "has an xml:base attribute")
    if lowered == "href" and not value.strip().startswith("#"):
        raise _fail(layer_id, f"<{_short(element)}> points to an external resource (href may only name a #id "
                              "in this document)")
    compact = _CONTROL_OR_SPACE.sub("", value).lower()
    if any(part in compact for part in _FORBIDDEN_VALUE_PARTS):
        raise _fail(layer_id, f"attribute {_short(local)} holds an external reference or disallowed content")
    for match in _URL_FUNCTION.finditer(compact):
        if not compact[match.end():].lstrip("'\"").startswith("#"):
            raise _fail(layer_id, f"attribute {_short(local)} points to an external resource (only url(#id))")


def _check_use_targets(layer_id: str, root: ET.Element) -> None:
    # A <use> whose target holds another <use> can expand exponentially (or
    # loop) at render time; keep expansion linear.
    by_id = {el.get("id"): el for el in root.iter() if el.get("id")}
    for element in root.iter():
        if _split_tag(element.tag)[1] != "use":
            continue
        href = next((v for k, v in element.attrib.items() if _split_tag(k)[1] == "href"), "")
        target = by_id.get(href.strip()[1:])
        if target is not None and any(_split_tag(el.tag)[1] == "use" for el in target.iter()):
            raise _fail(layer_id, "<use> must not point to an element that holds a <use>")


def _sanitize_svg(text: str, layer_id: str) -> str:
    """Return the SVG starting at ``<svg``; raise EditError if it is not safe."""
    lowered = text.lower()
    if "<!doctype" in lowered or "<!entity" in lowered:
        raise _fail(layer_id, "has a DOCTYPE or ENTITY declaration")
    if "@import" in lowered:
        raise _fail(layer_id, "has @import")
    body = text.lstrip("﻿").lstrip()
    declaration = _XML_DECLARATION.match(body)
    if declaration:
        body = body[declaration.end():].lstrip()
    if "<?" in body:
        raise _fail(layer_id, "has an XML processing instruction")
    if not _SVG_START.match(body):
        raise _fail(layer_id, "must start with an <svg> root element")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise _fail(layer_id, "not well-formed XML") from exc
    namespace, local = _split_tag(root.tag)
    if local != "svg" or namespace not in ("", _SVG_NS):
        raise _fail(layer_id, "the root element must be svg")
    for element in root.iter():
        namespace, local = _split_tag(element.tag)
        if namespace not in ("", _SVG_NS) or local not in _ALLOWED_ELEMENTS:
            raise _fail(layer_id, f"has the element <{_short(local)}>, which is not allowed")
        for name, value in element.attrib.items():
            _check_attribute(layer_id, local, name, value)
    _check_use_targets(layer_id, root)
    return body


def _restored_asset(svg: str, layer_id: str) -> Dict[str, Any]:
    # Same deterministic repair the pipelines apply to model SVG before the check.
    asset = {"source": "llm_svg", "format": "svg", "url": "", "svg": svg_with_namespace(svg)}
    try:
        # The same final check the edit pipelines run on their output.
        validate_svg_assets({"layers": [{"id": layer_id, "type": "layer", "asset": asset}]})
    except ValidationError as exc:
        raise _fail(layer_id, f"does not meet the drawn-asset rules ({exc})") from exc
    return asset


def restore_inline_svg_assets(base: dict) -> List[str]:
    """Turn ``data:image/svg+xml`` layer assets back into ``llm_svg`` in place.

    Every inline SVG is validated before anything changes, so a rejected base
    is left untouched. Returns the ids of the restored layers.
    """
    pending: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
    checked: Dict[str, Dict[str, Any]] = {}
    for layer in _iter_layers(base.get("layers") if isinstance(base, dict) else None):
        asset = layer.get("asset")
        if layer.get("type") != "layer" or not isinstance(asset, dict):
            continue
        url = asset.get("url")
        if not _is_inline_svg_url(url):
            continue
        layer_id = str(layer.get("id") or layer.get("name") or "<unknown>")[:80]
        if url not in checked:
            svg = _sanitize_svg(_decode_data_uri(url, layer_id), layer_id)
            checked[url] = _restored_asset(svg, layer_id)
        pending.append((asset, checked[url], layer_id))

    for asset, restored, _ in pending:
        prompt = asset.get("prompt")
        asset.update(restored)
        asset["prompt"] = prompt if isinstance(prompt, str) else ""
        asset.pop("width", None)
        asset.pop("height", None)
    return [layer_id for _, _, layer_id in pending]
