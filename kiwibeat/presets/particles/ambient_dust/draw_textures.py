"""Draw the textures of the ``ambient_dust`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, in warm light colours (the particle colour shifts them between
pale gold and amber):

- ``textures/mote.png`` (64 x 64): a small light mote, a soft bright point in
  a wide warm glow;
- ``textures/orb.png`` (64 x 64): an out-of-focus light orb, an even disc
  with a wide soft edge.

Every edge pixel is fully transparent. Only Pillow is needed; the same input
always gives the same bytes.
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


def mix(a, b, t: float):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def render(size, pixel) -> Image.Image:
    """``pixel(u, v) -> ((r, g, b), a)`` in 0..1, with ``u, v`` in -1..1 at pixel centres."""
    width, height = size
    data = []
    for y in range(height):
        v = (y + 0.5) / height * 2 - 1
        for x in range(width):
            u = (x + 0.5) / width * 2 - 1
            (r, g, b), a = pixel(u, v)
            a = min(1.0, max(0.0, a))
            data.append((round(min(1, max(0, r)) * 255), round(min(1, max(0, g)) * 255),
                         round(min(1, max(0, b)) * 255), round(a * 255) if a > 0.002 else 0))
    image = Image.new("RGBA", size)
    image.putdata(data)
    return image


PALE = (1.0, 0.95, 0.74)
GOLD = (1.0, 0.76, 0.34)
SOFT_GOLD = (1.0, 0.8, 0.46)


def mote(u: float, v: float):
    """A light mote: a small bright centre fading into a wide warm glow."""
    r = math.hypot(u, v)
    core = 1 - smoothstep(0.05, 0.2, r)
    glow = math.exp(-(r / 0.4) ** 2)
    alpha = min(1.0, 0.45 * core + 0.7 * glow) * (1 - smoothstep(0.75, 0.98, r))
    colour = mix(PALE, GOLD, smoothstep(0.04, 0.45, r))
    return colour, alpha


def orb(u: float, v: float):
    """An out-of-focus light: an even, softly edged disc, paler in the middle."""
    r = math.hypot(u, v)
    disc = 1 - smoothstep(0.34, 0.94, r)
    alpha = 0.86 * disc * (1 - smoothstep(0.9, 0.99, r))
    colour = mix(PALE, SOFT_GOLD, smoothstep(0.05, 0.75, r))
    return colour, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((64, 64), mote).save(OUT / "mote.png", optimize=True)
    render((64, 64), orb).save(OUT / "orb.png", optimize=True)


if __name__ == "__main__":
    main()
