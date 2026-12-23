# Neon Drive

A four-second pixel-art loop built from 14 original layers. The skyline, docks and highway travel one, two and three screen widths per loop. The wheels turn with the distance covered, and the blue exhaust flares twice as the car accelerates.

After installing the CLI and bridge, run these commands from the repository root. No API key is needed.

```bash
src=examples/neon-drive
out=out/neon-drive
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --context "$out/ctx" --input "$out/final.json" --out "$out/preview" --open
```

Open `out/neon-drive/preview/index.html` to compare Lottie and Galacean Effects. To change when the car accelerates, edit `drive` and `thrust` in [make_raw.py](./make_raw.py) and rerun the last three commands.
