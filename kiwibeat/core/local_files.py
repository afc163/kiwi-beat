"""Local files behind ``file://`` URLs: path or URL, URL <-> path, bounded
reads, image sniffing and downscaling.

Defines no exception classes: every helper raises ``ValueError`` (``OSError``
from the file system passes through); callers wrap them in their own error
class. Messages name paths but never echo file contents.
"""

from __future__ import annotations

import io
import os
import re
import stat
import urllib.request
from pathlib import Path
from typing import Tuple, Union
from urllib.parse import urlsplit

# Byte caps. Every local image a request names (layer images, replacement
# images, the reference image) is read up to MAX_LOCAL_IMAGE_BYTES: by the
# request check, the size readers and the model client alike, so nothing the
# check accepts fails later because of its size. A local image larger than
# MAX_MODEL_IMAGE_BYTES (the same 16 MiB as an embedded data: image) is
# downscaled (longest side MAX_MODEL_IMAGE_SIDE px) before it is inlined
# into a model request.
MAX_LOCAL_IMAGE_BYTES = 64 * 1024 * 1024
MAX_MODEL_IMAGE_BYTES = 16 * 1024 * 1024
MAX_MODEL_IMAGE_SIDE = 2048

_SNIFFED_MIME = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}
_READ_CHUNK = 1024 * 1024
# A URL scheme prefix (RFC 3986) and a Windows drive letter.
_URL_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
_WINDOWS_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def is_file_url(value) -> bool:
    """True for a string whose URL scheme is ``file``."""
    if not isinstance(value, str):
        return False
    try:
        return urlsplit(value).scheme.lower() == "file"
    except ValueError:
        return False


def is_local_path(value: str) -> bool:
    """True when ``value`` is a file-system path, not a URL: it has no
    ``scheme:`` prefix, or the prefix is a Windows drive letter followed by
    ``\\`` or ``/``. Any other scheme (``s3:``, ``javascript:``, a misspelt
    ``httpx:``, ...) makes it a URL."""
    text = value.lstrip()
    return bool(_WINDOWS_DRIVE.match(text)) or not _URL_SCHEME.match(text)


def file_url_to_path(url: str) -> Path:
    """The absolute local path of a ``file://`` URL.

    Accepted: scheme ``file``, an empty or ``localhost`` host, no query or
    fragment, and a percent-decoded path that is absolute and has no NUL.
    """
    try:
        parts = urlsplit(url)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"not a valid file:// URL: {url!r}") from exc
    if parts.scheme.lower() != "file":
        raise ValueError(f"not a file:// URL: {url!r}")
    if parts.netloc not in ("", "localhost"):
        raise ValueError(f"a file:// URL must not name a host: {url!r}")
    if parts.query or parts.fragment:
        raise ValueError(f"a file:// URL must not have a query or fragment: {url!r}")
    path = urllib.request.url2pathname(parts.path)
    if "\x00" in path:
        raise ValueError("a file:// URL must not contain a NUL character")
    if not path or not os.path.isabs(path):
        raise ValueError(f"a file:// URL must hold an absolute path: {url!r}")
    return Path(path)


def path_to_file_url(path: Union[str, os.PathLike]) -> str:
    """``file://`` URL of ``path`` (resolved to an absolute path)."""
    return Path(path).resolve().as_uri()


def read_local_file(path: Union[str, os.PathLike], cap: int) -> bytes:
    """Read a regular file of at most ``cap`` bytes.

    The file is opened read-only (non-blocking where the platform has it, so a
    FIFO cannot block the open); the open descriptor must be a regular file no
    larger than ``cap``, and at most ``cap + 1`` bytes are read, so a file that
    grows while it is read still fails.
    """
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(os.fspath(path), flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"not a regular file: {os.fspath(path)}")
        if info.st_size > cap:
            raise ValueError(f"file is larger than {cap} bytes: {os.fspath(path)}")
        chunks = []
        total = 0
        while total <= cap:
            chunk = os.read(fd, min(_READ_CHUNK, cap + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > cap:
            raise ValueError(f"file is larger than {cap} bytes: {os.fspath(path)}")
        return b"".join(chunks)
    finally:
        os.close(fd)


def read_file_url(url: str, cap: int) -> bytes:
    """``read_local_file`` for the path of a ``file://`` URL."""
    return read_local_file(file_url_to_path(url), cap)


def sniff_image(raw: bytes) -> str:
    """MIME type of PNG, JPEG, WebP or GIF bytes (Pillow header check)."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as image:
            fmt = image.format
    except Exception as exc:
        raise ValueError("not a PNG, JPEG, WebP or GIF image") from exc
    mime = _SNIFFED_MIME.get(fmt or "")
    if mime is None:
        raise ValueError(f"unsupported image format {fmt!r}: only PNG, JPEG, WebP and GIF")
    return mime


def downscale_image(raw: bytes, max_side: int) -> Tuple[bytes, str]:
    """``(bytes, MIME type)`` of image ``raw`` (its first frame) with the
    longest side at most ``max_side`` px: PNG when it has an alpha channel or
    a transparent colour, else JPEG. ``ValueError`` when it cannot be decoded."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.draft(image.mode, (max_side, max_side))   # JPEG: decode at a reduced scale
            has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
            frame = image.convert("RGBA" if has_alpha else "RGB")
        frame.thumbnail((max_side, max_side))
        out = io.BytesIO()
        if has_alpha:
            frame.save(out, format="PNG")
            return out.getvalue(), "image/png"
        frame.save(out, format="JPEG", quality=90)
        return out.getvalue(), "image/jpeg"
    except Exception as exc:
        raise ValueError(f"cannot downscale the image: {exc}") from exc
