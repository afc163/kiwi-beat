"""Draw the textures of the ``golden_rain`` preset (run: ``python draw_textures.py``).

Writes next to this file, straight (not premultiplied) RGBA on a transparent
background, in their own colours (the particles keep a white tint):

- ``textures/coin.png`` (128 x 128): a gold coin with a raised rim and a star;
- ``textures/envelope.png`` (96 x 128): a red gift-envelope token with a gold seal.

Both are generic shapes made up for this preset. Only Pillow is needed; the
same input always gives the same bytes.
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
    """``pixel(x, y) -> ((r, g, b), a)`` in 0..1 at pixel centres (pixel units)."""
    width, height = size
    data = []
    for y in range(height):
        for x in range(width):
            (r, g, b), a = pixel(x + 0.5, y + 0.5)
            a = min(1.0, max(0.0, a))
            data.append((round(min(1, max(0, r)) * 255), round(min(1, max(0, g)) * 255),
                         round(min(1, max(0, b)) * 255), round(a * 255) if a > 0.002 else 0))
    image = Image.new("RGBA", size)
    image.putdata(data)
    return image


def _star_points(outer: float, inner: float):
    points = []
    for index in range(10):
        radius = outer if index % 2 == 0 else inner
        angle = index * math.pi / 5
        points.append((radius * math.sin(angle), -radius * math.cos(angle)))
    return points


def star_distance(x: float, y: float, outer: float, inner: float) -> float:
    """Signed distance in pixels (> 0 inside) to a five-pointed star centred at 0, point up."""
    points = _star_points(outer, inner)
    nearest = float("inf")
    inside = False
    for index, (ax, ay) in enumerate(points):
        bx, by = points[index - 1]
        ex, ey = bx - ax, by - ay
        t = min(1.0, max(0.0, ((x - ax) * ex + (y - ay) * ey) / (ex * ex + ey * ey)))
        nearest = min(nearest, math.hypot(x - ax - ex * t, y - ay - ey * t))
        if (ay > y) != (by > y) and x < ax + (y - ay) * ex / ey:
            inside = not inside
    return nearest if inside else -nearest


GOLD_DARK = (0.62, 0.38, 0.05)
GOLD = (0.93, 0.68, 0.16)
GOLD_LIGHT = (1.0, 0.88, 0.45)


def coin(x: float, y: float):
    cx, cy = x - 64, y - 64
    r = math.hypot(cx, cy)
    alpha = 1 - smoothstep(58.2, 59.8, r)
    light = (-cx - cy) / 82  # lit from the upper left, -1..1
    if r > 49:      # raised rim
        rim = mix(GOLD, GOLD_LIGHT, max(0.0, light)) if light > 0 else mix(GOLD, GOLD_DARK, -light)
        groove = smoothstep(47.5, 50.5, r) * (1 - smoothstep(55.5, 58.5, r))
        colour = mix(GOLD_DARK, rim, 0.35 + 0.65 * groove)
    else:           # face with a raised star
        colour = mix(GOLD, GOLD_LIGHT, 0.25 + 0.3 * max(0.0, light) - 0.15 * max(0.0, -light))
        inside = star_distance(cx, cy + 2, 31, 13)
        if inside > -1.5:
            bevel = star_distance(cx + 1.5, cy + 3.5, 31, 13)
            raised = mix(GOLD_LIGHT, GOLD, 0.25) if bevel > 0 else mix(GOLD, GOLD_DARK, 0.45)
            colour = mix(colour, raised, smoothstep(-1.5, 1.0, inside))
    # specular streak across the upper left
    streak = math.exp(-((cx + cy + 46) / 7) ** 2) * (1 - smoothstep(30, 56, r)) * 0.45
    colour = mix(colour, (1.0, 0.98, 0.85), streak)
    return colour, alpha


RED_DARK = (0.66, 0.05, 0.08)
RED = (0.88, 0.12, 0.14)
RED_LIGHT = (0.97, 0.3, 0.27)


def envelope(x: float, y: float):
    cx, cy = x - 48, y - 64
    half_w, half_h, corner = 42.0, 60.0, 9.0
    qx, qy = abs(cx) - (half_w - corner), abs(cy) - (half_h - corner)
    outside = math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - corner
    alpha = 1 - smoothstep(-0.8, 0.8, outside)
    colour = mix(RED_LIGHT, RED, (cy + half_h) / (2 * half_h))
    # flap: the part above a curve that dips in the middle, a shade darker, with a soft lip
    flap_edge = -14 - 0.011 * cx * cx
    if cy < flap_edge + 2:
        colour = mix(colour, RED_DARK, 0.45 * smoothstep(flap_edge + 2, flap_edge - 2, cy))
    lip = math.exp(-((cy - flap_edge - 2.5) / 1.6) ** 2) * 0.35
    colour = mix(colour, RED_DARK, lip)
    # gold seal over the flap edge
    seal = math.hypot(cx, cy - flap_edge - 1)
    if seal < 15:
        ring = smoothstep(10.5, 12, seal)
        face = mix(GOLD_LIGHT, GOLD, (cy - flap_edge + 14) / 28)
        seal_colour = mix(face, GOLD_DARK, 0.5 * ring)
        diamond = 6.5 - (abs(cx) + abs(cy - flap_edge - 1))
        seal_colour = mix(seal_colour, GOLD_DARK, 0.4 * smoothstep(-0.8, 0.8, diamond))
        colour = mix(colour, seal_colour, 1 - smoothstep(13.2, 14.6, seal))
    # thin gold border
    border = math.exp(-((outside + 5) / 1.1) ** 2) * 0.7
    colour = mix(colour, GOLD, border)
    return colour, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((128, 128), coin).save(OUT / "coin.png", optimize=True)
    render((96, 128), envelope).save(OUT / "envelope.png", optimize=True)


if __name__ == "__main__":
    main()
