"""Writes raw.json for this example: a hand-written answer standing in for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

The DSL must carry each image's exact `slot_url` from context.json (it depends on where the
repository is checked out), and the particle layers are copied from the context, so the answer is
produced by this script instead of being a fixed file.

Layers (1024 x 1024, from `kiwibeat split`; the request keeps their positions as the rest layout):
  [0] deep teal backdrop                                                            background
  [1] full-canvas, partly transparent dark vignette with the lime slice and the
      reflections of the bottle and the button baked in                            background overlay
  [3] blue soda bottle                                                              main subject
  [2] ice cube (translucent)                                                        decoration
  [4] turquoise button plate (with a soft shadow below it)                          call to action
  [5] 'TRY FRESH' label (split from the plate)                                      call to action
  [1] covers the whole canvas: it stays where it is, at scale 1, all the time (moving it would show
  its edges and drag the shading). The lime slice is baked into it, so the lime cannot move on its
  own and stays still. The ice cube sits over the lime's tip. No text is added.

Storyboard (5.0 s, Mode B — seamless first-frame = last-frame loop):
  0.00  background and vignette (with the lime) still, all the time
  0.00  bubbles rise over the whole canvas all the time (z 1.5), in front of the vignette, behind
        the ice, the bottle and the button (they start empty at every loop and reach the top after
        about 3.5 s: the reason for 5 s rather than 4)
  0.00  the bottle (z 3) floats smoothly up 10 px and back on a 2.5 s cycle (compact so it stays
        near its floor reflection), coupled with a quarter-cycle lagging +/-1.4 deg tilt
  0.00  the ice cube (z 2) bobs 10 px and turns +/-4.5 deg, half a cycle offset from the bottle
  0.45, 2.95  button and label (one group, z 4) fire two calm double-beat heartbeats (1.07 -> 0.99
              -> 1.045 -> 1.0) with long refreshing stillness holds in between
  Stacking (z): background 0, vignette 1, bubbles 1.5, ice 2, bottle 3, button group 4 (plate 0,
  label 1).
"""
import copy
import json
import math
import os
import sys

if len(sys.argv) != 3:
    sys.exit(__doc__)
context_dir, out_path = sys.argv[1], sys.argv[2]
with open(os.path.join(context_dir, "context.json"), encoding="utf-8") as fh:
    ctx = json.load(fh)
urls = [row["slot_url"] for row in ctx["layers"]]
boxes = [row["start_bbox"] for row in ctx["layers"]]      # [x, y, w, h] from layer_positions
W, H, D = 1024, 1024, 5.0

ARRIVE = [0.16, 1, 0.3, 1]       # CTA heartbeat punch only
FLOAT = [0.45, 0, 0.55, 1]       # smooth buoyant float / settle
SIN_IN = [0.12, 0, 0.39, 0]
SIN_OUT = [0.61, 1, 0.88, 1]
LIN = [0, 0, 1, 1]


def r(x, n=4):
    return round(x, n) + 0.0


def static(value):
    return {"a": False, "value": value}


def value_list(value):
    return [r(x) for x in value] if isinstance(value, list) else [r(value)]


def track(first, *keys):
    segments, t0, prev = [], 0.0, first
    for t1, value, easing in keys:
        value = prev if value is None else value
        if t1 - t0 > 1e-6:
            segments.append({"t": [r(t0), r(t1)], "start": value_list(prev), "end": value_list(value), "easing": easing})
        t0, prev = t1, value
    if D - t0 > 1e-6:
        segments.append({"t": [r(t0), r(D)], "start": value_list(prev), "end": value_list(prev), "easing": LIN})
    return {"a": True, "animation": segments}


def seamless_wave(base, amp, period, first_peak):
    q = period / 4.0

    def val(t):
        ph = math.sin(2.0 * math.pi * (t - first_peak) / period + math.pi / 2.0)
        return [b + a * ph for b, a in zip(base, amp)]

    k = math.ceil((0.0 - first_peak) / q - 1e-9)
    times = [0.0]
    while True:
        t = first_peak + k * q
        if t >= D - 1e-6:
            break
        if t > 1e-6:
            times.append(t)
        k += 1
    times.append(D)

    start_v = val(0.0)
    keys = []
    for idx, (t_a, t_b) in enumerate(zip(times[:-1], times[1:])):
        end_v = start_v if idx == len(times) - 2 else val(t_b)
        kq = round((t_a - first_peak) / q, 6)
        at_q = abs(kq - round(kq)) < 1e-6 and abs((t_b - t_a) - q) < 1e-6
        easing = (SIN_IN if round(kq) % 2 == 0 else SIN_OUT) if at_q else FLOAT
        keys.append((t_b, end_v, easing))
    return track(start_v, *keys)


def heartbeat_keys(t_start, punch=1.07, dip=0.99, pop=1.045):
    return [
        (t_start, None, LIN),
        (t_start + 0.17, [punch, punch, 1], ARRIVE),
        (t_start + 0.34, [dip, dip, 1], FLOAT),
        (t_start + 0.52, [pop, pop, 1], ARRIVE),
        (t_start + 0.76, [1, 1, 1], FLOAT),
    ]


def image(idx, layer_id, name, anchor, position, **props):
    w, h = boxes[idx][2], boxes[idx][3]
    layer = {"id": layer_id, "name": name, "type": "layer", "parent": None, "width": w, "height": h,
             "description": {"self": name, "composite": name},
             "asset": {"url": urls[idx], "source": "user", "format": "", "prompt": ""},
             "time_range": [0, D], "position": position, "rotation": static([0, 0, 0]),
             "scale": static([1, 1, 1]), "anchor": static(anchor + [0]), "opacity": static(1)}
    layer.update(props)
    return layer


# --- bottle (z 3): smooth 10 px buoyant float (2.5 s) + quarter-cycle lagging +/-1.4 deg tilt
bx, by, bw, bh = boxes[3]
B = [bx + bw / 2, by + bh / 2, 3]
bottle = image(
    3, "bottle", "blue soda bottle", [bw / 2, bh / 2],
    seamless_wave([B[0], B[1] - 5, 3], [0, -5, 0], period=2.5, first_peak=1.25),
    rotation=seamless_wave([0, 0, 0], [0, 0, 1.4], period=2.5, first_peak=1.875),
)

# --- ice cube (z 2): bobs and turns half a cycle offset from the bottle
ix, iy, iw, ih = boxes[2]
I = [ix + iw / 2, iy + ih / 2, 2]
ice = image(
    2, "ice", "ice cube", [iw / 2, ih / 2],
    seamless_wave([I[0], I[1] - 5, 2], [0, -5, 0], period=2.5, first_peak=0.0),
    rotation=seamless_wave([0, 0, 0], [0, 0, 4.5], period=2.5, first_peak=0.625),
)

# --- button with TRY FRESH (z 4): calm double-beat heartbeats with refreshing stillness holds
px, py, pw, ph = boxes[4]
PIVOT = [pw / 2, 43.5]
plate = image(4, "cta_plate", "turquoise button plate", [0, 0], static([0, 0, 0]), parent="cta")
label = image(5, "cta_label", "button label 'TRY FRESH'", [0, 0],
              static([boxes[5][0] - px, boxes[5][1] - py, 1]), parent="cta")
cta_beats = []
for t in (0.45, 2.95):
    cta_beats += heartbeat_keys(t)
cta = {"id": "cta", "name": "button with TRY FRESH", "type": "null", "parent": None, "width": pw, "height": ph,
       "description": {"self": "group: button plate with its label",
                       "composite": "turquoise 'TRY FRESH' button with calm double-beat heartbeats"},
       "time_range": [0, D], "position": static([px + PIVOT[0], py + PIVOT[1], 4]),
       "rotation": static([0, 0, 0]), "scale": track([1, 1, 1], *cta_beats),
       "anchor": static(PIVOT + [0]), "opacity": static(1), "children": [plate, label]}

layers = [
    image(0, "bg", "deep teal backdrop", [0, 0], static([0, 0, 0])),
    image(1, "vignette", "dark vignette with the lime slice and the floor reflections", [0, 0], static([0, 0, 1])),
    ice,
    bottle,
    cta,
]

for effect in ctx["particle_effects"]:
    for layer in copy.deepcopy(effect["particle_layers"]):
        x, y, _ = layer["position"]["value"]
        layer["position"]["value"] = [x, y, 1.5]
        if layer["id"] == "kb_bubbles_bubbles":
            layer["particle"]["emission"]["rateOverTime"] = [0, 9]
            layer["particle"]["options"]["maxCount"] = 60
        layers.append(layer)

dsl = {"meta": {"name": "Fresh beverage", "duration": D, "fps": 30, "width": W, "height": H, "loop": True},
       "layers": layers}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, "with", len(layers), "root layers")
