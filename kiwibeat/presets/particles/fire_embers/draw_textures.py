"""Draw the textures of the ``fire_embers`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, in their own colours (the particle colour only warms them a little):

- ``textures/spark.png`` (64 x 64): a hot spark, a pale yellow centre in an
  orange glow;
- ``textures/ember.png`` (64 x 64): a glowing ember, a slightly uneven golden
  core in an orange-red glow.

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


WHITE_HOT = (1.0, 0.93, 0.62)
GOLD = (1.0, 0.78, 0.32)
ORANGE = (1.0, 0.5, 0.1)
RED = (0.92, 0.24, 0.06)


def spark(u: float, v: float):
    """A small hot point: solid white-yellow centre, an orange glow around it."""
    r = math.hypot(u, v)
    core = 1 - smoothstep(0.1, 0.26, r)
    glow = math.exp(-(r / 0.38) ** 2) * 0.8
    alpha = max(core, glow) * (1 - smoothstep(0.78, 0.98, r))
    colour = mix(WHITE_HOT, GOLD, smoothstep(0.04, 0.2, r))
    colour = mix(colour, ORANGE, smoothstep(0.16, 0.42, r))
    return colour, alpha


def ember(u: float, v: float):
    """A glowing ember: a slightly uneven golden core in an orange-red glow."""
    r = math.hypot(u, v)
    angle = math.atan2(v, u)
    # an uneven outline, so a spinning ember flickers in shape too
    wobble = 1 + 0.06 * math.sin(3 * angle + 0.6) + 0.04 * math.sin(5 * angle + 2.1)
    lump = r / wobble
    core = 1 - smoothstep(0.14, 0.32, lump)
    glow = math.exp(-(lump / 0.44) ** 2) * 0.7
    alpha = max(core, glow) * (1 - smoothstep(0.8, 0.98, r))
    colour = mix(WHITE_HOT, GOLD, smoothstep(0.0, 0.2, lump))
    colour = mix(colour, ORANGE, smoothstep(0.18, 0.4, lump))
    colour = mix(colour, RED, smoothstep(0.38, 0.75, lump))
    return colour, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((64, 64), spark).save(OUT / "spark.png", optimize=True)
    render((64, 64), ember).save(OUT / "ember.png", optimize=True)


if __name__ == "__main__":
    main()
