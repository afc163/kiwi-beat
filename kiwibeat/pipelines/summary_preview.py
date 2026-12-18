"""Vision-summary preview for transparent layer images.

The general vision model receives images flattened onto white, so a
transparent PNG with white title text or a white close icon looks blank and
gets summarised as an all-white transparent layer. Before summarising we composite the
image onto a solid background that contrasts with its own opaque pixels,
crop it to its alpha bounding box (with padding), bound the size and send it
as a ``data:`` URL. Opaque images get no preview (the original URL is sent).

Pure PIL; no I/O.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
from typing import Any, List, Optional

from ..prompts.layer_summary import BACKGROUND_LABELS, PREVIEW_NOTE

ALPHA_THRESHOLD = 16          # same visibility cut as layout_overlap.alpha_bbox
OPAQUE_ALPHA = 250
MIN_TRANSPARENT_SHARE = 0.01  # < 1% see-through pixels: treat as opaque
SOLID_ALPHA = 128             # pixels counted for the content colour statistics
LIGHT_LUMA = 200
DARK_LUMA = 60
TONE_SHARE = 0.15             # share of light (dark) pixels that needs a dark (light) background
MAX_SIDE = 1024
STATS_SIDE = 256
MAX_PNG_BYTES = 1_500_000     # larger previews are re-encoded as JPEG
MAX_DATA_URL_CHARS = 2_800_000

# kind -> (backdrop colour, its name in the summary prompt)
BACKGROUNDS = {
    "dark": ("#303030", BACKGROUND_LABELS["dark"]),
    "light": ("#E8E8E8", BACKGROUND_LABELS["light"]),
    "mid": ("#808080", BACKGROUND_LABELS["mid"]),
}


@dataclass
class SummaryPreview:
    data_url: str
    background: str             # "dark" | "light" | "mid"
    background_hex: str
    crop_box: List[int]         # [x, y, w, h] in source pixels
    size: List[int]             # preview pixel size
    image_format: str           # "png" | "jpeg"
    light_share: float
    dark_share: float

    @property
    def background_label(self) -> str:
        return BACKGROUNDS[self.background][1]

    def log_fields(self) -> dict:
        return {
            "summary_bg": self.background_hex,
            "summary_bg_kind": self.background,
            "summary_preview_size": self.size,
            "summary_preview_format": self.image_format,
            "summary_preview_chars": len(self.data_url),
        }


def prompt_note(preview: SummaryPreview) -> str:
    return PREVIEW_NOTE.format(label=preview.background_label)


def has_meaningful_transparency(image: Any) -> bool:
    alpha = _alpha(image)
    if alpha is None:
        return False
    hist = alpha.histogram()
    total = sum(hist) or 1
    return sum(hist[:OPAQUE_ALPHA]) / total >= MIN_TRANSPARENT_SHARE


def choose_background(light_share: float, dark_share: float) -> str:
    """Background kind that contrasts with the image's opaque pixels."""
    light = light_share >= TONE_SHARE
    dark = dark_share >= TONE_SHARE
    if light and dark:
        return "mid"
    if light:
        return "dark"
    if dark:
        return "light"
    # Mid-tone / colourful content: whichever extreme dominates decides.
    return "dark" if light_share >= dark_share else "light"


def prepare_summary_preview(image: Any) -> Optional[SummaryPreview]:
    """Composited preview for a transparent ``image``, else ``None``.

    ``None`` for opaque images (send the original URL) and for fully
    transparent ones (nothing to show either way).
    """
    from PIL import Image

    if not has_meaningful_transparency(image):
        return None
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    box = alpha.point([0] * (ALPHA_THRESHOLD + 1) + [255] * (255 - ALPHA_THRESHOLD)).getbbox()
    if not box:
        return None
    width, height = rgba.size
    pad = max(8, int(round(0.04 * max(box[2] - box[0], box[3] - box[1]))))
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(width, box[2] + pad), min(height, box[3] + pad))
    rgba = rgba.crop(box)
    if max(rgba.size) > MAX_SIDE:
        rgba.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)

    light_share, dark_share = _tone_shares(rgba)
    kind = choose_background(light_share, dark_share)
    hex_color = BACKGROUNDS[kind][0]
    canvas = Image.new("RGB", rgba.size, hex_color)
    canvas.paste(rgba.convert("RGB"), mask=rgba.getchannel("A"))

    data_url, fmt = _encode(canvas)
    return SummaryPreview(
        data_url=data_url,
        background=kind,
        background_hex=hex_color,
        crop_box=[int(box[0]), int(box[1]), int(box[2] - box[0]), int(box[3] - box[1])],
        size=list(canvas.size),
        image_format=fmt,
        light_share=round(light_share, 3),
        dark_share=round(dark_share, 3),
    )


def preview_from_bytes(content: bytes) -> Optional[SummaryPreview]:
    from PIL import Image

    with Image.open(BytesIO(content)) as image:
        image.load()
        return prepare_summary_preview(image)


def _alpha(image: Any):
    if image.mode in ("RGBA", "LA"):
        return image.getchannel("A")
    if image.mode in ("PA", "RGBa", "La") or (image.mode == "P" and "transparency" in image.info):
        return image.convert("RGBA").getchannel("A")
    return None


def _tone_shares(rgba: Any) -> tuple:
    """Share of solid (alpha >= 128) pixels that are light / dark."""
    from PIL import Image

    small = rgba.copy()
    if max(small.size) > STATS_SIDE:
        small.thumbnail((STATS_SIDE, STATS_SIDE), Image.BILINEAR)
    luma = small.convert("RGB").convert("L")
    alpha = small.getchannel("A")
    hist: List[int] = []
    # Faint-only artwork (e.g. a 40%-alpha white close icon) falls back to every visible pixel.
    for cut in (SOLID_ALPHA, ALPHA_THRESHOLD + 1):
        hist = luma.histogram(mask=alpha.point([0] * cut + [255] * (256 - cut)))
        if sum(hist):
            break
    total = sum(hist)
    if not total:
        return 0.0, 0.0
    return sum(hist[LIGHT_LUMA:]) / total, sum(hist[:DARK_LUMA + 1]) / total


def _encode(canvas: Any) -> tuple:
    buf = BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    fmt, mime = "png", "image/png"
    if buf.tell() > MAX_PNG_BYTES:
        buf = BytesIO()
        canvas.save(buf, format="JPEG", quality=88)
        fmt, mime = "jpeg", "image/jpeg"
    data_url = f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    if len(data_url) > MAX_DATA_URL_CHARS:  # pragma: no cover - 1024px JPEG stays far below
        buf = BytesIO()
        canvas.save(buf, format="JPEG", quality=70)
        fmt, mime = "jpeg", "image/jpeg"
        data_url = f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    return data_url, fmt
