# Splitting a flat picture into layers

`kiwibeat split` turns one flat picture into cropped transparent PNG layers (`layers/NN-<role>.png`)
and a `request.json` (`layer_urls`, `layer_positions`, `canvas_size`, `preserve_layer_order: false`)
that `kiwibeat prepare` (and `kiwibeat generate`) take as is.

There are **two ways** to run it:

1. **Public API (`--provider ming` or `gemini`, with the user's own key)** — sends the picture to a
   layer-decomposition API in one call.
2. **Built-in Nano Banana / pre-exported full-canvas layers (`--from-layers`, no API key)** — uses
   your host agent's built-in Nano Banana / image subagent (such as Antigravity's `image-generator`),
   or full-canvas aligned PNG layers the user exported from Google AI Studio web UI
   (`https://aistudio.google.com/`), and crops + maps them locally.

---

## Path A — Public API (`--provider ming` / `gemini`)

It calls a paid API: run it only when the user gave a flat picture and a splitter is configured.

### Configuration (environment only)

| Variable | Meaning |
|---|---|
| `KIWIBEAT_SPLITTER` | provider: `ming` or `gemini` (or pass `--provider`) |
| `KIWIBEAT_SPLIT_API_KEY` | the provider's API key (required; never written to disk or printed) |
| `KIWIBEAT_SPLIT_BASE_URL` | another endpoint (base URL, or the full endpoint URL) |
| `KIWIBEAT_SPLIT_MODEL` | another model id |
| `KIWIBEAT_SPLIT_TIMEOUT` | seconds to wait for the answer (default 300; large images can take minutes) |
| `KIWIBEAT_SPLIT_SIZE` | `ming` only: the `size` form field (`1024x1024`, `auto`); unset, it is not sent |

| Provider | API | Endpoint | Default model |
|---|---|---|---|
| `ming` | Ant Digital MaaS ([model catalog](https://maas.antdigital.com/models/modelservice-1788923727244001352)) | set `KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1` | `ming-image-0.1-design-layer` |
| `ming` | Novita AI (OpenAI image-edits protocol) | `https://api.novita.ai/openai/v1/images/edits` (default) | `ming-image-0.1-design-layer` |
| `gemini` | Gemini API, Interactions endpoint ("Nano Banana 3" layer decomposition) | `https://generativelanguage.googleapis.com/v1beta/interactions` | `gemini-nano-banana-3` |

**Self-hosting & open-weight models (`Ming-Image` family)**:
`ming-image-0.1-design-layer` is open-weight (MIT). Users who want to deploy their own
OpenAI-compatible `/v1/images/edits` endpoint can point `KIWIBEAT_SPLIT_BASE_URL` at it:
- Inference & deployment code (GitHub): `https://github.com/inclusionAI/Ming-Image`
- Layer-decomposition weights (Hugging Face):
  `https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer` and
  `https://huggingface.co/inclusionAI/Ming-Image-0.2-Design-Layer`
- Sibling visual-design generation models (Hugging Face):
  `https://huggingface.co/inclusionAI/Ming-Image-0.1-Design` and
  `https://huggingface.co/inclusionAI/Ming-Image-0.2-Design`

Never ask the user to paste a key into the conversation or into a file; ask them to export it in
the shell that runs the agent.

```
kiwibeat split --image <picture> --out <job>/split \
    --text "<what to animate, in the user's words>" \
    --layers-description "<front-to-back layer plan, below>" \
    [--preset <id> ...]
```

- `--preset` is optional: built-in particle preset ids (`kiwibeat presets list`, which to pick:
  `particles.md`), several after one flag or by repeating it. `request.json` then carries
  `"particle_effects": [{"preset": "<id>"}, ...]` (each id once, in order), so `prepare` takes it
  as a particle request. An unknown id fails with `INVALID_REQUEST` before the API call.

### Plan motion & layering before splitting

The split decides what can move. A button merged into the background can never pulse; a hero
cut in half by a badge can never drop in whole. So look at the flat picture and sketch the motion
**first**, then ask for exactly the planes that motion needs:

1. **Independent motion** — its own layer: the hero product or subject, each CTA button, each offer
   badge, starburst or ribbon, a prop that floats or spins on its own.
2. **Group motion** — separate layers that you will animate together in one `null` group: a label
   and its button, a number and its badge. Ask for the text glyphs on their own layer in front of
   a clean, text-free plate (the splitter rebuilds the surface under the letters), so the pair can
   squash and pulse as one without the letters smearing.
3. **Stays still** — merged into the background: backdrop gradients, studio floor, textures,
   ambient light, contact shadows, small decoration nobody needs to move.

Aim for **4 to 7 layers**. Fewer merges things you want to move; more fragments the picture and
gives the splitter more chances to invent edges. Then write `--layers-description` in the layer
model's own format, **front to back** (Layer 1 is the topmost, Layer N the background):

```text
Decompose this image into N layers with the following specifications:

Number of layers: N
Layer 1: <front-most text glyphs, e.g. "the WIN 888 lettering only">
Layer 2: <CTA button / badge surface / ribbon, text-free under its label>
Layer 3: <the hero product, complete and intact>
...
Layer N: <clean full-bleed background without foreground objects>
```

Rules for the plan:

- One element per line, named by what it looks like and where it is ("gold ribbon banner across
  the top", "pink pill button bottom right"), not by its role alone.
- Keep the hero intact on its own line, separate from badges or buttons that overlap it.
- Disconnected items on the same plane are separated by pure transparency: write "no haze, glow
  or shared tint connecting them" when two props sit close together.
- The last line is the background only: gradients, environment, texture, lighting.
- Without `--layers-description`, `ming` receives a built-in default that follows the same
  front-to-back rules with 4 to 7 layers; a plan written for the picture is still better.
- For `gemini`, a plain list ("ribbon, WIN 888 lettering, chest, button, DRAW NOW label,
  background") is enough: it is appended to that provider's own prompt as the layer plan.

The plan is only for the provider. `kiwibeat split` still numbers its output files bottom to top,
and you still decide z yourself (below).

### Split-friendly image generation

When you generate the poster yourself before splitting it (with an image model), ask for a
picture that splits cleanly: crisp subject silhouettes, a clear gap or contrast between each
subject and the backdrop, buttons and badges as distinct solid shapes, and compact, grounded
contact shadows right under each object. Avoid sprawling diffuse shadows that cross the canvas,
heavy fog or glow over movable props, and props that overlap the hero by more than a corner: the
splitter has to cut through all of these, and whatever it guesses is visible once the parts move.

---

## Path B — Zero-key Nano Banana subagent or web-exported layers (`--from-layers`)

Use this when `KIWIBEAT_SPLIT_API_KEY` is not set and either:
- **your host environment has a built-in Nano Banana / image subagent** (for example Antigravity's
  `image-generator`), or
- **the user exported full-canvas aligned PNG layers** from Google AI Studio web UI (selecting
  **Gemini Nano Banana 3** and prompting for layer decomposition) into a local folder.

### How to decompose with a built-in Nano Banana subagent (`image-generator`)

Because `image-generator` produces one image per call, make the motion plan from Path A first
(which planes move on their own, which move as a group, which stay in the background), then pick
**3 to 5 visual layers** (do not over-fragment; on this path keep text painted on a button or badge
together with that button or badge, since rebuilding a text-free plate per call is unreliable):

1. **Layer 0 (background plate)**: ask `image-generator` (passing `<picture>` as the reference image
   and matching its aspect ratio) for a clean full-canvas background plate with all movable
   foreground subjects/buttons/headlines removed and naturally filled in.
2. **Layers 1..N (foreground elements)**: for each movable element, ask `image-generator` (again
   referencing `<picture>` at the same aspect ratio) to isolate **only** that element at its **exact
   original position and scale** on a **full-canvas transparent RGBA PNG** (`alpha = 0` everywhere
   outside that element; no white or checkerboard backdrop).
3. Run `kiwibeat split --from-layers` with the saved full-canvas paths in bottom-to-top order (or
   pass a single folder holding exported layer images sorted by filename):

```
kiwibeat split --image <picture> \
    --from-layers <bg_image> <fg_1.png> <fg_2.png> ... \
    --out <job>/split \
    --text "<what to animate, in the user's words>" \
    [--preset <id> ...]
```

`--preset` writes `particle_effects` as in Path A. `--from-layers` needs no API key and makes no
network call. It crops each full-canvas image to its
visible pixels, maps its `[x, y, w, h]` box back to `<picture>`'s exact dimensions (even if the
tool rendered at another resolution such as `864x1152` for a `750x1000` poster), and warns in
`notes` if any foreground layer came back fully opaque instead of transparent (re-generate that
layer with transparency if so).

---

## Output & post-split check (both paths)

`--out` must be a new or empty folder, or one an earlier `kiwibeat split` wrote. It writes:

```
<job>/split/
├── layers/00-background.png   cropped, transparent PNGs
├── layers/01-foreground.png
└── request.json               layer_urls (relative paths), layer_positions [x, y, w, h], canvas_size, text,
                               particle_effects (with --preset)
```

Before `prepare`:

- Open every `layers/*.png`. Each should be one element; note layers that are empty, duplicated,
  opaque over the whole canvas when they should be transparent, or that merged two elements. If a
  layer is unusable, re-split with a clearer `--layers-description` (or re-extract that single
  layer in `--from-layers`).
- `layer_positions` are where each cropped layer sits on the canvas. They are the rest layout: keep
  them unless the user asks for a different layout.
- **Stacking is yours to decide.** The files are numbered bottom to top as a hint, not a guarantee,
  so `request.json` carries `preserve_layer_order: false`. Decide z from what each layer shows
  (background lowest, text and the call to action on top) and say so in your inventory.
- Text that was part of the picture stays painted inside the layer images; list it in the inventory
  and do not add it again as text layers.
- **Layers that cover the whole canvas stay where they are.** Besides the background, a splitter
  often returns a full-canvas, partly transparent layer (a vignette, a haze, a floor shadow or
  reflection), sometimes with one element baked into it. Keep such a layer still at its position
  with scale 1: moving or scaling it shows its edges or drags the shading across the scene. An
  element baked into it cannot move on its own; say so in the inventory instead of moving the layer.
  If the user asked for exactly that element to move, still keep the layer still: tell the user why,
  and offer to split the picture again with a `--layers-description` that names the element so it
  comes out as its own layer.
- **Pieces that belong together move together.** A label split from its button, a number split
  from its badge or ribbon: put the pair in one `null` group and animate the group, so the text
  never slides off its plate. A label layer may carry more than the label (stray glints, a large
  transparent box): that is fine inside the group, but mention it.
- **Pivot on what you see, not on the layer box.** A layer often includes a baked shadow or glow
  that makes its box bigger than the object. Scale and swing about the centre (or the foot) of the
  visible object: measure the opaque body in the preview (`opaque_bbox` in `ctx/context.json` is the
  box of everything non-transparent, glow included, so look at the picture) and put the anchor there.
- A shadow painted into the background will not follow its object: keep bounces and floats small.
- A soft glow that ends at its layer's crop box leaves a faint rectangle around the element; look
  for it on a contrasting backdrop and mention it (it is a split flaw, re-split or fix the image).
- The `text` in the splitter's `request.json` is only what was passed to `split`. Put the user's own
  wording there before `prepare`; if you save your request somewhere else, fix the relative
  `layer_urls` paths.
- Read `notes` in the result: dropped empty layers, an opaque foreground warning, a skipped
  composite image, or an answer canvas whose aspect differs from the picture.

Then continue with step 2 of the skill: `kiwibeat prepare --request <job>/split/request.json --out <job>/ctx`.

## Failures

| `error_code` | Meaning |
|---|---|
| `SPLITTER_NOT_CONFIGURED` | no provider/key and no `--from-layers`: use a built-in image subagent + `--from-layers`, ask the user to configure a key / provide layers, or animate the flat image as one layer |
| `SPLITTER_FAILED` | an HTTP error or an answer without usable layers; the provider's message is included (key redacted) |
| `SPLITTER_TIMEOUT` | no answer in time; raise `KIWIBEAT_SPLIT_TIMEOUT` or use a smaller picture |
| `INVALID_REQUEST` | bad `--image` / `--from-layers`, an unknown `--preset` id (the message lists the built-in ones), or `--out` is a non-empty folder this command did not create |
| `CONFIG_INVALID` | a bad `KIWIBEAT_SPLIT_*` value |
