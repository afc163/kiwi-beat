"""Layer-splitter clients: turn a reference image into N layer URLs.

Built in: ``mock`` (tests and dry runs) and two public adapters configured
from ``KIWIBEAT_SPLIT_*`` (``splitter/settings.py``): ``gemini``
(``GeminiLayerSplitter``) and ``ming`` (``ImageEditsLayerSplitter``).
"""

from .base import LayerSplitter, build_public_splitter, build_splitter
from .gemini_layers import GeminiLayerSplitter
from .ming_public import ImageEditsLayerSplitter
from .mock import MockLayerSplitter
from .settings import SplitterSettings, load_splitter_settings

__all__ = [
    "GeminiLayerSplitter",
    "ImageEditsLayerSplitter",
    "LayerSplitter",
    "MockLayerSplitter",
    "SplitterSettings",
    "build_public_splitter",
    "build_splitter",
    "load_splitter_settings",
]
