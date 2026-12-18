"""Draw the textures of the ``confetti`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, white with soft shading so the particle colour tints them:

- ``textures/ribbon.png`` (64 x 128): a curled paper streamer;
- ``textures/paper.png`` (128 x 128): a 2 x 2 sheet of paper bits (strip,
  disc, triangle, square with a fold), one picked at random per particle.

Only Pillow is needed; the same input always gives the same bytes.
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


def ribbon(x: float, y: float):
    """A strip winding left and right down the texture; it looks twisted where it turns."""
    top, bottom, half_width = 10.0, 118.0, 6.0
    turns = 1.5
    phase = (y - top) / (bottom - top) * turns * 2 * math.pi
    centre = 32 + 15 * math.sin(phase)
    slope = 15 * math.cos(phase) * turns * 2 * math.pi / (bottom - top)
    distance = abs(x - centre) / math.sqrt(1 + slope * slope)
    body = 1 - smoothstep(half_width - 0.8, half_width + 0.8, distance)
    ends = smoothstep(top - 1, top + 2, y) * (1 - smoothstep(bottom - 2, bottom + 1, y))
    shade = 0.72 + 0.28 * abs(math.cos(phase))
    return shade, body * ends


def _paper_bit(cell: int, x: float, y: float):
    """One 64 x 64 cell of the paper sheet, ``x, y`` relative to its centre."""
    if cell == 0:   # a short strip
        inside = min(26 - abs(x), 9 - abs(y))
        return 0.95 - 0.12 * (y + 9) / 18, smoothstep(-0.8, 0.8, inside)
    if cell == 1:   # a disc with a soft fold shadow
        r = math.hypot(x, y)
        return 0.97 - 0.18 * smoothstep(-4, 4, x - 0.3 * y) * 0.6, 1 - smoothstep(17.2, 18.8, r)
    if cell == 2:   # a triangle
        # three half-planes around the centroid, circumradius about 24 px
        inside = min(
            y + 12,
            (-y + 24 - 1.732 * x) / 2,
            (-y + 24 + 1.732 * x) / 2,
        )
        return 0.9 + 0.08 * (x / 24), smoothstep(-0.8, 0.8, inside)
    # a square folded along its diagonal: the two halves catch different light
    inside = min(18 - abs(x), 18 - abs(y))
    shade = 0.98 if x > y else 0.8
    return shade, smoothstep(-0.8, 0.8, inside)


def paper(x: float, y: float):
    column, row = int(x // 64), int(y // 64)
    cell = row * 2 + column
    return _paper_bit(cell, x - column * 64 - 32, y - row * 64 - 32)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((64, 128), ribbon).save(OUT / "ribbon.png", optimize=True)
    render((128, 128), paper).save(OUT / "paper.png", optimize=True)


if __name__ == "__main__":
    main()
