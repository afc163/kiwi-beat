# Edit examples

Three edits of the same animation: the result of the
[`celebration-gift`](../particles/celebration-gift) particle example, with its confetti and sparkle
layers. Each request names it as `"base_dsl": "../../out/celebration-gift/final.json"` (relative to
the request file, so it is `out/celebration-gift/final.json` in the repository root). Make it first,
from the repository root (the first three commands of the particle examples' quick start):

```bash
kiwibeat prepare --request examples/particles/celebration-gift/request.json --out out/celebration-gift/ctx
python examples/particles/celebration-gift/make_raw.py out/celebration-gift/ctx out/celebration-gift/raw.json
kiwibeat check   --context out/celebration-gift/ctx --input out/celebration-gift/raw.json --output out/celebration-gift/final.json
```

| Request | Kind | What changes |
|---|---|---|
| `request.json` | whole-DSL edit | the whole piece gets snappier: a faster drop, higher hops, the button right after the landing and pulsing twice as often |
| `targeted-request.json` | targeted layer edit | the red gift becomes `crown_gift.png`, a larger render, shown exactly where and as large as the red gift; the animation lasts 5 s instead of 4 |
| `code-only-request.json` | targeted edit, code only | the red gift becomes `crown_gift_small.png`, the same render at about the red gift's size; the animation lasts 3 s |

`crown_gift.png` (600 × 608) and `crown_gift_small.png` (377 × 382) are one 3D render, generated for
this repository, at two sizes. The gift layer they replace is 377 × 392.

## Whole-DSL edit: `request.json`

`edit_instruction` and `base_dsl` only: someone has to rewrite the DSL. Use it with your agent and
the skill, or with your own model: `kiwibeat generate --request examples/edit/request.json --out out/edit`.
There is no hand-written answer for it here.

## Targeted layer edit with a larger image: `targeted-request.json`

`target_layers` names the one layer that may change (`gift`); every other layer, the particle
layers included, is locked. `replacement_assets` swaps the gift's image and `meta_overrides` sets
the duration: both are applied by code. The new image is much larger than the old one, so the
answer has to size it; `make_raw.py` stands in for the model and does exactly that.

```bash
kiwibeat prepare --request examples/edit/targeted-request.json --out out/edit-targeted/ctx
python examples/edit/make_raw.py out/edit-targeted/ctx out/edit-targeted/raw.json
kiwibeat check   --context out/edit-targeted/ctx --input out/edit-targeted/raw.json --output out/edit-targeted/final.json
kiwibeat convert --input out/edit-targeted/final.json --out out/edit-targeted/preview --context out/edit-targeted/ctx
open out/edit-targeted/preview/index.html
```

**The size rule for a swapped image.** `check` gives the target layer the new image's pixel size
(`width` / `height` 377 × 392 → 600 × 608) and rescales its `anchor` by (new_w / old_w,
new_h / old_h), but it never touches `scale`. Left alone, the render would be drawn at 600 px, 1.6
times the red gift. So the answer, written from `ctx/base_dsl.json`:

- keeps `width`, `height` and `anchor` in the **old** size's coordinates, as they are in
  `base_dsl.json`. Here the anchor is already the gift's foot, the bottom centre `[188.5, 392]`;
  `check` turns it into `[300, 608]`, the crown gift's bottom centre. (A base anchor at the top-left
  `[0, 0, 0]` may be moved, still in old coordinates, to the bottom centre `[old_w/2, old_h, 0]`,
  adding the same offset to every `position` value.)
- multiplies **every** `scale` value of the layer (each keyframe's `start` and `end`, x and y) by
  `fit = min(old_w / new_w, old_h / new_h)`, with the sizes from `ctx/context.json` →
  `edit.replacements[]` (`old_size`, `new_size`): `min(377/600, 392/608) = 0.6283`. The landing
  squash `[1.08, 0.92]` becomes `[0.6786, 0.5781]`: the same squash on the smaller base.
- leaves `position`, `rotation` and `opacity` alone, so the drop, the hover, the tilt and the fade
  stay as they were (`base_dsl.json` is already stretched to 5 s: `edit.meta_overrides.retime_factor`
  1.25).

What to look for: the crown gift stands on the red gift's foot, 377 px wide like the red gift, and
drops, hovers, tilts and fades as before, a quarter slower. `check` appends `·replaced` to the
layer's name. Compare `final.json` with `ctx/base_dsl.json` layer by layer: only `gift` differs
(its size, anchor, image, name, description and scale); `convert` binds the four particle layers
again from the context. The particle layers keep their own timing (a new duration retimes keyframes,
not particle bursts): the sparkle still bursts at 0.45 s and every 1.2 s, so in the 5 s version it
no longer meets the retimed landing (0.56 s) and heartbeat second pops (2.06 and 3.56 s).

## Code-only edit: `code-only-request.json`

Only `replacement_assets` and `meta_overrides`, no `edit_instruction`: there is nothing to write.
`prepare` prints `"code_only": true`, and `check` runs without `--input`:

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit-code-only/ctx
kiwibeat check   --context out/edit-code-only/ctx --output out/edit-code-only/final.json
kiwibeat convert --input out/edit-code-only/final.json --out out/edit-code-only/preview --context out/edit-code-only/ctx
open out/edit-code-only/preview/index.html
```

This works without writing because `crown_gift_small.png` is about the old layer's size: `check`
sets 377 × 382 and the anchor `[188.5, 382]`, and scale 1 is still right. Swapping in the 600 px
`crown_gift.png` this way would draw it 1.6 times too large: when the new image's size differs from
the old layer's by more than about 25%, use a targeted edit with an `edit_instruction`, as above.

What to look for: the crown gift in the red gift's place, at the same size, and the whole animation
in 3 s.
