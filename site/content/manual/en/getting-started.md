# Get started

## Local installation

Use Python 3.9+ and Node.js 20.19+. A Python virtual environment is recommended. The last command lists the available subcommands. Run subsequent examples from the repository root.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Celebration gift

Build a four-second loop with the included gift artwork. `prepare` measures the layers and saves the context. The example script `make_raw.py` writes the draft DSL in place of a model, so this run needs no API key.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Open `out/celebration-gift/preview/index.html`. Look for a flash as the gift lands and confetti falling behind it. Switch players to compare `ge.json` and `lottie.json`. Keep `final.json` and `ctx/` for editing.

[Run the examples](../examples/) · [Image layers](../layers/) · [Generate and edit motion](../generation/) · [Edit the gift animation](../edit-motion/) · [CLI reference](../cli/)
