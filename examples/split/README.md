# Split a flat picture into layers

`kiwibeat split` turns one flat picture into cropped transparent layer images and a request file
that `kiwibeat prepare` and `kiwibeat generate` take as is. It gets the layers in one of two ways:
from a public layer-decomposition API with **your own key** (`--provider`), or from full-canvas
layers you already have (`--from-layers`, no key, no network). `--preset` adds built-in particle
presets to the request it writes.

The API path is not part of the test suite: it calls a paid API. The package tests check the
adapters only against answers built by hand in the shapes the providers document; a run with a real
key is the only end-to-end check.

## Providers

| `--provider` | API | Default endpoint | Default model |
|---|---|---|---|
| `ming` | Ant Digital MaaS ([model page](https://maas.antdigital.com/models/modelservice-1788923727244001352)) | set `KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1` | `ming-image-0.1-design-layer` |
| `ming` | Novita AI (OpenAI image-edits protocol) | `https://api.novita.ai/openai/v1/images/edits` (default) | `ming-image-0.1-design-layer` |
| `gemini` | Gemini API, Interactions endpoint ("Nano Banana 3" layer decomposition) | `https://generativelanguage.googleapis.com/v1beta/interactions` | `gemini-nano-banana-3` |
| *(none — `--from-layers`)* | Local full-canvas layers (from Antigravity's built-in Nano Banana subagent or Google AI Studio web UI) | local files only; no API key or network call | `from-layers` |

Open-weight self-hosting (`Ming-Image` family, MIT):
- Inference & deployment code: [inclusionAI/Ming-Image](https://github.com/inclusionAI/Ming-Image)
- Layer-decomposition models: [Ming-Image-0.1-Design-Layer](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer), [Ming-Image-0.2-Design-Layer](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design-Layer)
- Sibling visual-design generation models: [Ming-Image-0.1-Design](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design), [Ming-Image-0.2-Design](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design)

Settings (environment only; the key is never written to disk or printed):

| Variable | Meaning |
|---|---|
| `KIWIBEAT_SPLIT_API_KEY` | the provider's API key (required) |
| `KIWIBEAT_SPLITTER` | default provider: `gemini` or `ming` (also used by `kiwibeat generate` for `use_ref_splitter: true`) |
| `KIWIBEAT_SPLIT_BASE_URL` | another endpoint (base URL, or the full endpoint URL) |
| `KIWIBEAT_SPLIT_MODEL` | another model id |
| `KIWIBEAT_SPLIT_TIMEOUT` | seconds to wait for the answer (default 300; large images can take minutes) |
| `KIWIBEAT_SPLIT_SIZE` | `ming` only: the `size` form field (`1024x1024`, `auto`); unset, it is not sent |

## Try it on one of the posters

Every [particle example](../particles/README.md) keeps its flat poster (`poster.jpg`) next to the
layers `kiwibeat split` made from it. The commands below split the gift poster again and attach two
particle presets at split time; run them from the repository root.

**With a key** (the provider decides the layers: expect a background and a few foreground layers
much like `examples/particles/celebration-gift/layers/`, not the same files):

```bash
export KIWIBEAT_SPLIT_API_KEY=...        # your key; do not paste it into files
kiwibeat split --provider ming \
    --image examples/particles/celebration-gift/poster.jpg --out out/split-gift \
    --text "The gift drops in and hops, confetti falls, the button pulses." \
    --preset confetti sparkle_burst
```

`--layers-description` is optional: it is passed to the provider as the layer plan (for `ming` it
is the whole prompt; without it a structured default asks for 4 to 7 layers from front to back:
text glyphs, text-free button and badge plates, the intact hero, separate decorations, and a clean
background last). For `ming`, write the plan in the same front-to-back form
(`Decompose this image into N layers ... Layer 1: ... Layer N: <clean background>`); see
[`skills/kiwi-beat/references/split.md`](../../skills/kiwi-beat/references/split.md).

**Without a key** (`--from-layers`): it takes full-canvas, aligned layer images, every layer at the
picture's size and transparent outside its element, as an image tool exports them. To try it on the
same poster, rebuild such images from the example's split with `full_canvas_layers.py` (it pastes
each layer back at its `layer_positions` box), then split:

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/split-gift-full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
    --from-layers out/split-gift-full --out out/split-gift \
    --text "The gift drops in and hops, confetti falls, the button pulses." \
    --preset confetti sparkle_burst
```

`--from-layers` crops each image to its visible pixels and maps its box onto `--image`, so this
round trip gives back the example's `layer_positions` exactly. It prints one JSON line (paths
shortened):

```json
{"ok": true, "request": ".../out/split-gift/request.json",
 "layers": [{"file": ".../layers/00-background.png", "position": [0, 0, 864, 1152], "role": "background"},
            {"file": ".../layers/01-foreground.png", "position": [243, 365, 377, 392], "role": "foreground"},
            {"file": ".../layers/02-foreground.png", "position": [275, 1001, 314, 80], "role": "foreground"},
            {"file": ".../layers/03-foreground.png", "position": [327, 1025, 212, 31], "role": "foreground"}],
 "canvas_size": [864, 1152], "provider": "local", "model": "from-layers",
 "layer_order": "caller_supplied", "presets": ["confetti", "sparkle_burst"],
 "notes": ["the layers are numbered bottom to top in the caller's order, a hint only: request.json sets preserve_layer_order to false, so the animation model chooses the z order"]}
```

and leaves:

```
out/split-gift/
├── .kiwibeat-split            marker: this folder was written by kiwibeat split
├── layers/00-background.png   cropped, transparent PNGs, bottom to top (a hint)
├── layers/01-foreground.png
├── layers/02-foreground.png
├── layers/03-foreground.png
└── request.json               text, layer_urls (relative), layer_positions [x, y, w, h], canvas_size,
                               preserve_layer_order: false, particle_effects
```

**`--preset <id>...`** takes built-in particle preset ids (`kiwibeat presets list`), several after
one flag; each id is kept once, in the order given, and `request.json` gets
`"particle_effects": [{"preset": "confetti"}, {"preset": "sparkle_burst"}]`. `prepare` expands them
and scales them to the canvas. An unknown id is refused with `INVALID_REQUEST` before any provider
call or file write.

`--out` must be a new or empty folder, or the output of an earlier split (it has the
`.kiwibeat-split` marker). A new run into such a folder removes only `request.json` and the
`layers/NN-<role>.png` files and keeps anything else you put there; any other non-empty folder is
refused with `INVALID_REQUEST`, even one holding a `request.json`.

Then continue with the request the split wrote:

```bash
kiwibeat prepare --request out/split-gift/request.json --out out/split-gift/ctx
# write the DSL with your agent and the skill, or, with a model endpoint configured:
kiwibeat generate --request out/split-gift/request.json --out out/split-gift/gen
```

After the `--from-layers` round trip the layers are the example's own, so
`examples/particles/celebration-gift/make_raw.py` also works as the answer for this context.

## What to look at

- Each `layers/*.png` should be one element, and the boxes should line up with the picture. Layers
  that cover the whole canvas (a vignette, a haze) stay still; a label split from its button moves
  with it in a group: [`skills/kiwi-beat/references/split.md`](../../skills/kiwi-beat/references/split.md).
- Layer order: the files are numbered bottom to top in the provider's order, but that order is a
  hint, not a guarantee: `request.json` always sets `preserve_layer_order: false`, so the animation
  model (or you, by editing the result) decides the stacking. `layer_order` says where the hint comes
  from: `bottom_to_top_documented` for `gemini` (its guide documents the background first),
  `not_guaranteed` for `ming` (the order is not documented; the adapter makes a best guess),
  `caller_supplied` for `--from-layers`.
- `notes`: dropped empty layers, a skipped composite image, an answer canvas whose aspect differs
  from the picture (boxes are then scaled per axis), a fully opaque foreground layer.
- `ming` without a canvas in the answer (Ant Digital's documented answer has only the images): the
  layer images' shared size is the canvas. If one image is smaller, it is a cropped layer with no
  box to place it, and the run fails with `SPLITTER_FAILED` instead of stretching it.
- Text in the picture stays inside the layer images (neither API reports text layers); `generate`
  asks the vision model to read it from the layers.
- Failures print `{"ok": false, "error_code": ...}`: `SPLITTER_NOT_CONFIGURED` (no provider or no
  key), `SPLITTER_FAILED` (an HTTP error or an answer without usable layers; the provider's message
  is included with the key redacted), `SPLITTER_TIMEOUT`, `INVALID_REQUEST` (bad `--image`,
  `--from-layers` or `--out`, or an unknown `--preset` id), `CONFIG_INVALID` (a bad
  `KIWIBEAT_SPLIT_*` value).
