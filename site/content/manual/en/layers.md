# Image layers

## `request.json`

Save this snippet as `examples/particles/celebration-gift/short.json`. Image paths are relative to the request file. If you save it elsewhere, update `layer_urls`.

```json
{
  "text": "Drop the gift onto the stage and add a sparkle.",
  "canvas_size": [864, 1152],
  "layer_urls": ["layers/00-background.jpg", "layers/01-foreground.png"],
  "layer_positions": [[0, 0, 864, 1152], [243, 365, 377, 392]],
  "preserve_layer_order": true,
  "duration_hint": 4,
  "particle_effects": [{"preset": "sparkle_burst"}]
}
```

```bash
kiwibeat prepare --request examples/particles/celebration-gift/short.json --out out/short/ctx
```

| Field | Meaning |
| --- | --- |
| `text` | Motion brief. Required for generation. |
| `canvas_size` | Canvas [width, height] in pixels. |
| `layer_urls` | Image paths or URLs, back to front. |
| `layer_positions` | One box per image in the same order. Measure [x, y, width, height] in pixels from the top left. Use `null` for automatic placement. |
| `preserve_layer_order` | Keep the input order by default. Repeated URLs disable this check. |
| `particle_effects` | Presets or custom effects. Requires a canvas size and at least one image. |
| `duration_hint` | Suggested duration in seconds. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

Use aligned full-canvas images with transparent margins to crop layers offline. The first command reconstructs those images from the example. The second writes cropped images and `out/split/request.json`. The third prepares the layer context.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Split a single image

With only a poster, a campaign header or a product shot, run `kiwibeat split` first to get a clean background and transparent foreground layers that can move on their own, then animate them. Two families of splitting models are supported: Ming and Nano Banana.

> You can also ask your AI agent to read [skills/kiwi-beat/references/split.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/split.md) in the repository. It plans the layers, configures the splitter and runs it for you.

### Ming (`ming-image-0.1-design-layer`)

| Access | Where | Endpoint |
| --- | --- | --- |
| Cloud API in mainland China | [Ant Digital MaaS model service](https://maas.antdigital.com/models/modelservice-1788923727244001352) | Set `KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1` |
| Global cloud API | [Novita AI integration guide](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/) | `https://api.novita.ai/openai/v1/images/edits` (default) |
| Open source and self-hosting | [inclusionAI/Ming-Image](https://github.com/inclusionAI/Ming-Image) · [Hugging Face weights](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer) | Your own OpenAI-compatible `/v1/images/edits`, set as `KIWIBEAT_SPLIT_BASE_URL` |

```bash
export KIWIBEAT_SPLIT_API_KEY=...   # provider key, read from the environment only
export KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1   # omit for Novita AI
kiwibeat split --image poster.png --provider ming --out out/split \
  --text "The red packet floats, the lightning bolt zaps on its own beat." --preset sparkle_burst
```

### Nano Banana

- **Key-free splitting in your agent host**: in a host with a built-in Nano Banana image subagent (such as Antigravity), generate one full-canvas transparent image per layer, aligned with the original; or choose Nano Banana in [Google AI Studio](https://aistudio.google.com/) and export aligned layers. Then crop and assemble them locally with `kiwibeat split --from-layers` as shown above. No key and no network request are needed.
- **Gemini Interactions API**: set `KIWIBEAT_SPLITTER=gemini` (or pass `--provider gemini`) and `KIWIBEAT_SPLIT_API_KEY` to call the layer decomposition endpoint `https://generativelanguage.googleapis.com/v1beta/interactions`. The default model is `gemini-nano-banana-3`.

```bash
export KIWIBEAT_SPLITTER=gemini
export KIWIBEAT_SPLIT_API_KEY=...
kiwibeat split --image poster.png --out out/split --text "The chest pops up, the button pulses." --preset golden_rain
```

Online splitting sends the image to the provider and may incur charges. See split.md for the remaining variables such as `KIWIBEAT_SPLIT_MODEL` and `KIWIBEAT_SPLIT_TIMEOUT`, for planning the layers before a split and for checking the result.

[CLI reference](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Generate and edit motion](../generation/)
