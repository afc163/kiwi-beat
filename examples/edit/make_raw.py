"""Writes raw.json for the targeted edit (targeted-request.json): a hand-written answer standing in
for the model.

    python3 make_raw.py <context folder written by `kiwibeat prepare`> <raw.json to write>

An edit answer starts from ctx/base_dsl.json (the celebration-gift result with the new duration
already applied: every keyframe of the 4 s animation is stretched by 1.25 to 5 s) and changes only
what the instruction asks: the gift layer, swapped for a larger render.

What `check` does with replacement_assets: it gives the layer the new image's pixel size
(width/height 377 x 392 -> 600 x 608) and rescales its anchor by (600/377, 608/392), so the
bottom-centre anchor [188.5, 392] becomes [300, 608], still the bottom centre. It never touches
`scale`. Drawn at scale 1, the 600 px render would be 1.6 times the red gift. So the answer:

  gift  width, height, anchor: unchanged, in the old image's coordinates, as in base_dsl.json
        (the anchor is already the bottom centre, the gift's foot: nothing to move)
  gift  scale: every value (each keyframe's start and end, x and y) times
        fit = min(old_w / new_w, old_h / new_h) = min(377/600, 392/608) = 0.628,
        taken from context.json -> edit.replacements; the squash and stretch keep their shape
  gift  position, rotation, opacity: unchanged, so the drop, the hover, the tilt and the fade stay as they were

The crown gift then stands where the red gift stood: same foot, 377 px wide instead of 600.
Every other layer, the particle layers included, is locked and stays as in base_dsl.json.
"""
import json
import os
import sys

if len(sys.argv) != 3:
    sys.exit(__doc__)
context_dir, out_path = sys.argv[1], sys.argv[2]
with open(os.path.join(context_dir, "base_dsl.json"), encoding="utf-8") as fh:
    dsl = json.load(fh)
with open(os.path.join(context_dir, "context.json"), encoding="utf-8") as fh:
    edit = json.load(fh)["edit"]
assert edit["target_ids"] == ["gift"], edit["target_ids"]


def find(layers, layer_id):
    for layer in layers:
        if layer["id"] == layer_id:
            return layer
        found = find(layer.get("children") or [], layer_id)
        if found:
            return found
    return None


swap = next(row for row in edit["replacements"] if row["layer_id"] == "gift")
(old_w, old_h), (new_w, new_h) = swap["old_size"], swap["new_size"]
fit = min(old_w / new_w, old_h / new_h)


def fitted(value):
    return [round(value[0] * fit, 4), round(value[1] * fit, 4)] + list(value[2:])


gift = find(dsl["layers"], "gift")
scale = gift["scale"]
if scale["a"]:
    for segment in scale["animation"]:
        segment["start"], segment["end"] = fitted(segment["start"]), fitted(segment["end"])
else:
    scale["value"] = fitted(scale["value"])
gift["description"] = {"self": "blue-and-gold gift box with a crown on its bow",
                       "composite": "blue-and-gold gift box with a crown on its bow"}

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(dsl, fh, indent=1, ensure_ascii=False)
print("wrote", out_path, f"(gift: {old_w}x{old_h} -> {new_w}x{new_h}, every scale value x {fit:.4f})")
