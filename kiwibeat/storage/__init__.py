"""Image stores usable as uploaders (``(raw bytes, file name) -> URL``)."""

from .local import LocalImageStore

__all__ = ["LocalImageStore"]
