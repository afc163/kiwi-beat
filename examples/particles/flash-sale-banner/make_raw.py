"""Writes raw.json for this example: a hand-written answer standing in for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

The DSL must carry each image's exact `slot_url` from context.json (it depends on where the
repository is checked out), and the particle layers are copied from the context, so the answer is
produced by this script instead of being a fixed file.

Layers (1344 x 756, from `kiwibeat split`; the request keeps their positions as the rest layout):
  [0] violet backdrop with a light beam; the headphones' shadow is painted on the floor   background
  [1] purple-and-silver headphones                                                        main subject
  [4] gold starburst badge                                                                price badge
  [5] '50% OFF' (dark violet, split from the badge)                                       price badge
  [2] pink button plate                                                                   call to action
  [3] 'GRAB DEAL' label (white, split from the plate)                                     call to action
  No text is added: the only texts are the ones painted in [5] and [3].

Storyboard (4.0 s, loops, Mode B — always-on ad-delivery feed banner, seamless first-frame = last-frame):
  Frame 0.00 already shows the complete banner at full opacity (no fade-in, no fade-out; every
  animated track ends at 4.00 s on the exact value it started from at 0.00 s):
    0.00-4.00  background still; confetti falls behind everything (z 0.5)
    0.00-4.00  headphones (z 1.5) hover a compact 12 px on a smooth 2.0 s period (never drifting far
               from their painted floor shadow), coupled with a quarter-cycle lagging +/-1.8 deg tilt
    0.20, 2.20 GRAB DEAL button group (z 3.5) fires two double-beat heartbeats (punch 1.09 -> 0.98
               -> 1.06 -> 1.0, then dead-still hold), with a sparkle burst (z 2.8, behind the plate)
               ringing its outline on each beat
    1.25, 3.25 50% OFF badge group (z 2.2) gives a restrained answering micro-tick (-3 deg -> +2 deg
               -> 0 deg, 1.035 scale) in the quiet gap between CTA heartbeats so it stays readable
               and never upstages the headphones or button
  Stacking (z): background 0, confetti 0.5, headphones 1.5, badge group 2.2 (badge 0, text 1),
  sparkle 2.8, button group 3.5 (plate 0, label 1).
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
W, H, D = 1344, 756, 4.0
BEATS = (0.20, 2.20)                                      # CTA double-beat heartbeats & sparkle bursts
TICKS = (1.25, 3.25)                                      # restrained badge answering ticks

ARRIVE = [0.16, 1, 0.3, 1]       # CTA punch launches only (never used for continuous float)
FLOAT = [0.45, 0, 0.55, 1]       # smooth buoyant float / settle
SIN_IN = [0.12, 0, 0.39, 0]      # quarter-sine leaving peak/trough
SIN_OUT = [0.61, 1, 0.88, 1]     # quarter-sine approaching peak/trough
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
    """Exact seamless periodic wave over [0, D] (D must be an integer multiple of period),
    returning a track whose value at t=0 equals its value at t=D."""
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


def heartbeat_keys(t_start, punch=1.09, dip=0.98, pop=1.06):
    return [
        (t_start, None, LIN),
        (t_start + 0.16, [punch, punch, 1], ARRIVE),
        (t_start + 0.32, [dip, dip, 1], FLOAT),
        (t_start + 0.50, [pop, pop, 1], ARRIVE),
        (t_start + 0.72, [1, 1, 1], FLOAT),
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


def group(layer_id, name, composite, frame_idx, pivot, z, children, **props):
    fx, fy, fw, fh = boxes[frame_idx]
    for kid in children:
        kid["parent"] = layer_id
    layer = {"id": layer_id, "name": name, "type": "null", "parent": None, "width": fw, "height": fh,
             "description": {"self": "group: " + name, "composite": composite},
             "time_range": [0, D], "position": static([fx + pivot[0], fy + pivot[1], z]),
             "rotation": static([0, 0, 0]), "scale": static([1, 1, 1]),
             "anchor": static(pivot + [0]), "opacity": static(1), "children": children}
    layer.update(props)
    return layer


def child(idx, layer_id, name, frame_idx, z):
    x, y = boxes[idx][0] - boxes[frame_idx][0], boxes[idx][1] - boxes[frame_idx][1]
    return image(idx, layer_id, name, [0, 0], static([x, y, z]))


# --- headphones (z 1.5): seamless 12 px buoyant hover (2.0 s period) + quarter-cycle lagging +/-1.8 deg tilt
hx, hy, hw, hh = boxes[1]
HC = [hx + hw / 2, hy + hh / 2, 1.5]
headphones = image(
    1, "headphones", "purple-and-silver wireless headphones", [hw / 2, hh / 2],
    seamless_wave([HC[0], HC[1] - 6, 1.5], [0, -6, 0], period=2.0, first_peak=1.0),
    rotation=seamless_wave([0, 0, 0], [0, 0, 1.8], period=2.0, first_peak=1.5),
    scale=seamless_wave([1.01, 1.01, 1], [0.01, 0.01, 0], period=2.0, first_peak=1.0),
)

# --- badge with 50% OFF (z 2.2): calm at rest, restrained answering micro-tick between CTA beats
BADGE_PIVOT = [173, 171.5]
tick_rot, tick_scale = [], []
for t in TICKS:
    tick_rot += [(t, None, LIN), (t + 0.12, [0, 0, -3.0], FLOAT), (t + 0.26, [0, 0, 2.0], FLOAT), (t + 0.42, [0, 0, 0], FLOAT)]
    tick_scale += [(t, None, LIN), (t + 0.14, [1.035, 1.035, 1], FLOAT), (t + 0.42, [1, 1, 1], FLOAT)]
badge = group(
    "badge", "badge with 50% OFF", "gold starburst badge '50% OFF' with restrained answering micro-ticks",
    4, BADGE_PIVOT, 2.2,
    [child(4, "badge_plate", "gold starburst badge", 4, 0),
     child(5, "badge_text", "badge text '50% OFF'", 4, 1)],
    rotation=track([0, 0, 0], *tick_rot),
    scale=track([1, 1, 1], *tick_scale),
)

# --- button with GRAB DEAL (z 3.5): Mode B double-beat heartbeats with dead-still holds
CTA_PIVOT = [176, 55]
bx, by = boxes[2][0] + CTA_PIVOT[0], boxes[2][1] + CTA_PIVOT[1]
cta_beats = []
for t in BEATS:
    cta_beats += heartbeat_keys(t)
cta = group(
    "cta", "button with GRAB DEAL", "pink 'GRAB DEAL' button with double-beat heartbeats",
    2, CTA_PIVOT, 3.5,
    [child(2, "cta_plate", "pink button plate", 2, 0),
     child(3, "cta_label", "button label 'GRAB DEAL'", 2, 1)],
    scale=track([1, 1, 1], *cta_beats),
)

layers = [
    image(0, "bg", "violet backdrop with a light beam", [0, 0], static([0, 0, 0])),
    headphones,
    badge,
    cta,
]

# --- particle layers: confetti behind everything (z 0.5), sparkle_burst behind CTA plate (z 2.8)
for effect in ctx["particle_effects"]:
    for layer in copy.deepcopy(effect["particle_layers"]):
        x, y, _ = layer["position"]["value"]
        if layer["id"].startswith("kb_confetti_"):
            layer["position"]["value"] = [x, y, 0.5]
        elif layer["id"].startswith("kb_sparkle_burst_"):
            layer["width"] = layer["height"] = 460
            layer["position"]["value"] = [bx, by, 2.8]
            for burst in layer["particle"]["emission"]["bursts"]:
                burst["time"] = round(BEATS[0] + burst["time"], 2)
                burst["interval"] = round(BEATS[1] - BEATS[0], 2)
                burst["cycles"] = len(BEATS)
            bursts = layer["particle"]["emission"]["bursts"]
            layer["particle"]["options"]["maxCount"] = 2 * sum(burst["count"] for burst in bursts)
        layers.append(layer)

dsl = {"meta": {"name": "Flash sale banner", "duration": D, "fps": 30, "width": W, "height": H, "loop": True},
       "layers": layers}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, "with", len(layers), "root layers")
