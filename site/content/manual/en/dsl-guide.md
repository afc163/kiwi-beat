# Motion DSL basics

KiwiBeat uses a motion DSL (domain-specific language) as a source file that people and AI can edit together. It describes a canvas, layers and changes over time in JSON. A request to bounce a gift on landing becomes a drop, a squash and a rebound you can adjust separately.

## From request to playback

`request.json` holds the brief and asset paths. `prepare` writes task-specific rules to `ctx/system_prompt.md`. A model, agent or script writes a draft. `check` validates it against the prepared context. `convert` exports it via Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Canvas and layers

### meta

`name` identifies the animation. `width` and `height` are canvas pixels, `duration` is in seconds, `fps` is frames per second and `loop` controls repetition.

### layers[]

Each layer has a unique `id`, a `name`, `type`, dimensions, `description` and `time_range` in seconds. A `layer` references an image via `asset`, `text` stores styled text and `null` groups layers.

### parent · children

Nest each child in the group’s `children` and set its `parent` to the group ID. In [`celebration-gift`](../getting-started/), the `cta` group scales the button and its label together.

### position · anchor

`position` places the anchor in parent coordinates. A larger initial z draws in front of siblings. Keep `anchor` fixed in local coordinates.

### rotation · scale · opacity

Use degrees for z rotation. A `scale` of `[1, 1, 1]` means original size. Set `opacity` from 0 to 1 on each child separately.

## Read a scale segment

A static property uses `a: false` and `value`. The gift is 377 × 392 px. A bottom-center anchor keeps its base in place as it compresses.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

An animated property uses `a: true` and an `animation` array. This excerpt is just the third scale segment of the `gift` layer, shown on the home page as `gift.scale.animation[2]`.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` gives the start and end in seconds. In 80 ms the gift goes from 94% wide and 107% tall to 108% wide and 92% tall. `easing` sets the two control points of a cubic Bézier curve `[x1, y1, x2, y2]` to vary the speed.

## Validation and reuse

Keep segments adjacent in time. While visible, one segment’s `end` must match the next `start`. Use equal values to hold a pose. For each image, copy `layers[].slot_url` from `ctx/context.json` into `asset.url` without changing it. Keep particles at the top level and edit only fields allowed by `particle_contract.writable`.

Keep the validated DSL, `ctx/` and original assets for later swaps and targeted edits. Use the checklist and validators below to apply the same rules in your pipeline.

## Run a complete DSL file

Finish the installation in [Get started](../getting-started/). Open [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json), a single text layer. In `position.animation`, y goes from 224 to 176 in the first second, moving the title up 48 pixels. From 1 s to 2 s, the title returns to its starting position.

Run these commands from the repository root without images or a model key. Open `out/title/preview/index.html` to see the two-second loop. To lift the title higher, change both occurrences of `176` to `144` in a copy, then validate and export again.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Motion DSL specification](../motion-dsl/) · [Edit the gift animation](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
