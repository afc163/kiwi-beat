"""Converter hook: DSL → Lottie and Lottie → GE.

Pipelines reach the format converters only through a ``Converter``
(``PipelineDeps.converter``). No converter is built in: ``default_converter()``
returns ``None``, and without one the pipelines skip the compile and can
only return DSL
(``output_format`` IR, the default); ``orchestrator.run`` rejects a Lottie or
GE request with ``RouterError`` before any model call. Pass ``converter=`` to
``orchestrator.run`` to convert.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Protocol, Tuple


class Converter(Protocol):
    """Format conversion used by the pipelines."""

    def dsl_to_lottie(
        self,
        dsl: Dict[str, Any],
        *,
        image_asset_mode: str = "base64",
        alpha_bleed: bool = True,
    ) -> Tuple[Any, Dict[str, Any]]:
        """Return ``(composition, lottie_dict)``; raise ``IRConvertError`` or
        ``LottieConvertError`` on failure."""
        ...

    def lottie_to_ge(self, lottie: Dict[str, Any], *, work_dir: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Return ``(ge_dict, metadata)``; raise ``LottieConvertError`` on failure."""
        ...


def default_converter() -> Optional[Converter]:
    """The built-in converter: none (``None``)."""
    return None
