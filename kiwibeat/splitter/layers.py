"""Pure helpers shared by the public splitters: decode returned images,
crop a layer to its visible pixels, map boxes from the provider's canvas to
the reference image's canvas, drop empty layers, name layer files.

Boxes are ``[x, y, w, h]`` in pixels. "Visible" means alpha above
``ALPHA_THRESHOLD`` (the same threshold the pipeline uses when it measures
layer images), so faint anti-aliasing noise does not widen a box.

Helpers raise ``ValueError``; the splitters turn that into ``SplitterError``.
"""

from __future__ import annotations

import base64
import binascii
import io
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..core.local_files import sniff_image
from ..core.validators.layout_overlap import ALPHA_THRESHOLD, alpha_bbox

Box = Tuple[float, float, float, float]
Size = Tuple[int, int]

# A layer whose visible box is smaller than this (px²) is noise: dropped.
MIN_LAYER_AREA = 16
# Two canvases whose aspect ratios differ by less than this (relative) are
# the same canvas at another resolution.
ASPECT_TOLERANCE = 0.01
# An image is opaque (a background, or a composite of the whole design) when
# at least OPAQUE_SHARE of its pixels have alpha >= OPAQUE_ALPHA. A share,
# not the single most transparent pixel: generated images carry a few soft
# pixels (anti-aliased edges, rounded corners, encoder noise). Alpha 250 is
# 98% coverage, which looks opaque and absorbs rounding in resampled alpha.
# Letting 1% of the pixels be softer tolerates a fully soft 1-px border on
# any canvas from 400 px per side, or rounded corners of radius up to ~10% of
# a 1024 px side, while a cut-out element that leaves more than 1% of the
# canvas see-through is not opaque (one covering 99% acts as a background).
OPAQUE_ALPHA = 250
OPAQUE_SHARE = 0.99

_DATA_URL = re.compile(r"^data:[^,]*;base64,", re.IGNORECASE)
_SLUG = re.compile(r"[^a-z0-9]+")
# Names layer_file_name() gives (the only files ``kiwibeat split`` writes in layers/).
LAYER_FILE_NAME = re.compile(r"\d{2,}-[a-z0-9-]+\.png")


@dataclass
class PlacedLayer:
    """One layer, cropped to its visible pixels and expressed in the
    reference image's canvas: ``image`` (RGBA) is drawn at ``box``."""

    image: Any
    box: Tuple[int, int, int, int]
    role: str
    provider_index: int
    category: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)

    def png_bytes(self) -> bytes:
        out = io.BytesIO()
        self.image.save(out, format="PNG", optimize=False)
        return out.getvalue()


def decode_base64_image(data: Any) -> bytes:
    """Bytes of a base64 image (a bare string or a ``data:...;base64,`` URL).
    ``ValueError`` when it is not base64 or not a PNG/JPEG/WebP/GIF image."""
    if not isinstance(data, str) or not data.strip():
        raise ValueError("the image data is empty")
    text = _DATA_URL.sub("", data.strip())
    text = "".join(text.split())
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("the image data is not valid base64") from None
    sniff_image(raw)  # ValueError when it is not a supported image
    return raw


def open_rgba(raw: bytes) -> Any:
    """The first frame of image ``raw`` as a loaded RGBA Pillow image."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            return image.convert("RGBA")
    except Exception as exc:
        raise ValueError(f"cannot decode the image: {exc}") from None


def image_size(raw: bytes) -> Size:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(raw)) as image:
            return int(image.size[0]), int(image.size[1])
    except Exception as exc:
        raise ValueError(f"cannot read the image size: {exc}") from None


def is_opaque(image: Any, min_alpha: int = OPAQUE_ALPHA, share: float = OPAQUE_SHARE) -> bool:
    """True when at least ``share`` of the pixels of ``image`` have alpha
    ``>= min_alpha`` (one pass over the alpha histogram)."""
    if "A" not in image.getbands():
        return True
    histogram = image.getchannel("A").histogram()
    total = sum(histogram)
    return total > 0 and sum(histogram[min_alpha:]) >= share * total


def same_aspect(a: Sequence[float], b: Sequence[float], tolerance: float = ASPECT_TOLERANCE) -> bool:
    return abs(math.log((a[0] / a[1]) / (b[0] / b[1]))) <= tolerance


def visible_box(image: Any, threshold: int = ALPHA_THRESHOLD) -> Optional[List[int]]:
    """``[x, y, w, h]`` of the visible pixels; None for an empty layer
    (nothing visible, or a box smaller than ``MIN_LAYER_AREA``)."""
    box = alpha_bbox(image, threshold)
    if box is None or box[2] * box[3] < MIN_LAYER_AREA:
        return None
    return box


def place_full_canvas(image: Any, *, canvas: Size, source: Size,
                      threshold: int = ALPHA_THRESHOLD) -> Optional[Tuple[Any, Tuple[int, int, int, int]]]:
    """A full-canvas layer ``image`` (it covers the provider's ``canvas``,
    which may be at another resolution than the reference image ``source``):
    ``(cropped image, box in source pixels)``, or None when it is empty."""
    box = visible_box(image, threshold)
    if box is None:
        return None
    x, y, w, h = box
    crop = image.crop((x, y, x + w, y + h))
    return to_source(crop, (x, y, w, h), canvas=canvas, source=source)


def place_in_region(image: Any, region: Box, *, canvas: Size, source: Size,
                    threshold: int = ALPHA_THRESHOLD) -> Optional[Tuple[Any, Tuple[int, int, int, int]]]:
    """A layer ``image`` that shows only ``region`` (``[x1, y1, x2, y2]`` in
    the provider's ``canvas``): ``(cropped image, box in source pixels)``, or
    None when it is empty. The image is stretched over the region."""
    box = visible_box(image, threshold)
    if box is None:
        return None
    x1, y1, x2, y2 = region
    fx = (x2 - x1) / image.size[0]
    fy = (y2 - y1) / image.size[1]
    x, y, w, h = box
    crop = image.crop((x, y, x + w, y + h))
    return to_source(crop, (x1 + x * fx, y1 + y * fy, w * fx, h * fy), canvas=canvas, source=source)


def to_source(crop: Any, box: Box, *, canvas: Size, source: Size) -> Tuple[Any, Tuple[int, int, int, int]]:
    """``crop`` (drawn at ``box`` in ``canvas``) mapped to the ``source``
    canvas: each axis is scaled on its own, the box is rounded to whole
    pixels and kept inside the canvas, and the image is resampled when its
    pixel size no longer matches the box."""
    sx = source[0] / canvas[0]
    sy = source[1] / canvas[1]
    x, y, w, h = box
    x0 = _clamp(round(x * sx), 0, source[0] - 1)
    y0 = _clamp(round(y * sy), 0, source[1] - 1)
    x1 = _clamp(round((x + w) * sx), x0 + 1, source[0])
    y1 = _clamp(round((y + h) * sy), y0 + 1, source[1])
    width, height = x1 - x0, y1 - y0
    if crop.size != (width, height):
        from PIL import Image

        crop = crop.resize((width, height), Image.LANCZOS)
    return crop, (int(x0), int(y0), int(width), int(height))


def parse_region(raw: Any) -> Optional[Box]:
    """``[x1, y1, x2, y2]`` with finite numbers and a positive area, else None."""
    if (not isinstance(raw, (list, tuple)) or len(raw) != 4
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in raw)):
        return None
    x1, y1, x2, y2 = (float(v) for v in raw)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def parse_canvas(raw: Any) -> Optional[Size]:
    """``[width, height]`` of positive whole numbers, else None."""
    if (not isinstance(raw, (list, tuple)) or len(raw) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                   or v <= 0 or int(v) != v for v in raw)):
        return None
    return int(raw[0]), int(raw[1])


def slug(text: Any, default: str = "layer") -> str:
    value = _SLUG.sub("-", str(text or "").lower()).strip("-")[:32].strip("-")
    return value or default


def layer_file_name(index: int, count: int, role: str) -> str:
    """``NN-<role>.png`` (wider numbers past 100 layers; matches ``LAYER_FILE_NAME``)."""
    width = max(2, len(str(max(0, count - 1))))
    return f"{str(index).zfill(width)}-{slug(role)}.png"


def background_first(layers: List[PlacedLayer]) -> List[PlacedLayer]:
    """``layers`` (bottom to top) with background layers moved to the bottom,
    the rest in their order."""
    return ([layer for layer in layers if layer.role == "background"]
            + [layer for layer in layers if layer.role != "background"])


def closest_choice(size: Sequence[float], choices: Sequence[str]) -> str:
    """The ``"W:H"`` choice nearest (in log ratio) to the aspect of ``size``."""
    target = math.log(size[0] / size[1])

    def distance(choice: str) -> float:
        w, _, h = choice.partition(":")
        return abs(math.log(float(w) / float(h)) - target)

    return min(choices, key=distance)


def _clamp(value: float, low: float, high: float) -> int:
    return int(max(low, min(high, value)))
