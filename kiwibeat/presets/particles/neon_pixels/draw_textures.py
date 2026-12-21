"""Draw the textures of the ``neon_pixels`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, white so the particle colour (cyan, magenta, electric green) tints
them:

- ``textures/pixels.png`` (128 x 128): a 2 x 2 sheet of pixel shapes (a solid
  square, a hollow square, two squares touching at a corner, a short bar of
  three squares), each in a soft glow; one is picked at random per particle;
- ``textures/digits.png`` (128 x 64): a 2 x 1 sheet of the digits 0 and 1 in a
  3 x 5 block font, built from squares (no font file), in a soft glow.

The edges of each sheet and of every cell are fully transparent. Only Pillow is
needed; the same input always gives the same bytes.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parent / "textures"


def smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge0 == edge1:
        return 0.0 if x < edge0 else 1.0
    t = min(1.0, max(0.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3 - 2 * t)


def render(size, pixel) -> Image.Image:
    """``pixel(x, y) -> (shade, alpha)`` in 0..1 at pixel centres (pixel units)."""
    width, height = size
    data = []
    for y in range(height):
        for x in range(width):
            shade, alpha = pixel(x + 0.5, y + 0.5)
            alpha = min(1.0, max(0.0, alpha))
            level = round(min(1.0, max(0.0, shade)) * 255)
            data.append((level, level, level, round(alpha * 255) if alpha > 0.002 else 0))
    image = Image.new("RGBA", size)
    image.putdata(data)
    return image


def _box_distance(x: float, y: float, cx: float, cy: float, half: float) -> float:
    """Signed distance in pixels to an axis-aligned square (< 0 inside)."""
    dx, dy = abs(x - cx) - half, abs(y - cy) - half
    outside = math.hypot(max(dx, 0.0), max(dy, 0.0))
    return outside + min(max(dx, dy), 0.0)


def _glowing(distance: float, x: float, y: float, reach: float = 9.0):
    """Shade and alpha of a shape at signed ``distance``: crisp body, soft glow, clear cell border."""
    body = 1 - smoothstep(-0.6, 0.6, distance)
    glow = 0.6 * math.exp(-(max(distance, 0.0) / reach) ** 2)
    alpha = max(body, glow) * (1 - smoothstep(26.0, 31.0, max(abs(x), abs(y))))
    return 1.0, alpha


# The four pixel shapes: lists of (centre x, centre y, half size) squares, x/y from the cell centre.
SHAPES = (
    [(0, 0, 11)],                                   # a solid square
    None,                                           # a hollow square (drawn below)
    [(-6, -6, 6), (6, 6, 6)],                       # two squares touching at a corner
    [(-12, 0, 5), (0, 0, 5), (12, 0, 5)],           # a short bar of three squares
)


def pixels(x: float, y: float):
    column, row = int(x // 64), int(y // 64)
    lx, ly = x - column * 64 - 32, y - row * 64 - 32
    cell = row * 2 + column
    if SHAPES[cell] is None:
        distance = max(_box_distance(lx, ly, 0, 0, 12), -_box_distance(lx, ly, 0, 0, 6))
    else:
        distance = min(_box_distance(lx, ly, cx, cy, half) for cx, cy, half in SHAPES[cell])
    return _glowing(distance, lx, ly)


# 3 x 5 block glyphs, top row first.
GLYPHS = (
    ("###", "#.#", "#.#", "#.#", "###"),   # 0
    (".#.", "##.", ".#.", ".#.", "###"),   # 1
)
BLOCK = 6.0       # one glyph block, in pixels
GAP = 0.8         # a thin dark seam between blocks, like a pixel grid


def digits(x: float, y: float):
    column = int(x // 64)
    lx, ly = x - column * 64 - 32, y - 32
    glyph = GLYPHS[column]
    distance = math.inf
    for row, line in enumerate(glyph):
        for col, mark in enumerate(line):
            if mark == "#":
                cx, cy = (col - 1) * BLOCK, (row - 2) * BLOCK
                distance = min(distance, _box_distance(lx, ly, cx, cy, BLOCK / 2 - GAP / 2))
    return _glowing(distance, lx, ly, reach=6.0)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((128, 128), pixels).save(OUT / "pixels.png", optimize=True)
    render((128, 64), digits).save(OUT / "digits.png", optimize=True)


if __name__ == "__main__":
    main()
