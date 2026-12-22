"""Draw the textures of the ``snow_drift`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, in icy white and pale blue (a cool blue edge keeps them readable on
light backgrounds):

- ``textures/flake.png`` (64 x 64): an out-of-focus snowflake close to the
  camera, a soft white disc fading through pale blue;
- ``textures/crystal.png`` (96 x 96): a small, sharp six-armed ice crystal
  with side branches and a faint glow.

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


WHITE = (1.0, 1.0, 1.0)
ICE = (0.86, 0.93, 1.0)
COOL = (0.56, 0.7, 0.9)
DEEP = (0.4, 0.55, 0.82)


def flake(u: float, v: float):
    """A near flake out of focus: an even soft disc, white in the middle, cool blue at the rim."""
    r = math.hypot(u, v)
    disc = 1 - smoothstep(0.18, 0.88, r)
    alpha = 0.9 * disc * (1 - smoothstep(0.86, 0.98, r))
    colour = mix(WHITE, ICE, smoothstep(0.1, 0.5, r))
    colour = mix(colour, COOL, smoothstep(0.45, 0.85, r))
    return colour, alpha


def _segment(px: float, py: float, ax: float, ay: float, bx: float, by: float):
    """Distance from (px, py) to the segment a-b, and how far along it (0..1) the nearest point is."""
    dx, dy = bx - ax, by - ay
    t = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy), t


ARM = 0.86
# side branches: (where on the arm, length); they leave the arm at 60 degrees
BRANCHES = ((0.34, 0.26), (0.56, 0.2), (0.74, 0.12))


def crystal(u: float, v: float):
    """A six-armed ice crystal: tapering arms with side branches, a small hexagonal hub."""
    r = math.hypot(u, v)
    angle = math.atan2(v, u) + math.pi / 2       # one arm points straight up
    sector = (angle + math.pi / 6) % (math.pi / 3) - math.pi / 6
    x, y = r * math.cos(sector), abs(r * math.sin(sector))  # fold into one half-arm
    distance, along = _segment(x, y, 0, 0, ARM, 0)
    width = 0.042 * (1 - 0.6 * along)
    for start, length in BRANCHES:
        bx, by = start + length * math.cos(math.pi / 3), length * math.sin(math.pi / 3)
        d, t = _segment(x, y, start, 0, bx, by)
        if d - 0.03 * (1 - 0.6 * t) < distance - width:
            distance, width = d, 0.03 * (1 - 0.6 * t)
    aa = 1.6 / 96
    stroke = 1 - smoothstep(width - aa, width + aa, distance)
    hub = 1 - smoothstep(0.1 - aa, 0.1 + aa, r * math.cos(sector))   # a hexagon
    body = max(stroke, hub * 0.9)
    glow = math.exp(-(distance / 0.07) ** 2) * 0.32 + math.exp(-(r / 0.3) ** 2) * 0.18
    alpha = max(body, glow) * (1 - smoothstep(0.9, 0.99, r))
    edge = 1 - smoothstep(0.0, width * 0.8, width - distance) if body > 0 else 1.0
    colour = mix(WHITE, DEEP, 0.8 * edge)
    return colour, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((64, 64), flake).save(OUT / "flake.png", optimize=True)
    render((96, 96), crystal).save(OUT / "crystal.png", optimize=True)


if __name__ == "__main__":
    main()
