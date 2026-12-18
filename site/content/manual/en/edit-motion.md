# Edit the gift animation

Change how much the box squashes on landing. Keep the timing, rebound, button and particles intact. This exercise runs locally without a model key.

Run the gift example in [Get started](../getting-started/) first. From the repository root, read `out/celebration-gift/raw.json` and save a separate draft to compare with the original.

## Edit the shared keyframe

The gift lands at 0.45 s, compresses at 0.53 s and rebounds at 0.63 s. Set the scale at 0.53 s to `[1.20, 0.80, 1]` for 20% more width and 20% less height. Update both `end` and `start` at that boundary. The diagram below isolates scale. The dashed box marks original size and the diamond marks the anchor.

![At 0.53 s the gift compresses by 8% and 20% around the same bottom-center anchor](./gift-scale.webp)

```bash
python - <<'PY'
import json
from pathlib import Path

out = Path("out/celebration-gift")
dsl = json.loads((out / "raw.json").read_text(encoding="utf-8"))
gift = next(layer for layer in dsl["layers"] if layer["id"] == "gift")
segments = gift["scale"]["animation"]
landing, rebound = segments[2:4]
assert landing["t"][1] == rebound["t"][0] == 0.53
landing["end"] = rebound["start"] = [1.20, 0.80, 1]
(out / "squash.json").write_text(json.dumps(dsl, indent=2), encoding="utf-8")
PY
```

## Validate and export a new version

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Check that `ok` and `bridge.checked` are both `true`. If validation fails, compare the times and scale values on both sides of the shared keyframe. See [CLI reference](../cli/) for diagnostics.

## Compare previews

Open `out/celebration-gift/preview/index.html` and `out/celebration-gift/edited-preview/index.html`. The new box flattens more at the same pivot. Both versions return to the same scale at 0.63 s and run for four seconds.

[Motion DSL specification](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
