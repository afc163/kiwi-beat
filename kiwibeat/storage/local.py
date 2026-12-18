"""Content-addressed local image store returning ``file://`` URLs."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Union

from ..core.local_files import path_to_file_url, sniff_image

# File extensions kept from the uploader's file name; anything else is
# derived from the image bytes.
_EXTENSIONS = ("png", "jpg", "jpeg", "webp", "gif")
_MIME_EXTENSIONS = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


class LocalImageStore:
    """An image uploader (``(raw bytes, file name) -> URL``) that writes into a
    local folder.

    Each image is stored once as ``<root>/<first 32 hex of sha256>.<ext>``;
    only the extension of ``filename`` is used (lower-cased, one of
    png/jpg/jpeg/webp/gif, else derived from the bytes). Writes go through a
    temporary file in the same folder and ``os.replace``; an existing file of
    the same size is reused. The folder is created on the first write. Returns
    the ``file://`` URL of the stored file.
    """

    def __init__(self, root: Union[str, os.PathLike]):
        self.root = Path(root)

    def __call__(self, raw: bytes, filename: str) -> str:
        data = bytes(raw)
        name = f"{hashlib.sha256(data).hexdigest()[:32]}.{self._extension(data, filename)}"
        path = self.root / name
        if not (path.is_file() and path.stat().st_size == len(data)):
            self.root.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.root), prefix=".tmp-", suffix=".part")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        return path_to_file_url(path)

    @staticmethod
    def _extension(raw: bytes, filename: str) -> str:
        suffix = os.path.splitext(os.path.basename(str(filename or "")))[1].lower().lstrip(".")
        if suffix in _EXTENSIONS:
            return suffix
        return _MIME_EXTENSIONS[sniff_image(raw)]
