# Particle effects

Particle layers add a Galacean Effects particle system (confetti, sparkles, bubbles, falling coins,
embers, light dust, snow, petals, neon pixels) on top of the ordinary layers. They render **only in
Galacean Effects**: the Lottie output and the Lottie tab of the preview page leave them out. Say this
to the user whenever you add particles.

## Built-in presets

```
kiwibeat presets list            # ids, what each is for, default size, layer ids
kiwibeat presets show <id>       # everything about one preset
```

| Preset | Looks like | Use for | Area |
|---|---|---|---|
| `confetti` | ribbons and paper bits in six colours falling from the top, continuous | celebrations, wins, sale openings | whole canvas |
| `sparkle_burst` | a burst of gold sparks and star glints from one point, repeating about every 1.6 s | highlighting one element (a gift, a prize, a button) | a 400 px box you place |
| `bubbles` | soft bubbles and light specks rising slowly, continuous | calm, fresh, drinks, beauty | whole canvas |
| `golden_rain` | coins and red envelopes falling under gravity, continuous | rewards, cash-back, lucky draws | whole canvas |
| `fire_embers` | orange-red embers and hot sparks flying up from the bottom, weaving and flickering, continuous | game battles, versus screens, action and sports | whole canvas |
| `ambient_dust` | warm-gold light motes and soft out-of-focus orbs drifting slowly, fading in and out, no burst, continuous | calm warmth: morning rooms, fantasy forests, space dust, premium product ambience | whole canvas |
| `snow_drift` | big soft near flakes and small sharp far ice crystals falling with a gentle sway, continuous | winter events, holiday sales, snow globes, greeting cards | whole canvas |
| `petal_breeze` | pink petals blowing diagonally from the upper left, tumbling, continuous | brand splash screens, spring, beauty and gifting, fantasy nature | whole canvas |
| `neon_pixels` | cyan, magenta and green pixel squares and tiny 0/1 digits hopping upward and flickering, continuous | retro arcade, cyber and street culture, e-sports | whole canvas |

Which to pick, by the mood the user asks for: celebration or launch → `confetti`; reward, money,
lucky draw → `golden_rain`; fresh, drinks, skincare → `bubbles`; battle, clash, energy →
`fire_embers`; calm, warm, premium, dreamy → `ambient_dust`; winter or holidays → `snow_drift`;
spring, romance, beauty → `petal_breeze`; games, tech, cyber → `neon_pixels`; one element to
highlight → `sparkle_burst` on it.

Choose at most one whole-canvas preset plus, if needed, one local `sparkle_burst`; more than that
buries the content (a request carries at most 8 particle effects anyway). Sizes in `presets list`
are for the 750×1000 canvas the presets were authored on; `prepare` scales every preset to the
request canvas (the `sparkle_burst` box becomes smaller on a small or wide canvas, never below about
240 px). `bubbles` and `sparkle_burst` are faint on very light backgrounds; `fire_embers` and
`ambient_dust` read best on dark ones; `snow_drift` is quieter on very light ones.

## Using a preset

1. Add it to a `layer_urls` request with `canvas_size` (`particle_effects` requires at least one
   layer image in `layer_urls`, and presets scale to `canvas_size`):
   `"particle_effects": [{"preset": "confetti"}, {"preset": "sparkle_burst"}]`
   (`kiwibeat presets request confetti --out request.json --text "..."` writes a starting request.)
   A poster gets its presets at split time: `kiwibeat split ... --preset confetti sparkle_burst`
   writes them into the split's `request.json`.
2. `kiwibeat prepare` as usual. `ctx/context.json` then has `particle_effects` (the layers to copy
   into your DSL) and `particle_contract` (what you may change, with the bounds for each layer).
3. In your storyboard, give the particles a role: where, at which depth, on which beats (below).
   In the DSL, copy each particle layer to the top level of `layers` and adjust only:
   - `position` — the centre of the effect's box. `prepare` has already placed a whole-canvas preset
     so that the edge its particles enter from (top for `confetti` / `golden_rain` / `snow_drift`,
     bottom for `bubbles` / `fire_embers` / `neon_pixels`) lies on the canvas edge, and centred
     `ambient_dust` / `petal_breeze`, whose particles appear over the whole area — leave it there;
     on a wide or square canvas the box is larger than the canvas on purpose. Move `sparkle_burst`
     onto the element it should highlight;
   - z (third position value) — decide it like any other layer, by the 2.5D depth rules below
     (a fraction between two image layers is fine). One renderer limit: in Galacean Effects
     particles are currently drawn **over text layers even when their z is lower** (images respect
     z), so do not count on rain or confetti passing behind a `type: "text"` headline — text painted
     inside an image layer is fine; keep native text readable by placement and contrast;
   - burst timing (`time`, `interval`, `cycles`) within the bounds — synced to the motion (below);
   - size, keeping the aspect ratio, and the numeric emission values, inside the listed bounds.
     A preset looks best near its default size (about 0.5× to 1.6×).
4. `kiwibeat check`, then `kiwibeat convert --context <job>/ctx`: the particle scenes and textures
   are found through the context (or by the preset's layer ids), copied into `preview/assets/`, and
   the preview opens on Galacean Effects.

## 2.5D depth: the particle sandwich

Flat particles on top of everything look pasted on. Sandwich them between the image layers so the
scene reads in depth:

| Depth | z | What |
|---|---|---|
| background | 0 | the backdrop image |
| ambient particles | about 1.5 | any whole-canvas preset (`confetti`, `golden_rain`, `bubbles`, `fire_embers`, `ambient_dust`, `snow_drift`, `petal_breeze`, `neon_pixels`) |
| hero, headline ribbon / badge | 2 to 3 | the 3D product, the ribbon or starburst |
| foreground burst | 3.5 to 4.5 | `sparkle_burst`, over the hero, badge or CTA it highlights |
| CTA, front text plates | above the hero | buttons and labels (still above the burst when the burst must not cover the label) |

Coins, confetti and bubbles then pass **behind** the hero and its ribbon (real parallax), while the
sparkle pops **in front** of the thing it celebrates. **Group `z` rule:** when a badge, ribbon or
button is wrapped in a `null` group, **the `null` group's own `position.z` determines whether the
whole group draws in front of or behind top-level particle layers** (children's `z` only orders
siblings inside that group — a group at `z = 0.001` will be covered by `confetti` at `z = 1.5` even
if its children say `z = 5`). Only z changes on a whole-canvas preset: never move the `position.xy`
that `prepare` gave it (it lines the entry edge up with the canvas edge).

## Beat-sync and density

- Fire `sparkle_burst` on the motion's beats, not on its own clock: set `bursts[0].time` to the
  hero's landing impact or the badge's snap (for example `0.45` for a hero landing at 0.45 s), and
  `interval` to the CTA heartbeat or breath period (`1.1`–`1.2` s), staying inside the contract
  bounds. Put the burst's `position` on the element that lands or snaps at that moment.
- Scale emission and burst counts to the mood, inside `particle_contract` bounds: about
  `1.3×–1.8×` the preset values for festive climaxes (sales, wins, lucky draws), `0.8×–1.0×` for
  clean beverage, beauty or minimal scenes.

## What to expect when it plays

- Continuous presets (every one except `sparkle_burst`) start empty at the beginning of every
  loop and fill the canvas over the first second or two; a seamless loop of the ordinary layers does
  not make the particles seamless. Say so if the user asks for a perfect loop. `ambient_dust`,
  `petal_breeze`, `neon_pixels` and the far crystals of `snow_drift` fade in over the canvas, so
  they fill it within about 1.5 s; `fire_embers` stays densest in the lower half.
- On a canvas much wider or shorter than 750×1000 the pieces keep their scaled size and can look
  large (confetti on a low banner); size can only be changed together with the box, within bounds.

## Editing an animation that already has particles

Nothing special in the request: use a targeted or whole-DSL edit as usual. The particle layers
travel inside the base DSL and stay locked in a targeted edit — a particle id listed in
`target_layers` is ignored (`edit.ignored_particle_targets` in `ctx/context.json`). A `meta_overrides` duration retimes the ordinary layers'
keyframes but **not** the particle layers: bursts keep their `time` and `interval`, so they may no
longer line up with the retimed motion, and a burst with `cycles: 0` fires more rounds in a longer
loop — tell the user. Afterwards
`kiwibeat convert --context <job>/ctx` binds them to their presets again (the page still opens on
Galacean Effects).

## Your own particle scene

A request may carry a full effect object instead of `{"preset": ...}`, and `convert` takes the
Galacean Effects scene with `--particle-source <folder or json>` (repeatable): either a folder laid
out like a built-in preset (`kiwibeat presets export <id> --out dir/` gives you one to start from)
or a JSON file `{"ge_source": "scene.json", "bindings": {"<particle layer id>": "<GE item id>"},
"authoring_bounds": [x, y, w, h]}`. Scenes need Galacean Effects format 3.5 or newer (older ones
are upgraded when possible) and emitters without X/Y rotation.

## When Galacean Effects is skipped

`convert` still writes `lottie.json`, and reports `"skipped": {"ge": "... no particle source for
particle layer X ..."}`: the layer's scene was not found. Run `convert` with `--context` pointing
at the `prepare` folder, keep the preset's layer ids unchanged, or pass `--particle-source`.
