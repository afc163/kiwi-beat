"""Writes raw.json for this example: a hand-written answer standing in for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

The DSL must carry each image's exact `slot_url` from context.json (it depends on where the
repository is checked out), and the particle layers are copied from the context, so the answer is
produced by this script instead of being a fixed file.

Layers (864 x 1152, from `kiwibeat split`; the request keeps their positions as the rest layout):
  [0] peach backdrop with a cream stage; the gift's shadow is painted on the stage   background
  [1] red-and-gold gift box, tilted, hovering over the stage                          main subject
  [2] orange button plate                                                             call to action
  [3] 'OPEN GIFT' label (white, split from the plate)                                 call to action
  No text is added: the only text is the label painted in [3].

Storyboard (4.0 s, loops, Mode A — 3-Act campaign showpiece with curtain reset):
  Act 1 (0.00-1.00 s) — staggered tactile reveal:
    0.00  background still, all the time (stays opaque through the curtain)
    0.00  confetti falls over the whole scene behind the gift box (z 0.5) for 2.5D depth
    0.05  gift drops 48 px onto the pedestal with stretch and a -5 deg -> 1.5 deg -> 0 deg
          straighten, lands at 0.45 s with a bottom-anchored squash (1.08 / 0.92), rebounds
          (0.97 / 1.03) and settles by 0.75 s; sparkle bursts in front of the gift at 0.45 s
    0.50  OPEN GIFT button group rises 24 px and punches in (scale 0.84 -> 1.07 -> 1.0 by 1.00 s)
  Act 2 (1.00-3.82 s) — compact grounded hover + follow-through & heartbeat CTA:
    1.10-3.80  gift hovers a compact 12 px above rest (1.35 s period, stays close to its painted
               pedestal shadow) with a coupled subtle breath and a quarter-cycle lagging +/-2.2 deg
               tilt follow-through
    1.20, 2.50 button group fires double-beat heartbeats (punch 1.09, dip 0.98, pop 1.06, settle)
               with crisp stillness holds between beats; sparkle bursts repeat every 1.25 s
               (0.45, 1.70, 2.95 s) in sync with the landing and heartbeat second pops
  Act 3 (3.82-4.00 s) — crisp 0.18 s curtain snap (no lingering X-ray dissolve over confetti):
    3.82  gift and both children of the button group snap out cleanly in 0.18 s ([0.55, 0, 1, 0.45])
          with a subtle 0.94 scale tuck while the background stays opaque, replaying Act 1 cleanly
  Stacking (z): background 0, confetti 0.5, gift 1.5, sparkle_burst 2.5,
                button group 3.5 (plate 0, label 1).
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
W, H, D = 864, 1152, 4.0
FADE = (3.82, 4.0)

ARRIVE = [0.16, 1, 0.3, 1]       # crisp luxury arrival / deceleration
LAUNCH = [0.55, 0, 1, 0.45]      # snappy drop / accelerating fall
FLOAT = [0.45, 0, 0.55, 1]       # smooth buoyant float / settle
SIN_IN = [0.12, 0, 0.39, 0]      # quarter-sine leaving a peak or trough
SIN_OUT = [0.61, 1, 0.88, 1]     # quarter-sine approaching a peak or trough
LIN = [0, 0, 1, 1]


def r(x, n=4):
    return round(x, n) + 0.0


def static(value):
    return {"a": False, "value": value}


def value_list(value):
    return [r(x) for x in value] if isinstance(value, list) else [r(value)]


def track(first, *keys):
    """An animated property: `first` at t=0, then (time, value, easing) keys played back to back.
    A value of None holds the previous value until that time."""
    segments, t0, prev = [], 0.0, first
    for t1, value, easing in keys:
        value = prev if value is None else value
        if t1 - t0 > 1e-6:
            segments.append({
                "t": [r(t0), r(t1)],
                "start": value_list(prev),
                "end": value_list(value),
                "easing": easing,
            })
        t0, prev = t1, value
    if D - t0 > 1e-6:
        segments.append({
            "t": [r(t0), r(D)],
            "start": value_list(prev),
            "end": value_list(prev),
            "easing": LIN,
        })
    return {"a": True, "animation": segments}


def wave_keys(base, amp, period, t0, t1, first_peak):
    """Quarter-sine keyframe segments around `base` (+amp at peaks, -amp at troughs) on [t0, t1].
    Assumes the track already holds `val(t0)` at t0; returns (t, value, easing) keys after t0."""
    q = period / 4.0

    def val(t):
        ph = math.sin(2.0 * math.pi * (t - first_peak) / period + math.pi / 2.0)
        return [b + a * ph for b, a in zip(base, amp)]

    k0 = math.ceil((t0 - first_peak) / q - 1e-9)
    times = [t0]
    k = k0
    while True:
        t = first_peak + k * q
        if t >= t1 - 1e-6:
            break
        if t > t0 + 1e-6:
            times.append(t)
        k += 1
    times.append(t1)

    keys = []
    for t_a, t_b in zip(times[:-1], times[1:]):
        kq = round((t_a - first_peak) / q, 6)
        at_quarter = abs(kq - round(kq)) < 1e-6
        full_quarter = abs((t_b - t_a) - q) < 1e-6
        if at_quarter and full_quarter:
            easing = SIN_IN if round(kq) % 2 == 0 else SIN_OUT
        else:
            easing = FLOAT
        keys.append((t_b, val(t_b), easing))
    return keys


def heartbeat_keys(t_start, punch=1.09, dip=0.98, pop=1.06):
    """Double-beat punch-settle-hold CTA heartbeat starting at t_start (0.72 s of action)."""
    return [
        (t_start, None, LIN),
        (t_start + 0.16, [punch, punch, 1], ARRIVE),
        (t_start + 0.32, [dip, dip, 1], FLOAT),
        (t_start + 0.50, [pop, pop, 1], ARRIVE),
        (t_start + 0.72, [1, 1, 1], FLOAT),
    ]


def image(idx, layer_id, name, anchor, position, **props):
    """Image layer idx at its requested size; `anchor` in its own pixels, `position` where that
    anchor rests (static unless the layer moves)."""
    w, h = boxes[idx][2], boxes[idx][3]
    layer = {"id": layer_id, "name": name, "type": "layer", "parent": None, "width": w, "height": h,
             "description": {"self": name, "composite": name},
             "asset": {"url": urls[idx], "source": "user", "format": "", "prompt": ""},
             "time_range": [0, D], "position": position, "rotation": static([0, 0, 0]),
             "scale": static([1, 1, 1]), "anchor": static(anchor + [0]), "opacity": static(1)}
    layer.update(props)
    return layer


def curtain_opacity(t_in, fade_in=0.13, t_out=FADE[0], end=FADE[1]):
    """Mode A opacity: hidden wait, crisp fade in, opaque hold, crisp 0.18 s Act 3 curtain snap."""
    return track(
        0,
        (t_in, None, LIN),
        (t_in + fade_in, 1, ARRIVE),
        (t_out, None, LIN),
        (end, 0, LAUNCH),
    )


def scale_ge(expr, factor):
    """Scale a GE NumberExpression ([0, v] or [4, [a, b]])."""
    if expr[0] == 0:
        return [0, r(expr[1] * factor, 3)]
    if expr[0] == 4:
        return [4, [r(expr[1][0] * factor, 3), r(expr[1][1] * factor, 3)]]
    raise ValueError(expr)


# --- the gift: pivot on its foot (bottom centre of the box, which is also the stage's centre line)
gx, gy, gw, gh = boxes[1]
FOOT = [gw / 2, gh]
REST = [gx + gw / 2, gy + gh, 1.5]               # where the foot rests: 431.5, 757, z=1.5
LAND = 0.45
HOVER_START, HOVER_END, HOVER_PERIOD = 1.10, 3.80, 1.35


def at(dy):
    return [REST[0], REST[1] - dy, REST[2]]


# Act 1: compact 48 px drop above pedestal, landing at 0.45 s; Act 2: grounded 12 px hover (1.35 s)
gift_pos = track(
    at(48),
    (0.05, None, LIN),
    (LAND, at(0), LAUNCH),
    (HOVER_START, None, LIN),
    *wave_keys([REST[0], REST[1] - 6, REST[2]], [0, -6, 0], HOVER_PERIOD,
               HOVER_START, HOVER_END, first_peak=1.775),
)

# Act 1: fall stretch -> bottom-anchored landing squash -> rebound -> settle; Act 2: coupled breath + tuck
gift_scale = track(
    [0.88, 0.88, 1],
    (0.05, None, LIN),
    (LAND, [0.94, 1.07, 1], FLOAT),
    (LAND + 0.08, [1.08, 0.92, 1], ARRIVE),
    (LAND + 0.18, [0.97, 1.03, 1], FLOAT),
    (LAND + 0.30, [1, 1, 1], FLOAT),
    (HOVER_START, None, LIN),
    *wave_keys([1.012, 1.018, 1], [0.012, 0.018, 0], HOVER_PERIOD,
               HOVER_START, HOVER_END, first_peak=1.775),
    (FADE[0], [1, 1, 1], FLOAT),
    (FADE[1], [0.94, 0.94, 1], LAUNCH),
)

# Act 1: straighten into the landing; Act 2: quarter-cycle lagging +/-2.2 deg tilt follow-through
gift_rot = track(
    [0, 0, -5],
    (0.05, None, LIN),
    (LAND, [0, 0, 1.5], ARRIVE),
    (LAND + 0.17, [0, 0, 0], FLOAT),
    (HOVER_START, None, LIN),
    *wave_keys([0, 0, 0], [0, 0, 2.2], HOVER_PERIOD,
               HOVER_START, HOVER_END, first_peak=2.1125),
)

gift = image(1, "gift", "red-and-gold gift box", FOOT, gift_pos,
             rotation=gift_rot, scale=gift_scale, opacity=curtain_opacity(0.05, fade_in=0.13))

# --- the call to action: plate [2] and label [3] in one group, scaled about the plate's centre.
# Group frame = the plate's box; a child's position is its box's top-left minus the plate's.
px, py, pw, ph = boxes[2]
lx, ly, _, _ = boxes[3]
BX, BY = px + pw / 2, py + ph / 2
POP = 0.50

cta_pos = track(
    [BX, BY + 24, 3.5],
    (POP, None, LIN),
    (POP + 0.30, [BX, BY, 3.5], ARRIVE),
)

cta_scale_keys = [
    (POP, None, LIN),
    (POP + 0.28, [1.07, 1.07, 1], ARRIVE),
    (POP + 0.50, [1, 1, 1], FLOAT),
]
for t in (1.20, 2.50):
    cta_scale_keys += heartbeat_keys(t)
cta_scale_keys += [(FADE[0], None, LIN), (FADE[1], [0.94, 0.94, 1], LAUNCH)]
cta_scale = track([0.84, 0.84, 1], *cta_scale_keys)

# A child does not inherit its parent's opacity in the players: both children carry the curtain fade.
child_opacity = curtain_opacity(POP, fade_in=0.12)
plate = image(2, "cta_plate", "orange button plate", [0, 0], static([0, 0, 0]), parent="cta",
              opacity=child_opacity)
label = image(3, "cta_label", "button label 'OPEN GIFT'", [0, 0], static([lx - px, ly - py, 1]),
              parent="cta", opacity=copy.deepcopy(child_opacity))
cta = {"id": "cta", "name": "button group", "type": "null", "parent": None, "width": pw, "height": ph,
       "description": {"self": "group: button plate with its label",
                       "composite": "orange 'OPEN GIFT' button that punches in and beats like a heart"},
       "time_range": [0, D], "position": cta_pos, "rotation": static([0, 0, 0]),
       "scale": cta_scale, "anchor": static([pw / 2, ph / 2, 0]), "opacity": static(1),
       "children": [plate, label]}

layers = [
    image(0, "bg", "peach backdrop with a cream stage", [0, 0], static([0, 0, 0])),
    gift,
    cta,
]

# --- particle layers: 2.5D sandwich (confetti behind the gift at z 0.5; sparkle_burst in front at z 2.5)
# Only position (centre and z), size (aspect kept) and emission numbers change, inside particle_contract.
for effect in ctx["particle_effects"]:
    for layer in copy.deepcopy(effect["particle_layers"]):
        x, y, _ = layer["position"]["value"]
        if layer["id"].startswith("kb_confetti_"):
            layer["position"]["value"] = [x, y, 0.5]          # behind the gift box for 2.5D depth
            layer["particle"]["emission"]["rateOverTime"] = scale_ge(
                layer["particle"]["emission"]["rateOverTime"], 1.4
            )
            layer["particle"]["options"]["maxCount"] = int(
                round(layer["particle"]["options"]["maxCount"] * 1.4)
            )
        elif layer["id"].startswith("kb_sparkle_burst_"):
            density = 1.45 if layer["id"].endswith("_sparks") else 1.4
            layer["width"] = layer["height"] = 520            # wider than the 377 px gift
            layer["position"]["value"] = [REST[0], r(gy + gh * 0.44, 1), 2.5]  # on the gift's bow/upper face
            for burst in layer["particle"]["emission"]["bursts"]:
                # first burst on the 0.45 s landing, then synced to CTA heartbeat second pops (1.70, 2.95 s)
                burst["time"] = round(LAND + burst["time"], 2)
                burst["interval"] = 1.25
                burst["count"] = int(round(burst["count"] * density))
            # a burst lives up to 1.5 s, longer than the 1.2 s interval: room for two at once
            bursts = layer["particle"]["emission"]["bursts"]
            layer["particle"]["options"]["maxCount"] = 2 * sum(burst["count"] for burst in bursts)
        layers.append(layer)

dsl = {"meta": {"name": "Celebration gift", "duration": D, "fps": 30, "width": W, "height": H, "loop": True},
       "layers": layers}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, "with", len(layers), "root layers")
