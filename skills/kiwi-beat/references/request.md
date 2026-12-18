# Request file

A JSON object. Paths are relative to the request file (absolute paths and `http(s)://` URLs also
work). The same file works for `kiwibeat prepare` (you write the DSL) and `kiwibeat generate` (a
configured model writes it).

| Field | Type | Meaning |
|---|---|---|
| `text` | string | What to animate, in the user's words. Required unless this is an edit. |
| `layer_urls` | array of strings | Layer images, **bottom to top**. Each entry is one layer instance: list an image twice to use it twice (the order of the list is then not enforced, and you decide the stacking). |
| `layer_positions` | array of `[x, y, w, h]` or `null` | Rest position and display size of each layer on the canvas, same order as `layer_urls`. Omit a layer (`null`) to let the animator place it. |
| `layer_rotations` | array of numbers | Initial tilt of each layer in degrees, clockwise, about its centre. |
| `text_layers` | array of objects | Text to render as real text layers, with content, box and style, copied as given. Only together with `layer_urls`. |
| `preserve_layer_order` | boolean | Keep the bottom-to-top order of `layer_urls` in the result (default true; ignored when `layer_urls` repeats an image). |
| `canvas_size` | `[width, height]` | Canvas in pixels. An edit takes its canvas from `base_dsl`; give `canvas_size` on an edit only to resize it (that makes it a targeted edit). |
| `duration_hint`, `fps_hint` | number | Suggested duration in seconds and frame rate. |
| `ref_image_url` | string | A flat reference image. With `use_ref_splitter: true` and a configured splitter, `generate` splits it itself; in the skill workflow run `kiwibeat split` first instead. |
| `edit_instruction` | string | Change request for an existing DSL. With `base_dsl` alone it is a **whole-DSL edit**; together with `target_layers` (and optionally the two fields below) it is a **targeted layer edit**. |
| `base_dsl` | object or path/URL | The DSL to edit; a path may point into another job folder. |
| `target_layers` | array of strings | Targeted edit: ids or names of the layers that may change. Every other layer and the layer tree stay exactly as in `base_dsl`. |
| `replacement_assets` | object | Targeted edit: `{layer id: image path or URL}` — swap a layer's image. The layer must also be in `target_layers`. Width, height and anchor follow the new image's real size. |
| `meta_overrides` | object | Targeted edit: `{"duration": seconds, "fps": n, "loop": bool}` applied by code (a new duration retimes every layer in proportion). `canvas_size` on an edit resizes the canvas the same way. With no `edit_instruction`, an edit made only of `replacement_assets` / `meta_overrides` needs no writing at all (`code_only`). |
| `particle_effects` | array | Particle effects to add (only together with `layer_urls`; include `canvas_size`): `{"preset": "<id>"}` for a built-in preset (`kiwibeat presets list`), or a full effect object for your own Galacean Effects particle scene. See `particles.md`. |

## Examples

Layers (paths relative to the request file; `coin.png` is used twice):
```json
{
  "text": "The gift box drops in and bounces, coins burst out, the button slides up and pulses.",
  "layer_urls": ["img/bg.png", "img/gift.png", "img/coin.png", "img/coin.png", "img/button.png"],
  "canvas_size": [750, 1000],
  "duration_hint": 4
}
```

Layers with a given layout (as `kiwibeat split` writes it):
```json
{
  "text": "The sun rises and the card pops in.",
  "layer_urls": ["layers/00-background.png", "layers/01-sun.png", "layers/02-card.png"],
  "layer_positions": [[0, 0, 750, 1000], [280, 120, 190, 190], [75, 420, 600, 380]],
  "preserve_layer_order": false,
  "canvas_size": [750, 1000]
}
```

Description only:
```json
{"text": "A round badge spins in from the left and the headline 'Spring sale' fades in.", "canvas_size": [750, 400], "duration_hint": 3}
```

Edit:
```json
{"edit_instruction": "Change the headline to 'Happy holidays' in dark green.", "base_dsl": "../gift-box/final.json"}
```

Targeted edit (swap one image, restyle one layer's motion, make it 5 seconds):
```json
{
  "edit_instruction": "Make the first star spin a full turn and pulse bigger.",
  "base_dsl": "../gift-box/final.json",
  "target_layers": ["gift", "star_1"],
  "replacement_assets": {"gift": "new_gift.png"},
  "meta_overrides": {"duration": 5}
}
```

Layers with built-in particle presets:
```json
{
  "text": "The gift box drops in; confetti falls over the scene and a sparkle bursts on the box.",
  "layer_urls": ["img/bg.png", "img/gift.png"],
  "particle_effects": [{"preset": "confetti"}, {"preset": "sparkle_burst"}],
  "canvas_size": [750, 1000]
}
```
