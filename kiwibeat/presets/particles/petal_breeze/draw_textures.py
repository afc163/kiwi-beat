"""Draw the texture of the ``petal_breeze`` preset (run: ``python draw_textures.py``).

Writes ``textures/petals.png`` (128 x 128) next to this file: a 2 x 2 sheet of
four soft petals (a broad petal with a notch, a rounded one, a slender curved
one and a small folded one), one picked at random per particle. Straight (not
premultiplied) RGBA on a transparent background; each petal runs from a deeper
pink base to a pale tip with a faint crease, and the particle colour shifts its
tint. The edges of the sheet and of every cell are fully transparent. Only
Pillow is needed; the same input always gives the same bytes.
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


BASE = (0.9, 0.42, 0.6)     # deeper pink where the petal was attached
MIDDLE = (0.97, 0.66, 0.77)
TIP = (1.0, 0.88, 0.92)


# Each petal: (half length, widest half width, how far up the widest point is (0..1),
#              notch depth, bend, fold) in pixels of a 64 x 64 cell.
PETALS = (
    (26.0, 17.0, 0.62, 5.0, 0.0, False),    # a broad petal with a notch at the tip
    (25.0, 14.0, 0.55, 0.0, 0.0, False),    # a rounded petal
    (27.0, 10.5, 0.6, 2.0, 4.0, False),     # a slender petal, curved to one side
    (20.0, 15.0, 0.5, 0.0, 0.0, True),      # a small petal folded along its middle
)


def _petal(cell: int, x: float, y: float):
    """One petal, ``x, y`` in pixels from the cell centre (y down); the base points down."""
    half, wide, peak, notch, bend, fold = PETALS[cell]
    s = (half - y) / (2 * half)              # 0 at the base, 1 at the tip
    if s <= -0.05 or s >= 1.05:
        return (0, 0, 0), 0.0
    x -= bend * (s - 0.5) ** 2 * 4 - bend    # bend the centre line
    sc = min(1.0, max(0.0, s))
    # half width along the petal: narrow base, widest at ``peak``, rounded tip
    if sc < peak:
        w = wide * math.sin(math.pi / 2 * (sc / peak)) ** 0.85
    else:
        w = wide * math.cos(math.pi / 2 * ((sc - peak) / (1 - peak))) ** 0.55
    from_tip = half + y
    inside = min(w - abs(x), from_tip + 0.5, half - y + 0.5)
    if notch > 0 and from_tip < notch * 1.2:    # a small V cut into the tip
        inside = min(inside, abs(x) * 1.6 - (notch - from_tip))
    alpha = smoothstep(-1.2, 1.2, inside)
    colour = mix(BASE, MIDDLE, smoothstep(0.0, 0.45, sc))
    colour = mix(colour, TIP, smoothstep(0.4, 0.95, sc))
    crease = math.exp(-(x / 1.6) ** 2) * smoothstep(0.05, 0.25, sc) * (1 - smoothstep(0.55, 0.85, sc))
    colour = mix(colour, BASE, 0.35 * crease)
    rim = 1 - smoothstep(0.0, 3.5, inside)
    colour = mix(colour, (1.0, 0.95, 0.97), 0.3 * rim * smoothstep(0.3, 0.8, sc))
    if fold and x < 0:
        colour = mix(colour, BASE, 0.28)
    alpha *= 0.94 - 0.1 * rim
    return colour, alpha


def petals(x: float, y: float):
    column, row = int(x // 64), int(y // 64)
    lx, ly = x - column * 64 - 32, y - row * 64 - 32
    colour, alpha = _petal(row * 2 + column, lx, ly)
    # keep every cell's border clear so neighbouring petals never bleed into each other
    alpha *= 1 - smoothstep(29.0, 31.5, max(abs(lx), abs(ly)))
    return colour, alpha


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render((128, 128), petals).save(OUT / "petals.png", optimize=True)


if __name__ == "__main__":
    main()
