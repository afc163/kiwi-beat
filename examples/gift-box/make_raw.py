"""Writes raw.json for this example: a hand-written answer standing in for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

The DSL must carry each image's exact `slot_url` from context.json, which depends on where the
repository is checked out, so the answer is produced by this script instead of being a fixed file.
"""
import json, math, os, sys
if len(sys.argv) != 3:
    sys.exit(__doc__)
context_dir, out_path = sys.argv[1], sys.argv[2]
ctx = json.load(open(os.path.join(context_dir, "context.json"), encoding="utf-8"))
urls = [row["slot_url"] for row in ctx["layers"]]
W, H, D = 750, 1000, 4.0
OUT = [0.16, 1, 0.3, 1]; IO = [0.42, 0, 0.58, 1]; BACK = [0.34, 1.56, 0.64, 1]
def static(v): return {"a": False, "value": v}
def _v(x): return x if isinstance(x, list) else [x]
def anim(*segs): return {"a": True, "animation": [{"t": [a, b], "start": _v(s), "end": _v(e), "easing": ez} for a, b, s, e, ez in segs]}
def image(idx, id, name, w, h, **kw):
    base = {"id": id, "name": name, "type": "layer", "parent": None, "width": w, "height": h,
            "description": {"self": name, "composite": name},
            "asset": {"url": urls[idx], "source": "user", "format": "", "prompt": ""},
            "time_range": [0, D], "position": static([0, 0, idx]), "rotation": static([0, 0, 0]),
            "scale": static([1, 1, 1]), "anchor": static([w / 2, h / 2, 0]), "opacity": static(1)}
    base.update(kw); return base
def text(id, name, content, w, h, size, color, **kw):
    base = {"id": id, "name": name, "type": "text", "parent": None, "width": w, "height": h,
            "description": {"self": name, "composite": name},
            "content": content, "font": "AlibabaPuHuiTi", "size": size, "color": color, "align": "center",
            "time_range": [0, D], "rotation": static([0, 0, 0]), "scale": static([1, 1, 1]),
            "anchor": static([0, 0, 0]), "opacity": static(1)}
    base.update(kw); return base
layers = [image(0, "bg", "background", W, H, anchor=static([0, 0, 0]))]
layers.append(image(1, "gift", "gift box", 320, 300, anchor=static([160, 300, 0]),
    position=anim((0, 0.5, [375, -40, 1], [375, 620, 1], [0.5, 0, 0.9, 0.6]), (0.5, 3.5, [375, 620, 1], [375, 620, 1], IO)),
    scale=anim((0.5, 0.62, [1, 1, 1], [1.12, 0.84, 1], OUT), (0.62, 0.95, [1.12, 0.84, 1], [1, 1, 1], BACK),
               (0.95, 1.6, [1, 1, 1], [1, 1, 1], IO),
               (1.6, 1.8, [1, 1, 1], [1.06, 1.06, 1], IO), (1.8, 2.0, [1.06, 1.06, 1], [1, 1, 1], IO),
               (2.0, 2.6, [1, 1, 1], [1, 1, 1], IO),
               (2.6, 2.8, [1, 1, 1], [1.06, 1.06, 1], IO), (2.8, 3.0, [1.06, 1.06, 1], [1, 1, 1], IO)),
    opacity=anim((0, 3.5, 1, 1, IO), (3.5, 4.0, 1, 0, IO))))
for i in range(6):
    ang = -math.pi / 2 + (i - 2.5) * 0.44
    ex, ey = round(375 + 300 * math.cos(ang)), round(470 + 250 * math.sin(ang))
    t0 = round(0.72 + i * 0.05, 2); z = 2 + i
    layers.append(image(2 + i, f"coin_{i+1}", f"coin {i+1}", 96, 96,
        position=anim((0, t0, [375, 400, z], [375, 400, z], IO), (t0, t0 + 0.6, [375, 400, z], [ex, ey, z], OUT), (t0 + 0.6, 3.3, [ex, ey, z], [ex, ey + 26, z], IO)),
        scale=anim((0, t0, [0.2, 0.2, 1], [0.2, 0.2, 1], IO), (t0, t0 + 0.35, [0.2, 0.2, 1], [1, 1, 1], BACK)),
        rotation=anim((0, t0, [0, 0, 0], [0, 0, 0], IO), (t0, 3.3, [0, 0, 0], [0, 0, (-1) ** i * 200], OUT)),
        opacity=anim((0, t0, 0, 0, IO), (t0, t0 + 0.12, 0, 1, IO), (t0 + 0.12, 3.0, 1, 1, IO), (3.0, 3.4, 1, 0, IO))))
for i, (x, y, s) in enumerate([(110, 330, 0.9), (650, 360, 0.7), (90, 760, 0.6), (665, 720, 1.0)]):
    t0 = round(1.0 + i * 0.22, 2); z = 8 + i
    layers.append(image(8 + i, f"star_{i+1}", f"star {i+1}", 80, 80, position=static([x, y, z]),
        scale=anim((0, t0, [0, 0, 1], [0, 0, 1], IO), (t0, t0 + 0.3, [0, 0, 1], [s, s, 1], BACK), (t0 + 0.3, t0 + 0.9, [s, s, 1], [s * 0.6, s * 0.6, 1], IO),
                   (t0 + 0.9, t0 + 1.5, [s * 0.6, s * 0.6, 1], [s, s, 1], IO), (t0 + 1.5, 3.2, [s, s, 1], [s, s, 1], IO), (3.2, 3.5, [s, s, 1], [0, 0, 1], IO)),
        rotation=anim((0, t0, [0, 0, 0], [0, 0, 0], IO), (t0, 3.5, [0, 0, 0], [0, 0, 90], IO))))
button = image(12, "cta", "button", 360, 96,
    position=anim((0, 1.6, [375, 1100, 12], [375, 1100, 12], IO), (1.6, 2.1, [375, 1100, 12], [375, 880, 12], OUT), (2.1, 4.0, [375, 880, 12], [375, 880, 12], IO)),
    scale=anim((0, 2.3, [1, 1, 1], [1, 1, 1], IO), (2.3, 2.6, [1, 1, 1], [1.08, 1.08, 1], IO), (2.6, 2.9, [1.08, 1.08, 1], [1, 1, 1], IO),
               (2.9, 3.2, [1, 1, 1], [1.08, 1.08, 1], IO), (3.2, 3.5, [1.08, 1.08, 1], [1, 1, 1], IO)),
    opacity=anim((0, 3.6, 1, 1, IO), (3.6, 4.0, 1, 0, IO)))
# A child does not inherit its parent's opacity in the players: the label fades with the button on its own.
button["children"] = [text("cta_text", "button label", "Claim now", 300, 50, 40, "#ffffff", parent="cta", position=static([180, 62, 1]),
                           opacity=anim((0, 3.6, 1, 1, IO), (3.6, 4.0, 1, 0, IO)))]
layers.append(button)
layers.append(text("title", "headline", "Open the gift", 640, 90, 68, "#b3261e",
    position=anim((0, 1.0, [375, 190, 20], [375, 190, 20], IO), (1.0, 1.5, [375, 190, 20], [375, 150, 20], OUT)),
    scale=anim((0, 1.0, [0.8, 0.8, 1], [0.8, 0.8, 1], IO), (1.0, 1.5, [0.8, 0.8, 1], [1, 1, 1], BACK)),
    opacity=anim((0, 1.0, 0, 0, IO), (1.0, 1.3, 0, 1, IO), (1.3, 3.5, 1, 1, IO), (3.5, 4.0, 1, 0, IO))))
dsl = {"meta": {"name": "Gift box", "duration": D, "fps": 30, "width": W, "height": H, "loop": True}, "layers": layers}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, "with", len(layers), "root layers")
