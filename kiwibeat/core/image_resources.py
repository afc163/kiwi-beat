"""Request-scoped publication of embedded raster images, without temporary files."""

from __future__ import annotations

import base64
import binascii
import io
import uuid
import warnings
from typing import Callable, Optional
from urllib.parse import urlsplit

from PIL import Image

from .errors import ImageResourceError
from .local_files import file_url_to_path, is_file_url

MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_IMAGE_PIXELS = 16 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 64 * 1024 * 1024
MAX_IMAGE_COUNT = 256
MAX_BASE_INPUT_BYTES = 96 * 1024 * 1024
_FORMATS = {
    "image/png": ("PNG", "png"),
    "image/jpeg": ("JPEG", "jpg"),
    "image/webp": ("WEBP", "webp"),
    "image/gif": ("GIF", "gif"),
}

# Uploader used by an ``ImageResources`` built without one: ``(bytes, file
# name) -> HTTP(S) or file:// URL``. Read at call time. None (the default):
# the instance's ``fallback_uploader`` is used (``run`` passes the local image
# store), and without one publishing an embedded image fails with
# ``ImageResourceError``.
DEFAULT_UPLOADER: Optional[Callable[[bytes, str], str]] = None


def decode_raster_data_uri(value: str) -> tuple[bytes, str]:
    """Validate the encoded bytes; preserve the original image, including alpha."""
    header, sep, encoded = value.partition(",")
    mime = header[5:-7].lower() if header.lower().endswith(";base64") else ""
    if not sep or mime not in _FORMATS:
        raise ImageResourceError("an embedded asset must be a Base64 PNG/JPEG/WebP/GIF image")
    if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise ImageResourceError("an embedded image is over the 16 MiB per-image limit")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ImageResourceError("an embedded image has invalid Base64") from exc
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ImageResourceError("an embedded image is empty or over the 16 MiB per-image limit")
    expected, extension = _FORMATS[mime]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as img:
                if img.format != expected:
                    raise ImageResourceError("an embedded image does not match its declared type")
                if img.width * img.height > MAX_IMAGE_PIXELS:
                    raise ImageResourceError("an embedded image is over the 16M pixel limit")
                img.verify()
            with Image.open(io.BytesIO(raw)) as img:
                img.load()
    except ImageResourceError:
        raise
    except Exception as exc:
        raise ImageResourceError("an embedded image cannot be decoded") from exc
    return raw, extension


def _published_url(url) -> bool:
    """An uploader result: ``http(s)`` with a host, or a valid ``file://`` URL."""
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme in ("https", "http"):
        return bool(parsed.netloc)
    if is_file_url(url):
        try:
            file_url_to_path(url)
        except ValueError:
            return False
        return True
    return False


class ImageResources:
    """Cache only source strings and URLs, never decoded images or disk paths."""

    def __init__(
        self,
        uploader: Optional[Callable[[bytes, str], str]] = None,
        *,
        fallback_uploader: Optional[Callable[[bytes, str], str]] = None,
    ):
        # Resolution order: uploader, DEFAULT_UPLOADER, fallback_uploader.
        self._uploader = uploader
        self._fallback_uploader = fallback_uploader
        self._urls: dict[str, str] = {}
        self.uploaded_bytes = 0

    @property
    def uploaded_count(self) -> int:
        return len(self._urls)

    def url(self, value: str) -> str:
        if not isinstance(value, str) or not value.startswith("data:"):
            return value
        if value in self._urls:
            return self._urls[value]
        if len(self._urls) >= MAX_IMAGE_COUNT:
            raise ImageResourceError("a request embeds more than 256 images")
        raw, extension = decode_raster_data_uri(value)
        if self.uploaded_bytes + len(raw) > MAX_TOTAL_IMAGE_BYTES:
            raise ImageResourceError("a request embeds more than 64 MiB of images")
        try:
            uploader = self._uploader
            if uploader is None:
                uploader = DEFAULT_UPLOADER
            if uploader is None:
                uploader = self._fallback_uploader
            if uploader is None:
                raise ValueError("no image uploader configured")
            url = uploader(raw, f"image_{uuid.uuid4().hex}.{extension}")
            if not _published_url(url):
                raise ValueError("uploader did not return an HTTP(S) or file:// URL")
        except Exception as exc:
            # Do not put encoded images, credentials or SDK payloads into errors.
            raise ImageResourceError("uploading an image failed: no usable URL was returned") from exc
        self._urls[value] = url
        self.uploaded_bytes += len(raw)
        return url

    def normalize_dsl(self, dsl: dict) -> None:
        """Change only image asset URLs on a trusted working copy."""
        def walk(layers):
            for layer in layers or []:
                if not isinstance(layer, dict):
                    continue
                asset = layer.get("asset")
                if layer.get("type") == "layer" and isinstance(asset, dict):
                    url = asset.get("url")
                    if isinstance(url, str) and url.startswith("data:"):
                        asset["url"] = self.url(url)
                walk(layer.get("children"))
        walk(dsl.get("layers"))

    def normalize_lottie(self, lottie: dict) -> None:
        """Keep refId, dimensions and transforms; publish inline asset pixels."""
        for asset in lottie.get("assets") or []:
            value = asset.get("p")
            if isinstance(value, str) and value.startswith("data:"):
                asset.update(p=self.url(value), u="", e=0)
