"""Rebuild full-canvas layer images from a split example, to try `kiwibeat split --from-layers`.

    python examples/split/full_canvas_layers.py <example folder holding request.json> <output folder>

`--from-layers` takes full-canvas, aligned layer images: every layer at the picture's size,
transparent outside its element, as an image tool exports them. The examples keep the cropped
layers that `kiwibeat split` wrote; this script pastes each one back at its `layer_positions`
box on a transparent canvas of `canvas_size` and saves them as 00.png, 01.png, ... (bottom to
top, the order of `layer_urls`). Needs Pillow.
"""
import json
import sys
from pathlib import Path

from PIL import Image


def main() -> int:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    folder, out = Path(sys.argv[1]), Path(sys.argv[2])
    request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    size = tuple(request["canvas_size"])
    for index, (url, box) in enumerate(zip(request["layer_urls"], request["layer_positions"])):
        x, y, w, h = box
        layer = Image.open(folder / url).convert("RGBA")
        if layer.size != (w, h):
            layer = layer.resize((w, h), Image.LANCZOS)
        canvas = Image.new("RGBA", size, (0, 0, 0, 0))
        canvas.paste(layer, (x, y))          # copies the pixels, alpha included
        path = out / f"{index:02d}.png"
        canvas.save(path)
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
