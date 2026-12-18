"""Writes raw.json for this example: a hand-written answer standing in for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

The DSL must carry each image's exact `slot_url` from context.json (it depends on where the
repository is checked out), and the particle layers are copied from the context, so the answer is
produced by this script instead of being a fixed file.

Layers (864 x 1152, from `kiwibeat split`; the request keeps their positions as the rest layout):
  [0] deep red backdrop with a round stage; the chest's shadow is painted on the stage   background
  [3] red-and-gold treasure chest standing on the stage                                    main subject
  [4] gold ribbon banner (with a soft glow above it)                                       headline plate
  [5] 'WIN 888' (dark red, split from the ribbon)                                          headline
  [1] gold button plate                                                                    call to action
  [2] 'DRAW NOW' label (split from the plate)                                              call to action
  No text is added: the only texts are the ones painted in [5] and [2].

Storyboard (4.5 s, loops, Mode A — 3-Act showpiece with call-and-response beats & crisp curtain snap):
  Act 1 (0.00-0.98 s) — staggered tactile reveal:
    0.00  background still; golden rain falls behind the chest, the ribbon and the button (z 0.5)
    0.06  the chest pops up on the stage about its foot, lands with a squash at 0.45 s and fires the
          first sparkle burst on its lid seam
    0.26  the ribbon and WIN 888 (one group, z 2.2) drop in with a slight -4 deg -> 0 deg unfurl,
          settle by 0.78 s, then keep an ultra-subtle +/-1.0 deg calm drift so WIN 888 reads cleanly
    0.54  the button and DRAW NOW (one group, z 3.5) rise 24 px and punch in by 0.98 s
  Act 2 (1.00-4.32 s) — call-and-response alternating beats (zero collision, zero dead air):
    1.10-1.82  CTA double-beat heartbeat #1 (punch 1.09 -> 0.98 -> 1.06 -> 1.0, then stillness hold)
    1.90-2.44  chest answers with compact 22 px hop #1 (lands at 2.07 s with squash + sparkle burst #2)
    2.58-3.30  CTA double-beat heartbeat #2 (punch 1.09 -> 0.98 -> 1.06 -> 1.0, then stillness hold)
    3.40-3.94  chest answers with compact 22 px hop #2 (lands at 3.69 s with squash + sparkle burst #3)
  Act 3 (4.32-4.50 s) — crisp 0.18 s curtain snap (no lingering X-ray coins through the chest):
    4.32  chest, ribbon children and button children snap out by 4.50 s ([0.55, 0, 1, 0.45]) with a
          subtle 0.94 scale tuck while the background stays opaque
  Stacking (z): background 0, golden rain 0.5, chest 1.2, sparkle 1.8, ribbon group 2.2 (ribbon 0,
  text 1), button group 3.5 (plate 0, label 1).
"""
import copy
import json
import os
import sys

if len(sys.argv) != 3:
    sys.exit(__doc__)
context_dir, out_path = sys.argv[1], sys.argv[2]
with open(os.path.join(context_dir, "context.json"), encoding="utf-8") as fh:
    ctx = json.load(fh)
urls = [row["slot_url"] for row in ctx["layers"]]
boxes = [row["start_bbox"] for row in ctx["layers"]]      # [x, y, w, h] from layer_positions
W, H, D = 864, 1152, 4.5
FADE = (4.32, 4.5)

ARRIVE = [0.16, 1, 0.3, 1]       # crisp arrival / punch launch
FLOAT = [0.45, 0, 0.55, 1]       # smooth float / settle
BACK = [0.34, 1.56, 0.64, 1]     # overshoot, then settle
LAUNCH = [0.55, 0, 1, 0.45]      # accelerating drop or crisp curtain exit
UP = [0.2, 0.65, 0.4, 1]         # quick hop launch that slows at apex
LIN = [0, 0, 1, 1]


def static(value):
    return {"a": False, "value": value}


def value_list(value):
    return value if isinstance(value, list) else [value]


def track(first, *keys):
    """An animated property: `first` at t=0, then (time, value, easing) keys played back to back.
    A value of None holds the previous value until that time."""
    segments, t0, prev = [], 0.0, first
    for t1, value, easing in keys:
        value = prev if value is None else value
        if t1 - t0 > 1e-6:
            segments.append({"t": [round(t0, 4), round(t1, 4)], "start": value_list(prev), "end": value_list(value), "easing": easing})
        t0, prev = t1, value
    if D - t0 > 1e-6:
        segments.append({"t": [round(t0, 4), round(D, 4)], "start": value_list(prev), "end": value_list(prev), "easing": LIN})
    return {"a": True, "animation": segments}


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


def child(idx, layer_id, name, frame_idx, z, opacity):
    x, y = boxes[idx][0] - boxes[frame_idx][0], boxes[idx][1] - boxes[frame_idx][1]
    return image(idx, layer_id, name, [0, 0], static([x, y, z]), opacity=copy.deepcopy(opacity))


def appear(t0, dur):
    """Crisp entrance fade-in, solid 1.0 hold, crisp 0.18 s curtain snap at Act 3."""
    return track(0, (t0, None, LIN), (t0 + dur, 1, ARRIVE), (FADE[0], None, LIN), (FADE[1], 0, LAUNCH))


# --- the chest: pivot on its foot (bottom centre of the visible body, which starts 19 px in)
cx, cy, cw, ch = boxes[3]
FOOT = [19 + (cw - 19) / 2, ch]                  # 226.5, 341
REST = [cx + FOOT[0], cy + FOOT[1], 1.2]         # 432.5, 776, z=1.2
POP = 0.06
LANDINGS = (2.07, 3.69)                          # 1.62 s apart after the 0.45 s pop impact
HOP = 22                                         # compact so chest never floats far off its painted shadow


def at(dy):
    return [REST[0], REST[1] - dy, REST[2]]


chest_pos = [(POP, None, LIN), (0.45, at(0), LAUNCH)]
chest_scale = [
    (POP, None, LIN),
    (0.32, [1.06, 1.06, 1], ARRIVE),
    (0.45, [1.07, 0.93, 1], ARRIVE),
    (0.58, [0.98, 1.02, 1], FLOAT),
    (0.70, [1, 1, 1], FLOAT),
]
for t in LANDINGS:
    chest_pos += [(t - 0.24, at(0), LIN), (t - 0.11, at(HOP), UP), (t, at(0), LAUNCH)]
    chest_scale += [
        (t - 0.24, None, LIN),
        (t - 0.11, [0.97, 1.04, 1], UP),
        (t, [1, 1, 1], LAUNCH),
        (t + 0.09, [1.07, 0.93, 1], ARRIVE),
        (t + 0.28, [1, 1, 1], BACK),
    ]
chest_scale += [(FADE[0], None, LIN), (FADE[1], [0.94, 0.94, 1], LAUNCH)]
chest = image(3, "chest", "red-and-gold treasure chest", FOOT, track(at(34), *chest_pos),
              scale=track([0.78, 0.78, 1], *chest_scale), opacity=appear(POP, 0.13))

# --- the ribbon with WIN 888: drops in, settles, keeps an ultra-subtle +/-1.0 deg calm drift
ribbon_kids = [child(4, "ribbon", "gold ribbon banner", 4, 0, appear(0.26, 0.15)),
               child(5, "ribbon_text", "headline 'WIN 888'", 4, 1, appear(0.26, 0.15))]
RIB_PIVOT = [boxes[4][2] / 2, 134.5]
rx, ry = boxes[4][0] + RIB_PIVOT[0], boxes[4][1] + RIB_PIVOT[1]
sway = [
    (0.78, [0, 0, 0], BACK),
    (1.90, [0, 0, 1.0], FLOAT),
    (3.10, [0, 0, -1.0], FLOAT),
    (4.25, [0, 0, 0], FLOAT),
]
ribbon_scale = [
    (0.26, None, LIN),
    (0.60, [1.04, 1.04, 1], ARRIVE),
    (0.78, [1, 1, 1], FLOAT),
    (FADE[0], None, LIN),
    (FADE[1], [0.95, 0.95, 1], LAUNCH),
]
ribbon = group("ribbon_group", "ribbon with WIN 888", "gold ribbon with 'WIN 888' that unfurls and stays dignified",
               4, RIB_PIVOT, 2.2, ribbon_kids,
               position=track([rx, ry - 180, 2.2], (0.26, None, LIN), (0.78, [rx, ry, 2.2], ARRIVE)),
               rotation=track([0, 0, -4], (0.26, None, LIN), *sway),
               scale=track([0.84, 0.84, 1], *ribbon_scale))

# --- the button with DRAW NOW: rises in, then fires two heartbeats staggered against the chest hops
cta_kids = [child(1, "cta_plate", "gold button plate", 1, 0, appear(0.54, 0.14)),
            child(2, "cta_label", "button label 'DRAW NOW'", 1, 1, appear(0.54, 0.14))]
CTA_PIVOT = [boxes[1][2] / 2, boxes[1][3] / 2]   # cleaned halo-free plate: exact centre (177, 49.5)
bx, by = boxes[1][0] + CTA_PIVOT[0], boxes[1][1] + CTA_PIVOT[1]
cta_scale_keys = [
    (0.54, None, LIN),
    (0.80, [1.06, 1.06, 1], ARRIVE),
    (0.98, [1, 1, 1], FLOAT),
]
for t in (1.10, 2.58):
    cta_scale_keys += heartbeat_keys(t)
cta_scale_keys += [(FADE[0], None, LIN), (FADE[1], [0.94, 0.94, 1], LAUNCH)]
cta = group("cta", "button with DRAW NOW", "gold 'DRAW NOW' button with double-beat heartbeats",
            1, CTA_PIVOT, 3.5, cta_kids,
            position=track([bx, by + 24, 3.5], (0.54, None, LIN), (0.86, [bx, by, 3.5], ARRIVE)),
            scale=track([0.86, 0.86, 1], *cta_scale_keys))

layers = [
    image(0, "bg", "deep red backdrop with a round stage", [0, 0], static([0, 0, 0])),
    chest,
    ribbon,
    cta,
]

# --- particle layers: 2.5D sandwich (golden_rain behind at z 0.5, sparkle_burst on lid seam at z 1.8)
for effect in ctx["particle_effects"]:
    for layer in copy.deepcopy(effect["particle_layers"]):
        x, y, _ = layer["position"]["value"]
        if layer["id"].startswith("kb_golden_rain_"):
            layer["position"]["value"] = [x, y, 0.5]
        elif layer["id"].startswith("kb_sparkle_burst_"):
            layer["width"] = layer["height"] = 520
            layer["position"]["value"] = [REST[0], 560, 1.8]
            for burst in layer["particle"]["emission"]["bursts"]:
                # at the 0.45 s pop landing, then at the two chest hop landings (2.07 s, 3.69 s)
                burst["time"] = round(0.45 + burst["time"], 2)
                burst["interval"] = 1.62
                burst["cycles"] = 3
            bursts = layer["particle"]["emission"]["bursts"]
            layer["particle"]["options"]["maxCount"] = 2 * sum(burst["count"] for burst in bursts)
        layers.append(layer)

dsl = {"meta": {"name": "Lucky treasure", "duration": D, "fps": 30, "width": W, "height": H, "loop": True},
       "layers": layers}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, "with", len(layers), "root layers")
