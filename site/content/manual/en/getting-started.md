# Get started

## Your first animation in one prompt

Paste this into Codex, Claude Code or any coding agent that can go online and run local commands. No artwork or extra API key needed.

```plaintext
Clone https://github.com/galacean/kiwi-beat, install the kiwi-beat skill, CLI and bridge, then run examples/neon-drive to animate a pixel-art sports car racing through a neon city in a four-second loop, validate it, open the preview and give me the file path.
```

If the preview doesn’t open, use the path from your agent to open `preview/index.html` in a browser.

![A red pixel-art sports car trails blue flames as it races past the city at sunset](./neon-drive.webp)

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
