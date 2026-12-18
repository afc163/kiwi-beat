"""Real pixel size of an image URL/path (http, https or file)."""
from __future__ import annotations

import io
import time
from typing import Tuple

from .local_files import MAX_LOCAL_IMAGE_BYTES, is_file_url, read_file_url

# Some CDNs intermittently drop TLS connections during the handshake. Retry a
# couple of times before giving up. A browser-ish UA also dodges the
# bare-bones SSL filters on some edge caches.
_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "image/*,*/*;q=0.8",
}
_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF_S = 0.4


def fetch_image_size(
    url: str,
    timeout: Tuple[float, float] = (5.0, 15.0),
    retries: int = _RETRY_ATTEMPTS,
    *,
    allow_file_urls: bool = True,
) -> Tuple[int, int]:
    """Return (width, height) of the image at ``url``. Supports http/https/file.
    Retries transient connection failures up to ``retries`` total attempts;
    raises on the final attempt. Callers that need a fast probe pass a small
    timeout + ``retries=1``. A ``file://`` URL is read locally (at most 64 MiB)
    and is refused with ``allow_file_urls=False``."""
    from PIL import Image

    attempts = max(1, int(retries))
    if is_file_url(url):
        if not allow_file_urls:
            raise ValueError(f"file:// URLs are not allowed by this configuration: {url}")
        data = read_file_url(url, MAX_LOCAL_IMAGE_BYTES)
    elif url.startswith(("http://", "https://")):
        import requests
        last_exc: Exception | None = None
        data = b""
        for attempt in range(1, attempts + 1):
            try:
                resp = requests.get(url, timeout=timeout, headers=_DEFAULT_HEADERS, stream=False)
                resp.raise_for_status()
                data = resp.content
                break
            except Exception as exc:
                last_exc = exc
                if attempt < attempts:
                    time.sleep(_RETRY_BACKOFF_S * attempt)
        else:
            # Every retry failed: raise the last exception.
            raise last_exc if last_exc else RuntimeError("fetch failed without exception")
    else:
        raise ValueError(f"unsupported URL scheme: {url!r}")

    img = Image.open(io.BytesIO(data))
    return int(img.width), int(img.height)
