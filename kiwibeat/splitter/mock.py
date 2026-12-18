"""Deterministic layer-splitter stub for tests and dry-runs."""

from __future__ import annotations

from typing import List, Optional

from ..core.types import LayerSplitResult


class MockLayerSplitter:
    """Returns a fixed list of synthetic layer results.

    Default fixture: 3 layers at the same dummy URL with role hints.
    Override ``fixture`` to inject a different return value at construction time.
    """

    def __init__(self, fixture: Optional[List[LayerSplitResult]] = None) -> None:
        if fixture is not None:
            self._fixture = fixture
        else:
            self._fixture = [
                LayerSplitResult(
                    url=f"mock://layer_{i}.png",
                    role_hint=hint,
                    bbox=(0, 0, 100, 100),
                )
                for i, hint in enumerate(["背景", "前景主体", "装饰元素"])
            ]
        self.calls: List[str] = []

    def split(self, image_url: str) -> List[LayerSplitResult]:
        self.calls.append(image_url)
        # Return a copy so callers mutating the list don't affect future calls
        return list(self._fixture)
