# DSL checklist (what `kiwibeat check` rejects most often)

The full rules are in `ctx/system_prompt.md`. This list is the short version to run through before
each `check`. When `check` fails, its `model_feedback` is the authority, not this list.

## Structure
- One JSON object: `meta` (`name`, `duration`, `fps`, `width`, `height`, `loop`) and `layers`.
  `meta.width` / `height` equal the request's canvas.
- Every layer has a unique lowercase `id`, a `type` (`layer` for an image, `text`, `null` for a group),
  `width`, `height`, `time_range`, `description` (`self`, `composite`) and all five transforms:
  `position`, `rotation`, `scale`, `anchor`, `opacity`.
- A child sits inside its parent's `children` array **and** names it in `parent`. No dangling
  parents, no cycles, no duplicate ids.

## Images
- **Every** layer listed in `ctx/user_message.md` appears exactly once, as its own `type: "layer"`,
  even if it does not move. Do not merge, drop or redraw them.
- `asset.url` is the layer's URL copied **character for character** from `ctx/user_message.md`
  (`slot_url` in `ctx/context.json`), with `source: "user"`, `format: ""` and `prompt: ""` (a
  non-empty `format` on a user image makes the result uneditable later). Never invent a URL.
- Keep the image's aspect ratio in `width` / `height`. If the request gives a box (`start_bbox`),
  use its size, `anchor: [0, 0, 0]` and its top-left as the starting `position`.
- When the layer order is kept (`source_z` shown in the brief), the layer's position z equals that
  `source_z` in every keyframe. Text layers, groups and particle layers you add take any z in
  between (fractions are fine: 2.5 sits between the images at 2 and 3). When the brief shows no
  `source_z` (`preserve_layer_order` is false, as in a request written by `kiwibeat split`), you
  choose every z by role. Inside a group, children are ordered among themselves by their own z
  (0, 1, 2…); **the `null` group's own `position.z` places the whole group among top-level layers
  (including particle layers)** — set the group's `z` above ambient particles (`z >= 2`), never near
  `0`, or particles at `z = 1.5` will draw over the badge/button. When the request lists the same image more than once, the order
  cannot be kept: the brief shows no `source_z`, you choose z by role (background lowest, call to
  action and text on top), and `check` reports the warning `layer_order_unresolved` /
  `duplicate_urls` — tell the user the stacking was decided by role, not by the order of the list.

## Transforms and animation
- A property is either static `{"a": false, "value": [...]}` or animated
  `{"a": true, "animation": [segments]}`; each segment has `t: [start, end]`, `start`, `end` and
  `easing` (four numbers). Position, rotation, scale, anchor are 3-element arrays; opacity is 0–1.
- Images the request did not position must not pile up: `check` reports one image covering most of
  another as a soft error. Keep atmosphere layers (glows, light rays) from swallowing each other, or
  accept an intended overlap with `--final`.
- Segments of one property run in time order and do not overlap. Write them back to back (when you
  shorten or lengthen one segment, move the start of the hold after it so there is no gap): to keep
  a value for a while, add a hold segment whose `start` equals its `end`. Each segment starts at the
  value the previous one ended on; a jump is only acceptable while the layer is invisible
  (opacity 0), which is how a loop resets.
- Rotation is in degrees around z: `[0, 0, angle]`. Scale `[1, 1, 1]` is 100%.
- **Do not animate `anchor`.** Move, rotate or scale the layer instead.
- **Opacity is not inherited.** A child keeps its own opacity while its parent fades: when a parent
  fades in or out (a button with its label, a card with its texts), give every child the same
  opacity animation, or the child stays fully visible over a faded parent. Position, rotation and
  scale *are* inherited.
- `position` places the layer's anchor point. To rotate or scale about the centre, set
  `anchor: [width/2, height/2, 0]` and put the centre in `position`. Choose the anchor for the
  motion: bottom-centre for something standing on a surface (it squashes onto the ground), and for
  an element touching a canvas edge the edge side, so a pulse grows into the canvas instead of out
  of it. In a group, a child's `position` is measured from the group's top-left corner.
- Something must actually move: a DSL where nothing changes is rejected.

## Text
- A text layer carries `content`, `font`, `size`, `color`, `align` at the layer level.
- `position` of a text layer is the alignment point on the **baseline**: with `align: "center"`,
  `position.x` is the centre x of where the text should sit, not its left edge.
- Text the user asks for (a headline, a button label) that no image contains is a new
  `type: "text"` layer; that is allowed even when the brief says the request has 0 native text
  layers. Prefer a text layer over text drawn inside an SVG.
- Text width is not measured for you. Estimate it (about 0.55 × `size` per Latin letter, 1 × `size`
  per CJK character) and keep the whole line inside the canvas with a margin at its final position.
- `font`: a common family such as `Arial` or `sans-serif`; the viewer's device supplies the glyphs.
- Do not add text that is already painted in an image. Text supplied by the request as native text
  layers must appear exactly once, with content and style unchanged.

## Drawing (only when the request has no image for it)
- Inline SVG goes in `asset.svg` with `source: "llm_svg"`, `format: "svg"`: one `<svg>` element with
  `xmlns`, `viewBox` starting at `0 0`, `width` and `height` matching the layer; basic shapes and
  gradients only; no scripts, events, external links or embedded images.
- When the request brings its own images, do not add decorative drawings unless the user asked.

## Edits
- Start from `ctx/base_dsl.json`. Change what the instruction asks and nothing else; keep ids, image
  URLs and existing drawings as they are. New content in an edit is a text layer or a group, not a
  new drawing, unless the instruction asks for one.

## Targeted edits
- Only the layers in `edit.target_ids` change, and only their `editable.target_fields` (motion,
  size, name, description; text fields on text layers). `id`, `type`, `parent`, `children` and the
  order of layers are locked, as are `meta.duration` / `fps` / `loop` / canvas (use `meta_overrides`).
- Keep every target layer in the answer; keep its keyframes inside `editable.time_bounds`.
- Do not change a target's image yourself: image swaps go through `replacement_assets` in the request.
- A swapped layer: `width`, `height`, `anchor` stay in the old size's coordinates (as in
  `base_dsl.json`); `check` sets the new pixel size and rescales the anchor, but **never `scale`**.
  If `edit.replacements[].new_size` differs from `old_size`, multiply every `scale` value of the
  layer by `fit = min(old_w / new_w, old_h / new_h)`; otherwise a larger image is drawn at its full
  pixel size. A swap whose sizes differ by more than about 25% therefore needs an
  `edit_instruction` (not the `code_only` shortcut), and a look at the preview.
  `check` appends `·replaced` to the name of a layer whose image was swapped; tell the user.
- Always edit `ctx/base_dsl.json` (your copy of it), never the user's DSL file itself.
- If `check` reports an error on a **locked** layer (for example `asset.url must be absolute` for
  an image stored as a bare file path), nothing in `raw.json` can fix it: the base DSL itself is
  invalid. Make a corrected copy of the base (e.g. `file:///abs/path.png` URLs), point `base_dsl`
  at it, and run `prepare` again; tell the user what you corrected.

## Particle layers
- Copy each particle layer from `ctx/context.json` → `particle_effects[].particle_layers` into the
  top level of `layers`, unchanged except for what `particle_contract.writable` allows (position,
  size with the aspect ratio kept, count / lifetime / rate / burst numbers) and within the per-layer
  bounds listed there. `id`, `type`, `name`, `description` and `particle.shape` are read-only: a
  changed value is put back.
- Particle layers stay at the top level (never inside a group) and have no `asset`.
- **Editing a DSL that already has particle layers:** they are in `ctx/base_dsl.json` already; do
  not add `particle_effects` to the edit request. In a targeted edit they are always locked
  (a particle id in `target_layers` is ignored) and a `meta_overrides` duration does not retime
  them; in a whole-DSL edit leave them as they are unless the user asks. `prepare` lists the
  presets they belong to under `particle_sources` in `ctx/context.json`, and
  `convert --context <job>/ctx` finds their scenes again. Layers listed under
  `particle_layers_without_source` come from a scene that is not built in: `convert` then needs
  `--particle-source` for them.
- Place the effect with the layer's `position` (the centre of its box) and z: above the layers it
  should cover. Do not try to animate a particle layer's transform.

## Warnings you may see from `check`
| Code | Meaning for the user |
|---|---|
| `layer_order_unresolved` (`duplicate_urls`) | The same image was listed more than once, so the list order could not be enforced; stacking follows the roles you chose. |
| `layer_order_unresolved` (other reasons) | The result does not keep the requested bottom-to-top order; say which layers are affected. |
| `layout_overlap_unresolved` | Two functional elements overlap more than they should at rest (only with `--final`). |
| `anchor_animation_unsupported` | An edited DSL already animated an anchor; players freeze it at its first value. |
