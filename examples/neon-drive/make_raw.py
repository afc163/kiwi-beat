"""Build the Neon Drive timeline from the original pixel-art layers in request.json."""

import json
import sys
from pathlib import Path

context_dir, output = map(Path, sys.argv[1:])
ctx = json.loads((context_dir / "context.json").read_text(encoding="utf-8"))
width, height = ctx["request"]["canvas_size"]
duration = 4
linear = [0, 0, 1, 1]
smooth = [0.42, 0, 0.58, 1]


def still(value):
    return {"a": False, "value": value}


def track(keys, easing=linear):
    return {"a": True, "animation": [
        {"t": [t0, t1], "start": start, "end": end, "easing": easing}
        for (t0, start), (t1, end) in zip(keys, keys[1:])
    ]}


# Displacement relative to the camera, in pixels. The wheels also cover the road's travel.
drive = [(0, 0), (0.72, -110), (1.48, 152), (2.76, -98), (3.48, 104), (4, 0)]
thrust = [(0, 0.16), (0.68, 0.08), (0.78, 1), (0.97, 0.79), (1.19, 1),
          (1.46, 0.18), (2.71, 0.08), (2.81, 1), (3, 0.68), (3.19, 0.95),
          (3.46, 0.2), (4, 0.16)]
layers = []
for z, row in enumerate(ctx["layers"]):
    name = Path(row["slot_url"]).stem
    x, y, w, h = row["start_bbox"]
    ax, ay = w / 2, h / 2
    if name in ("boost", "tail"):
        ax = w - 12
    cx, cy = x + ax, y + ay
    layer = {
        "id": name, "name": name, "type": "layer", "parent": None,
        "description": {"self": name, "composite": name},
        "asset": {"source": "user", "url": row["slot_url"], "format": "", "prompt": ""},
        "width": w, "height": h, "time_range": [0, duration],
        "anchor": still([ax, ay, 0]), "position": still([cx, cy, z]),
        "scale": still([1, 1, 1]), "rotation": still([0, 0, 0]), "opacity": still(1),
    }
    if name in ("skyline", "docks", "lights", "road", "rail"):
        # Each strip ends with an exact copy of its first screen.
        assert w % width == 0 and w > width
        layer["position"] = track([(0, [cx, cy, z]), (duration, [cx - (w - width), cy, z])])
    elif name == "meteor":
        layer["position"] = track([(0, [cx, cy, z]), (1, [cx - 540, cy + 146, z]),
                                   (4, [cx - 540, cy + 146, z])])
        layer["opacity"] = track([(0, [0]), (0.28, [1]), (0.62, [1]), (1, [0]), (4, [0])])
    elif name != "sunset":
        layer["position"] = track([(t, [cx + dx, cy, z]) for t, dx in drive], smooth)
        if name in ("front", "rear"):
            # Three screens of road per loop, sixteen full turns for a 192 px circumference.
            layer["rotation"] = track([(t, [0, 0, 360 * (768 * t + dx) / 192]) for t, dx in drive])
        elif name == "boost":
            layer["scale"] = track([(t, [v, 0.4 + 0.6 * v, 1]) for t, v in thrust], smooth)
            layer["opacity"] = track([(t, [min(1, 2 * v)]) for t, v in thrust])
        elif name == "tail":
            layer["scale"] = track([(t, [0.45 + 0.65 * v, 1, 1]) for t, v in thrust], smooth)
        elif name == "car":
            layer["rotation"] = track([(t, [0, 0, 0.3 - 0.95 * v]) for t, v in thrust], smooth)
    layers.append(layer)

meta = {"name": "Neon Drive", "width": width, "height": height, "duration": duration, "fps": 30, "loop": True}
output.write_text(json.dumps({"meta": meta, "layers": layers}, indent=2), encoding="utf-8")
