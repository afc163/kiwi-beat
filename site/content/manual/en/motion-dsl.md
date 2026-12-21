# Motion DSL specification

This is the JSON interchange format for a KiwiBeat composition. It covers portable input to `kiwibeat check` and the normalized result. The request describes intent, `ctx/` supplies constraints and assets, and Lottie and Galacean Effects have their own playback formats.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Motion DSL basics](../dsl-guide/) · [Edit the gift animation](../edit-motion/)

Based on KiwiBeat 0.1.0 and `@galacean/dsl-ir` 1.0.0. `?` marks optional fields. All others are required. `[1..]` means a nonempty array. Use finite numbers. The authoring schema rejects undeclared fields even where the CLI can repair older input. Keep `version` and `$schema` outside the composition.

## Composition · meta

```text
Composition
  meta            Meta
  layers          (Layer | ParticleLayer)[1..]

Meta
  name            string
  width, height   number > 0  (px)
  duration        number > 0  (s)
  fps             number > 0  (frames/s)
  loop            boolean
  background_color?  Hex | null
```

Match the request’s canvas dimensions. Times are seconds, converted to frames using `fps`, which may be fractional. `loop` controls repetition. Omit `background_color` or use `null` for no specified background. Hex accepts `#RGB`, `#RRGGBB` and `#RRGGBBAA`.

## Layer structure

```text
id                string
name              string
type              "layer" | "text" | "null"
width, height     number >= 0  (px)
description
  self            string
  composite       string
parent?           string | null
children?         Layer[]
time_range?       [start, end]  (s)
position          Property<Vec3>
anchor            Static<Vec3>
rotation          Property<Vec3>
scale             Property<Vec3>
opacity           Property<Unit>

"layer"           + asset: Asset
"text"            + text: TextFields
"null"            —
```

Use a globally unique, nonblank `id` for references and edits, and `name` for display. The required `description` object describes the layer alone in `self` and its subtree in `composite`. Use `0 ≤ start ≤ end ≤ duration` for `time_range`, defaulting to the whole composition. A zero-length range has no visible interval.

An image layer requires an asset and positive dimensions. A text layer carries styled text. A group uses the string `"null"` and has no visual content of its own.

Omit `parent` or use `null` for roots. Put children inside `children` and set each child’s `parent` to the group ID. The two representations must agree. Avoid dangling references and cycles. Empty child arrays can be omitted.

## Transforms and opacity

Coordinates start at the top left, with x right and y down. Position places the local pivot in parent pixels, or canvas pixels at the root. Higher initial z draws in front of siblings. The group’s z orders its subtree. Use distinct z values rather than array order to express stacking.

Keep the anchor fixed. For an unrotated image at unit scale, its top left is position minus anchor. A 100 × 80 image anchored at `[50, 40, 0]` and positioned at `[320, 180, 1]` starts at `(270, 140)`.

Use degrees for rotation, `[0, 0, angle]` in 2D. Scale is a multiplier, with `[1, 1, 1]` at original size. Opacity runs from transparent (0) to opaque (1). Children inherit position, rotation and scale. Animate opacity on every visible child for a group fade.

## Properties and segments

```text
Unit             number in [0, 1]
Vec3             [number, number, number]
Static<T>        { a: false, value: T }
Property<T>      Static<T> | { a: true, animation: Segment[1..] }

Segment
  t              [startTime, endTime]  (s)
  start, end     Vec3 | [Unit]
  easing         [x1, y1, x2, y2]
  out?, in?      Vec3  (position)
```

Choose exactly one form with the boolean `a`. Segment times are absolute composition seconds, with `0 ≤ t0 < t1 ≤ duration`. Each segment starts at the previous end time and value. Hold a pose by using equal endpoints.

Cubic Bézier easing constrains both x values to [0, 1] and permits y overshoot. `[0, 0, 1, 1]` is linear. Only position supports spatial offsets, `out` relative to the start and `in` relative to the end.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

This opacity track fades in over 0.25 s and holds to 2 s. Static opacity takes a number, animated endpoints use single-element arrays. Position, rotation and scale need three numbers. Anchors are static.

## Image sources · Asset

```text
source = "user"
  url             string
  prompt          ""
  format?         ""

source = "llm_svg"
  format          "svg"
  svg             string
  prompt          string
  url?            "" | URL
```

Copy each `layers[].slot_url` from `ctx/context.json` exactly once per input occurrence. Keep the original proportions and requested stacking order. Use an absolute URL, `file:///` or a Data URL. Leave `prompt` empty and omit `format` or set it to an empty string.

For `llm_svg`, supply a descriptive prompt and one static SVG with namespace, dimensions and a viewBox starting at `0 0`. Leave `url` empty to prefer inline content. Avoid scripts, events, external links and embedded animation. Animate the layer via the DSL.

## Text styles · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Text is positioned at the horizontal alignment point on the first baseline. Font names resolve on the playback device. Letter spacing may be negative.

Prefer a nested `text` block. Input can also put all text fields on the layer. `check` nests them, prefers an existing block and removes `line_height`. The schema rejects mixing both forms or adding that field.

## Particles · ParticleLayer

```text
id, name          string
type              "particle"
width, height     number > 0  (px)
description       { self: string, composite: string }
position          Static<Vec3>
particle.shape    object
particle.options
  maxCount        integer in [1, 16384]
  startLifetime   Expression  (s, > 0)
particle.emission
  rateOverTime    Expression  (/s, >= 0)
  bursts?         Burst[]

Expression        [0, n] | [4, [min, max]]
Burst
  time            number >= 0  (s)
  count           integer >= 0
  cycles?         integer >= 0
  interval?       number >= 0  (s)
```

Copy `particle_effects[].particle_layers` from `ctx/context.json` at the root. Position gives the center and stacking rank. Preserve aspect ratio. Omit ordinary layer fields such as children, assets, time ranges and animated transforms.

The emitter shape is a source-owned, read-only object. Its internals depend on the emitter. Keep ID, name, type, descriptions and shape unchanged. Apply `particle_contract.writable` and the supplied bounds.

Capacity limits simultaneously live particles. The context may set a lower limit. Lifetime must be positive. Rate can be zero. Use `[0, n]` for a constant or `[4, [min, max]]` for a random range with `min ≤ max`.

Burst time is relative to layer activation. Each round emits `count` particles. One cycle fires once. Missing or zero cycles repeat to the layer end. Repeats require a positive interval. For finite cycles, `time + (cycles − 1) × interval` must be less than the layer duration.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

This emission block releases 20 particles at 0.45, 0.95 and 1.45 s.

## Complete composition

This is the normalized result of checking [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). It moves the title up 48 pixels in one second and back in the next.

```json
{
  "meta": {
    "name": "Floating title", "width": 640, "height": 360,
    "duration": 2, "fps": 30, "loop": true
  },
  "layers": [{
    "id": "title", "name": "KiwiBeat", "type": "text",
    "parent": null, "children": [],
    "width": 320, "height": 80, "time_range": [0, 2],
    "description": {
      "self": "Green KiwiBeat title",
      "composite": "Green KiwiBeat title"
    },
    "text": {
      "content": "KiwiBeat", "font": "AlibabaPuHuiTi", "size": 64,
      "color": "#609321", "align": "center"
    },
    "anchor": { "a": false, "value": [0, 0, 0] },
    "position": {
      "a": true,
      "animation": [
        {
          "t": [0, 1], "start": [320, 224, 0], "end": [320, 176, 0],
          "easing": [0.45, 0, 0.55, 1]
        },
        {
          "t": [1, 2], "start": [320, 176, 0], "end": [320, 224, 0],
          "easing": [0.45, 0, 0.55, 1]
        }
      ]
    },
    "rotation": { "a": false, "value": [0, 0, 0] },
    "scale": { "a": false, "value": [1, 1, 1] },
    "opacity": { "a": false, "value": 1 }
  }]
}
```

## Validation and diagnostics

After installation, run these commands at the repository root. The first step checks structure offline using the local schema. It prints nothing on success. Use the path in a `ValidationError` to locate a field or array.

```bash
python -m pip install "jsonschema>=4.18"
python - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = read("site/public/schemas/motion-dsl.schema.json")
Draft202012Validator(schema).validate(read("examples/motion-dsl/title.json"))
PY
```

Then run `check` to validate IDs, timing, assets, geometry, hierarchy and particle budgets against the prepared context. Generation requires an animated property or a particle layer. Edits are subject to target and timing limits.

Run the `title.json` commands in [Motion DSL basics](../dsl-guide/). Compare `out/title/final.json` with the input and open `out/title/preview/index.html`.

- Setting `position.animation[1].t` to `[1, 3]` passes the schema but exceeds the two-second duration. `check` returns `MODEL_RESULT_INVALID`. Restore `[1, 2]`.
- Changing only the second segment’s initial y from 176 to 175 creates a jump. At 30 fps, `check` inserts a one-frame linear transition just before 1 s. Change the first segment’s end and the second segment’s start together.

[CLI reference](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
