"""Draw the textures of the ``bubbles`` preset (run: ``python draw_textures.py``).

Writes ``textures/bubble.png`` (128 x 128) and ``textures/speck.png`` (64 x 64)
next to this file: straight (not premultiplied) RGBA, transparent background,
every edge pixel fully transparent. Only Pillow is needed; the same input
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


def bubble(u: float, v: float):
    """A soap bubble: faint body, brighter rim, one big and one small highlight."""
    r = math.hypot(u, v)
    aa = 2.5 / 128
    inside = 1 - smoothstep(0.94 - aa, 0.94 + aa, r)
    body = 0.08 + 0.32 * (r / 0.94) ** 6
    rim = math.exp(-((r - 0.89) / 0.045) ** 2) * 0.55
    alpha = inside * min(1.0, body + rim)
    # upper-left highlight: a tilted ellipse
    hu, hv = u + 0.36, v + 0.40
    cu, cv = math.cos(0.7), math.sin(0.7)
    eu, ev = hu * cu + hv * cv, -hu * cv + hv * cu
    highlight = 1 - smoothstep(0.75, 1.0, math.hypot(eu / 0.24, ev / 0.12))
    small = 1 - smoothstep(0.6, 1.0, math.hypot(u - 0.42, v - 0.50) / 0.07)
    alpha = max(alpha, inside * max(highlight * 0.85, small * 0.6))
    # a sky-blue film (visible on light backgrounds too), white highlights
    white = max(highlight, small)
    red = 0.55 + 0.45 * white
    green = 0.78 + 0.22 * white
    return red, green, 1.0, alpha


def speck(u: float, v: float):
    """A soft round glow with a bright centre."""
    r = math.hypot(u, v)
    glow = math.exp(-(r / 0.42) ** 2)
    core = 1 - smoothstep(0.05, 0.22, r)
    alpha = (0.75 * glow + 0.25 * core) * (1 - smoothstep(0.8, 1.0, r))
    return 1.0, 0.98, 0.9, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((128, 128), bubble).save(OUT / "bubble.png", optimize=True)
    render((64, 64), speck).save(OUT / "speck.png", optimize=True)


if __name__ == "__main__":
    main()
