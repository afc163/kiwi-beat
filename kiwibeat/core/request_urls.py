"""Scheme and local-file check of the URLs a request carries.

``run`` calls ``check_request_urls`` twice: right after the config is loaded
(before ``normalize_for_run``, which may fetch a base DSL) and right after it
(which may derive ``layer_urls`` from a base DSL). HTTP references are not
fetched here. Splitter results (``LayerSplitResult.url``) come from injected
code and are not checked.

``file_references_in_dsl`` lists the ``file://`` image references inside a
DSL; the edit pipelines reject a base DSL that has any when file URLs are off
(``edit_common.resolve_base``).
"""

from __future__ import annotations

import re
from typing import Any, Iterator, List, Tuple
from urllib.parse import urlsplit

from .errors import RouterError
from .image_resources import MAX_BASE_INPUT_BYTES
from .local_files import (
    MAX_LOCAL_IMAGE_BYTES,
    file_url_to_path,
    is_file_url,
    is_local_path,
    read_local_file,
    sniff_image,
)
from .types import AgentInput

_WEB_SCHEMES = ("http", "https")
# A file: reference inside inline SVG text (an href/src attribute or a CSS url()).
_SVG_FILE_REFERENCE = re.compile(r"""(?i)(?:\bhref|\bsrc)\s*=\s*["']?\s*file:|url\(\s*["']?\s*file:""")


def _shown(value, limit: int = 120) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _references(inp: AgentInput) -> Iterator[Tuple[str, object, bool, int]]:
    """``(field, value, is_image, byte cap)`` of every URL to check."""
    for index, url in enumerate(inp.layer_urls or []):
        yield f"layer_urls[{index}]", url, True, MAX_LOCAL_IMAGE_BYTES
    # None or "" means no reference image (as the router reads it). Not always
    # sent to the model as it is (a splitter may read it), and the model
    # client downscales a large one, so it has the layer-image cap.
    if inp.ref_image_url not in (None, ""):
        yield "ref_image_url", inp.ref_image_url, True, MAX_LOCAL_IMAGE_BYTES
    replacements = inp.replacement_assets or {}
    if not isinstance(replacements, dict):
        raise RouterError("replacement_assets must be an object {layer_id: url}")
    for key, url in replacements.items():
        yield f"replacement_assets[{key!r}]", url, True, MAX_LOCAL_IMAGE_BYTES
    # A blank string base_dsl means no base (as the edit pipelines read it).
    if isinstance(inp.base_dsl, str) and inp.base_dsl.strip():
        yield "base_dsl", inp.base_dsl.strip(), False, MAX_BASE_INPUT_BYTES


def check_request_urls(inp: AgentInput, *, allow_file_urls: bool) -> None:
    """Raise ``RouterError`` (INVALID_REQUEST) for a URL the request cannot use.

    Allowed schemes: ``http``, ``https``, ``data`` (images only, not a string
    ``base_dsl``) and ``file`` when ``allow_file_urls``. Anything else,
    including bare paths and empty strings, is rejected. A ``file://``
    reference must be a well-formed URL of a readable regular file under its
    size cap, and for image fields a PNG, JPEG, WebP or GIF image.
    """
    for field, value, is_image, cap in _references(inp):
        if not isinstance(value, str) or not value.strip():
            raise RouterError(f"{field} must be an http(s), data: or file:// URL, got {_shown(value)}")
        try:
            scheme = urlsplit(value).scheme.lower()
        except ValueError as exc:
            raise RouterError(f"{field} is not a valid URL: {_shown(value)} ({exc})") from None
        if scheme in _WEB_SCHEMES or (scheme == "data" and is_image):
            continue
        if scheme == "file":
            if not allow_file_urls:
                raise RouterError(
                    f"{field}: file:// URLs are not allowed by this configuration "
                    "(allow_file_urls is off)"
                )
            _check_file(field, value, is_image, cap)
            continue
        allowed = "http(s), data: or file://" if is_image else "http(s) or file://"
        if not scheme or is_local_path(value):   # a Windows drive letter is not a scheme
            raise RouterError(
                f"{field} must be an {allowed} URL, got {_shown(value)}; "
                "give a local file as a file:// URL"
            )
        raise RouterError(
            f"{field} must be an {allowed} URL, got unsupported URL scheme {scheme!r}: {_shown(value)}"
        )


def _check_file(field: str, url: str, is_image: bool, cap: int) -> None:
    try:
        path = file_url_to_path(url)
    except ValueError as exc:
        raise RouterError(f"{field}: {exc}") from None
    try:
        raw = read_local_file(path, cap)
    except (OSError, ValueError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        raise RouterError(f"{field}: cannot read local file {path}: {reason}") from None
    if is_image:
        try:
            sniff_image(raw)
        except ValueError as exc:
            raise RouterError(f"{field}: local file {path} is not a usable image: {exc}") from None


def file_references_in_dsl(dsl: Any) -> List[str]:
    """Paths (``layers[0].children[1].asset.url``) of ``file://`` image
    references in a DSL.

    Images live in ``layer.asset.url`` (any layer type, any depth); inline
    SVG text (``asset.svg``) is checked for a ``file:`` href/src or CSS
    ``url()`` too. Particle and text layers carry no image URL elsewhere.
    """
    found: List[str] = []

    def walk(layers: Any, prefix: str) -> None:
        if not isinstance(layers, list):
            return
        for index, layer in enumerate(layers):
            if not isinstance(layer, dict):
                continue
            path = f"{prefix}[{index}]"
            asset = layer.get("asset")
            if isinstance(asset, dict):
                if is_file_url(asset.get("url")):
                    found.append(f"{path}.asset.url")
                svg = asset.get("svg")
                if isinstance(svg, str) and _SVG_FILE_REFERENCE.search(svg):
                    found.append(f"{path}.asset.svg")
            walk(layer.get("children"), f"{path}.children")

    if isinstance(dsl, dict):
        walk(dsl.get("layers"), "layers")
    return found
