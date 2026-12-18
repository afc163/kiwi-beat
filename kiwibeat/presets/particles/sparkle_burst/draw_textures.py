"""Draw the textures of the ``sparkle_burst`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, white so the particle colour tints them:

- ``textures/spark.png`` (64 x 64): a hot dot with a soft halo;
- ``textures/star.png`` (128 x 128): a four-pointed twinkle with faint diagonals.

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
    """``pixel(u, v) -> (r, g, b, a)`` in 0..1, with ``u, v`` in -1..1 at pixel centres."""
    width, height = size
    data = []
    for y in range(height):
        v = (y + 0.5) / height * 2 - 1
        for x in range(width):
            u = (x + 0.5) / width * 2 - 1
            r, g, b, a = pixel(u, v)
            a = min(1.0, max(0.0, a))
            data.append((round(r * 255), round(g * 255), round(b * 255), round(a * 255) if a > 0.002 else 0))
    image = Image.new("RGBA", size)
    image.putdata(data)
    return image


def spark(u: float, v: float):
    r = math.hypot(u, v)
    core = 1 - smoothstep(0.12, 0.3, r)
    halo = math.exp(-(r / 0.45) ** 2) * 0.55
    alpha = max(core, halo) * (1 - smoothstep(0.85, 1.0, r))
    return 1.0, 1.0, 1.0, alpha


def _ray(along: float, across: float, length: float, width: float) -> float:
    """A ray that tapers from ``width`` at the centre to nothing at ``length``."""
    if abs(along) >= length:
        return 0.0
    taper = 1 - abs(along) / length
    return math.exp(-(across / (width * taper + 1e-6)) ** 2) * taper ** 0.6


def star(u: float, v: float):
    r = math.hypot(u, v)
    main = max(_ray(u, v, 0.95, 0.09), _ray(v, u, 0.95, 0.09))
    d1, d2 = (u + v) / math.sqrt(2), (u - v) / math.sqrt(2)
    diagonal = 0.45 * max(_ray(d1, d2, 0.5, 0.05), _ray(d2, d1, 0.5, 0.05))
    core = 1 - smoothstep(0.06, 0.2, r)
    glow = math.exp(-(r / 0.3) ** 2) * 0.5
    alpha = min(1.0, max(main, diagonal, core, glow)) * (1 - smoothstep(0.92, 1.0, max(abs(u), abs(v))))
    return 1.0, 1.0, 1.0, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((64, 64), spark).save(OUT / "spark.png", optimize=True)
    render((128, 128), star).save(OUT / "star.png", optimize=True)


if __name__ == "__main__":
    main()
