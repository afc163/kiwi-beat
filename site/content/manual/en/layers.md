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

## Ming / Gemini

For a single flat image, use `kiwibeat split --image poster.png --provider ming --out out/split` or choose `--provider gemini`. Online splitting needs `KIWIBEAT_SPLIT_API_KEY`, sends the image to the provider and may incur charges.

[CLI reference](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Generate and edit motion](../generation/)
