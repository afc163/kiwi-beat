"""What the public splitters share: reading the reference image, preparing
the upload, turning the provider's layers into ``LayerSplitResult`` rows.

A public splitter has two entry points:

- ``decompose(raw_image_bytes)`` -> ``SplitLayers``: the provider call and
  the placement of every layer (cropped image + box in the reference
  image's pixels), bottom to top. ``kiwibeat split`` writes these to disk;
- ``split(image_url)`` -> ``[LayerSplitResult]`` (the ``LayerSplitter``
  protocol, used by ``generate`` for ``use_ref_splitter``): reads the image,
  decomposes it and saves every layer through ``store`` (``(bytes, file
  name) -> URL``), so ``url`` is a short ``file://`` or http(s) URL, never
  image data.

Capabilities (see ``splitter/base.py``): neither public provider reports
text layers, so ``needs_text_transcription`` is True; neither is trusted to
keep the source layer order with the layout rules that come with
``preserves_source_order``, so that is False. The layers still come bottom
to top in the provider's order, as a hint: ``kiwibeat split`` writes
``preserve_layer_order: false`` for both.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from ..core.errors import SplitterEmptyResultError, SplitterError
from ..core.image_resources import decode_raster_data_uri
from ..llm.redaction import redact_url, redact_url_in_text
from ..core.local_files import (
    MAX_LOCAL_IMAGE_BYTES,
    MAX_MODEL_IMAGE_BYTES,
    MAX_MODEL_IMAGE_SIDE,
    downscale_image,
    is_file_url,
    read_file_url,
    sniff_image,
)
from ..core.types import LayerSplitResult
from . import transport
from .layers import PlacedLayer, image_size, layer_file_name
from .settings import SPLIT_STAGE, SplitterSettings

logger = logging.getLogger(__name__)

Store = Callable[[bytes, str], str]

# Image types every public provider takes as input; others are re-encoded.
UPLOAD_TYPES = ("image/png", "image/jpeg", "image/webp")
_REFERENCE_FETCH_TIMEOUT = (10.0, 60.0)


@dataclass
class SplitLayers:
    """A decomposed reference image: ``layers`` bottom to top, boxes in the
    ``canvas_size`` (the reference image's pixel size)."""

    canvas_size: Tuple[int, int]
    layers: List[PlacedLayer]
    # True when the provider documents its layer order as bottom to top
    # (reported as ``layer_order``; the order is a hint either way).
    order_documented: bool = False
    notes: List[str] = field(default_factory=list)


class PublicLayerSplitter:
    """Base of the public adapters (``provider`` and ``_decompose`` are theirs)."""

    provider = ""
    preserves_source_order = False
    needs_text_transcription = True

    def __init__(self, settings: SplitterSettings, *, store: Optional[Store] = None,
                 layers_description: Optional[str] = None) -> None:
        self.settings = settings
        self.store = store
        self.layers_description = (layers_description or "").strip() or None

    # --- LayerSplitter protocol ------------------------------------------------

    def split(self, image_url: str) -> List[LayerSplitResult]:
        if self.store is None:
            raise self._error("no place to save the layer images (pass store= to the splitter)",
                              not_configured=True)
        result = self.decompose(read_reference(image_url, secrets=self.settings.secrets()))
        count = len(result.layers)
        metas: List[LayerSplitResult] = []
        for index, layer in enumerate(result.layers):
            try:
                url = self.store(layer.png_bytes(), layer_file_name(index, count, layer.role))
            except Exception as exc:
                raise self._error(f"saving layer {index} failed: {type(exc).__name__}: {exc}") from None
            extra = {
                "canvas_size": list(result.canvas_size),
                "splitter_provider": self.provider,
                "provider_index": layer.provider_index,
            }
            if layer.category:
                extra["provider_category"] = layer.category
            metas.append(LayerSplitResult(url=url, role_hint=layer.role, bbox=tuple(layer.box), extra=extra))
        for note in result.notes:
            logger.info("splitter_note provider=%s note=%s", self.provider, note)
        return metas

    # --- decomposition -----------------------------------------------------------

    def decompose(self, raw: bytes) -> SplitLayers:
        """Call the provider for image ``raw`` and place its layers. Every
        failure is a ``SplitterError`` / ``SplitterTimeoutError``; no usable
        layer at all is ``SplitterEmptyResultError``."""
        try:
            source = image_size(raw)
            upload, mime = upload_image(raw)
        except ValueError as exc:
            raise self._error(f"cannot read the reference image: {exc}") from None
        try:
            result = self._decompose(upload, mime, source)
        except SplitterError:
            raise
        except Exception as exc:  # malformed answers, undecodable images
            raise self._error(f"unexpected answer: {type(exc).__name__}: {exc}") from None
        if not result.layers:
            error = SplitterEmptyResultError(transport.redact(
                f"{self.provider} layer split returned no usable layer"
                + (f" ({'; '.join(result.notes)})" if result.notes else ""), self.settings.secrets()))
            error.stage = SPLIT_STAGE
            raise error
        return result

    def _decompose(self, upload: bytes, mime: str, source: Tuple[int, int]) -> SplitLayers:
        raise NotImplementedError

    def _error(self, message: str, *, not_configured: bool = False) -> SplitterError:
        error = transport.splitter_error(f"{self.provider} layer split: {message}", self.settings.secrets())
        if not_configured:
            error.not_configured = True
        return error


def upload_image(raw: bytes) -> Tuple[bytes, str]:
    """``(bytes, MIME type)`` to send: the image as it is when it is PNG,
    JPEG or WebP and at most ``MAX_MODEL_IMAGE_BYTES``; otherwise its first
    frame re-encoded (and downscaled to ``MAX_MODEL_IMAGE_SIDE``)."""
    mime = sniff_image(raw)
    if mime in UPLOAD_TYPES and len(raw) <= MAX_MODEL_IMAGE_BYTES:
        return raw, mime
    return downscale_image(raw, MAX_MODEL_IMAGE_SIDE)


def read_reference(url: str, *, secrets: List[str]) -> bytes:
    """Bytes of the reference image at ``url``: ``file://`` (read locally),
    ``data:`` (decoded) or http(s) (downloaded). ``SplitterError`` otherwise."""
    try:
        if is_file_url(url):
            return read_file_url(url, MAX_LOCAL_IMAGE_BYTES)
        scheme = url.split(":", 1)[0].lower() if ":" in url else ""
        if scheme == "data":
            return decode_raster_data_uri(url)[0]
        if scheme in ("http", "https"):
            import requests

            response = requests.get(url, timeout=_REFERENCE_FETCH_TIMEOUT)
            try:
                response.raise_for_status()
                content = response.content
            finally:
                response.close()
            if len(content) > MAX_LOCAL_IMAGE_BYTES:
                raise ValueError(f"larger than {MAX_LOCAL_IMAGE_BYTES} bytes")
            return content
        raise ValueError(f"unsupported URL scheme {scheme or '(none)'!r}")
    except Exception as exc:  # OSError, ValueError, ImageResourceError, requests errors
        text = redact_url_in_text(f"{type(exc).__name__}: {exc}", url)
        shown = "a data: URL" if url.lower().startswith("data:") else redact_url(url)
        raise transport.splitter_error(
            f"layer split: cannot read the reference image {shown}: {text}"[:600], secrets) from None
