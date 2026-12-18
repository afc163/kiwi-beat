"""LayerSplitter protocol + factory."""

from __future__ import annotations

from typing import Callable, List, Optional, Protocol

from ..config import AgentConfig
from ..core.types import LayerSplitResult


class LayerSplitter(Protocol):
    """Decompose a reference image into N independent layer URLs.

    A splitter may also define these optional boolean capability attributes
    (read with ``splitter_capability``; only ``True`` counts, missing means False):

    - ``preserves_source_order``: the returned layers are in bottom-to-top
      source order and carry the layout the pipeline must keep;
    - ``needs_text_transcription``: the splitter does not report text layers,
      so layer summaries should also transcribe text baked into the images.

    The returned ``LayerSplitResult.url`` values come from the splitter itself
    and are not checked like request URLs (``core/request_urls.py``).
    """

    def split(self, image_url: str) -> List[LayerSplitResult]: ...


def splitter_capability(splitter, name: str) -> bool:
    """True only when the boolean capability attribute ``name`` is ``True``.

    Anything else (absent, or a truthy non-bool such as an unspecced mock's
    child attribute) is False.
    """
    return getattr(splitter, name, False) is True


def build_splitter(config: AgentConfig) -> Optional[LayerSplitter]:
    """The built-in splitter ``config.splitter_impl`` names, or None.

    - ``"mock"``: the fixed-N stub for tests and dry runs;
    - ``"gemini"`` / ``"ming"``: the public adapters
      (``gemini_layers.GeminiLayerSplitter``,
      ``ming_public.ImageEditsLayerSplitter``), configured from the
      ``KIWIBEAT_SPLIT_*`` environment variables (``splitter/settings.py``).
      Their layer images are saved in the local image store
      (``config.asset_dir``, ``file://`` URLs) when file URLs are allowed,
      else through ``core.image_resources.DEFAULT_UPLOADER``. A missing key
      or nowhere to save the layers is a ``SplitterError`` marked
      ``not_configured`` (``SPLITTER_NOT_CONFIGURED``);
    - None or anything else: None (a real splitter can always be passed to
      ``orchestrator.run(..., splitter=...)``).

    Splitter results (``LayerSplitResult.url``) are not checked like request URLs.
    """
    impl = str(getattr(config, "splitter_impl", None) or "").strip().lower()
    if impl == "mock":
        from .mock import MockLayerSplitter
        return MockLayerSplitter()
    from .settings import PROVIDERS, load_splitter_settings

    if impl in PROVIDERS:
        return build_public_splitter(load_splitter_settings(impl), store=_layer_store(config))
    return None


def build_public_splitter(settings, *, store: Optional[Callable[[bytes, str], str]] = None,
                          layers_description: Optional[str] = None):
    """The public adapter for ``settings.provider`` (``SplitterSettings``)."""
    if settings.provider == "gemini":
        from .gemini_layers import GeminiLayerSplitter
        return GeminiLayerSplitter(settings, store=store, layers_description=layers_description)
    from .ming_public import ImageEditsLayerSplitter
    return ImageEditsLayerSplitter(settings, store=store, layers_description=layers_description)


def _layer_store(config: AgentConfig) -> Callable[[bytes, str], str]:
    from ..core import image_resources
    from ..core.errors import SplitterError
    from ..storage.local import LocalImageStore
    from .settings import SPLIT_STAGE

    asset_dir = getattr(config, "asset_dir", None)
    if getattr(config, "allow_file_urls", True) and asset_dir is not None:
        return LocalImageStore(asset_dir)
    if image_resources.DEFAULT_UPLOADER is not None:
        return image_resources.DEFAULT_UPLOADER
    error = SplitterError(
        "The layer splitter has nowhere to save the layer images: allow file URLs with an asset "
        "folder (KIWIBEAT_ALLOW_FILE_URLS / KIWIBEAT_ASSET_DIR) or install an image uploader"
    )
    error.not_configured = True
    error.stage = SPLIT_STAGE
    raise error
