# Particle examples

Four 3D posters, split into layers and animated with the built-in particle presets
(`kiwibeat presets list`). The posters are original images generated for this repository; their
layers were produced by `kiwibeat split`. Each folder is self-contained:

| File | What it is |
|---|---|
| `poster.jpg` | the flat poster, to try `kiwibeat split` on (see [`../split/README.md`](../split/README.md)) |
| `layers/` | the layers the split produced, numbered bottom to top as the splitter returned them: `00-background.jpg`, `01-foreground.png`, ... |
| `request.json` | the request: `layer_urls`, `layer_positions` (the rest layout the split measured), `canvas_size`, `preserve_layer_order: false`, `particle_effects`, and in `text` what a user asked for |
| `make_raw.py` | a hand-written answer standing in for the model: writes `raw.json` from `ctx/context.json`. Its docstring is the layer inventory and the storyboard |

## Run one

From the repository root, like the quick start (replace `celebration-gift` with another folder name):

```bash
kiwibeat prepare --request examples/particles/celebration-gift/request.json --out out/celebration-gift/ctx
python examples/particles/celebration-gift/make_raw.py out/celebration-gift/ctx out/celebration-gift/raw.json
kiwibeat check   --context out/celebration-gift/ctx --input out/celebration-gift/raw.json --output out/celebration-gift/final.json
kiwibeat convert --input out/celebration-gift/final.json --out out/celebration-gift/preview --context out/celebration-gift/ctx
open out/celebration-gift/preview/index.html      # or double-click it
```

`check` passes with no warnings and leaves the answer as it is, and `convert` lists every particle
layer under `particles.bound` (none `unbound`, nothing `skipped`).

**Particles render only in Galacean Effects.** The preview page opens on the Galacean Effects
renderer; its Lottie tab plays the ordinary layers and says that the particle layers are shown only
in Galacean Effects (the Lottie file has no particle layers).

## The examples

| Folder | Canvas | Presets | What it shows |
|---|---|---|---|
| `celebration-gift` | 864 × 1152 | `confetti`, `sparkle_burst` | **Mode A (popup reveal).** A red-and-gold gift over a cream stage. Confetti falls behind the gift for 2.5D depth; the gift makes a compact 48 px drop and lands at 0.45 s with a bottom-anchored squash, then hovers 12 px above its pedestal shadow with a lagging ±2.2° tilt; a sparkle bursts in front of it on landing and on the heartbeat beats; the OPEN GIFT button punches in at 0.50 s with double-beat heartbeats and stillness holds. 4 s, crisp 0.18 s curtain snap. |
| `lucky-treasure` | 864 × 1152 | `golden_rain`, `sparkle_burst` | **Mode A (popup reveal).** A treasure chest on a red stage. Call-and-response choreography: the chest pops up, the WIN 888 ribbon unfurls and stays dignified, and the DRAW NOW button alternates double-beat heartbeats with two compact 22 px chest hops (each landing firing a sparkle burst on the lid seam); coins and red envelopes rain behind everything. 4.5 s, crisp 0.18 s curtain snap. |
| `fresh-beverage` | 1024 × 1024 | `bubbles` | **Mode B (seamless always-on loop).** A soda bottle on a teal floor, complete from `t = 0`. The bottle floats 10 px with a quarter-cycle lagging ±1.4° tilt, the ice cube bobs and turns half a cycle offset, and the TRY FRESH button fires two calm double-beat heartbeats with stillness holds; bubbles rise behind them. 5 s, seamless first-frame = last-frame loop. |
| `flash-sale-banner` | 1344 × 756 | `confetti`, `sparkle_burst` | **Mode B (always-on ad-delivery feed banner).** Complete poster layout from `t = 0`, zero fade-out. The headphones hover 12 px with a lagging ±1.8° tilt; the GRAB DEAL button fires two double-beat heartbeats with a sparkle burst ringing its outline each time; the 50% OFF badge gives a restrained answering micro-tick between the CTA beats; confetti falls behind everything. 4 s, seamless first-frame = last-frame loop. |

## How the split layers are used

The answers follow the rules for split layers in
[`skills/kiwi-beat/references/split.md`](../../skills/kiwi-beat/references/split.md):

- **Text painted in the poster stays in the images.** Every label (OPEN GIFT, WIN 888, DRAW NOW,
  TRY FRESH, 50% OFF, GRAB DEAL) is an image layer; no text layer is added.
- **Pieces that belong together move together.** A label split from its plate is grouped with it in
  a `null` group, and the group is animated: `cta` (button plate and label) in every example,
  `ribbon_group` (ribbon and WIN 888) in `lucky-treasure`, `badge` (badge and 50% OFF) in
  `flash-sale-banner`. Each group's frame is its plate's box; a child sits at its box's top-left
  minus the plate's. Opacity is not inherited, so both children of a group carry the fade.
- **Layers that cover the whole canvas stay where they are.** In `fresh-beverage`, layer `[1]` is a
  full-canvas, partly transparent dark vignette with the lime slice and the floor reflections baked
  in: it stays at (0, 0) with scale 1 the whole time, and the lime stays still with it.
- **Pivot on what you see.** The gift and the chest scale about their foot (bottom centre of the
  visible body; the chest's body starts 19 px into its box); the DRAW NOW and TRY FRESH groups pulse
  about the plate without the glow or shadow under it; the badge group spins about the starburst's
  visible centre (173, 171.5 in the badge's box).
- **Shadows painted into the background do not follow.** The gift, the chest and the headphones
  have a shadow painted below them, the bottle a reflection, so their drops, hops and floats stay
  compact (12, 22, 10 and 12 px hover/hop travel, and a 48 px entrance drop for the gift).
- **Stacking is decided by role** (`preserve_layer_order` is false; note that a `null` group's own
  `position.z` orders the whole group against top-level particle layers):

| Folder | Bottom to top (z) |
|---|---|
| `celebration-gift` | background 0, **confetti 0.5**, gift 1.5, **sparkle 2.5**, button group 3.5 |
| `lucky-treasure` | background 0, **golden rain 0.5**, chest 1.2, **sparkle 1.8**, ribbon group 2.2, button group 3.5 |
| `fresh-beverage` | background 0, vignette 1, **bubbles 1.5**, ice 2, bottle 3, button group 4 |
| `flash-sale-banner` | background 0, **confetti 0.5**, headphones 1.5, badge group 2.2, **sparkle 2.8**, button group 3.5 |

## Where the particles go

- `celebration-gift`: the confetti falls **behind** the gift (`z = 0.5` vs gift `z = 1.5`) for
  2.5D depth, with festive 1.4× emission density. The sparkle (a 520 px box centred on the gift's
  upper face and bow) sits in front of the gift (`z = 2.5`) and behind the button group (`z = 3.5`);
  its bursts fire at the 0.45 s landing and repeat every 1.25 s (1.70, 2.95 s) in sync with the CTA
  heartbeat's second pops.
- `lucky-treasure`: the rain is behind the chest, the ribbon and the button, so the prize and the
  call to action stay clear while coins pass behind them. The sparkle sits on the chest's lid seam,
  in front of the chest (`z = 1.8`): 3 bursts, 1.62 s apart (0.45, 2.07, 3.69 s), hitting the pop
  landing and both answering hop landings.
- `fresh-beverage`: the bubbles are atmosphere, in front of the vignette (under it they would be
  dimmed) and behind everything else; their rate is raised from 6 to 9 per second.
- `flash-sale-banner`: the confetti stays behind everything (`z = 0.5`). The sparkle (`z = 2.8`) is
  behind the button group (`z = 3.5`), centred on it, so the sparks fly out around the plate and
  never cover GRAB DEAL; its 2 bursts are timed to the button's Mode B heartbeats (0.20, 2.20 s).

A burst lives up to 1.5 s, longer than these intervals, so `make_raw.py` gives the sparkle layers
room for two bursts at once (`maxCount`); `check` would raise it to that anyway.

## What to look for

- Galacean Effects tab: the particles in front of and behind the right layers, the sparkles on the
  landings and pops, each label riding on its plate through every entrance and pulse.
- Continuous presets (`confetti`, `golden_rain`, `bubbles`) start empty when the animation starts,
  and again at every loop. Two examples (`celebration-gift`, `lucky-treasure`) use Mode A entrances,
  so the particle build-up reads as part of the reveal; the other two (`fresh-beverage`,
  `flash-sale-banner`) use Mode B seamless first-frame = last-frame loops for their ordinary layers
  while their continuous particles restart at `t = 0` (`bubbles` needs about 3.5 s to reach the top,
  which is why `fresh-beverage` lasts 5 s).
- Lottie tab: every ordinary layer and the notice about the particle layers.

## Canvases that are not 750 × 1000

The presets are authored on 750 × 1000; `prepare` scales them to the request's canvas (a
full-canvas preset covers the canvas with its entry edge on the canvas edge; a local one is scaled
to fit, not below 240 px), and `ctx/context.json` shows the result:

- 864 × 1152: `confetti` and `golden_rain` become 864 × 1152; `sparkle_burst` becomes a 461 px box,
  which the examples widen to 520 px to cover the gift and the chest.
- `fresh-beverage`: `bubbles` becomes 1024 × 1365 with its emitting bottom edge on the canvas
  bottom; the example keeps the box where `prepare` put it.
- `flash-sale-banner`: `confetti` becomes 1344 × 1792 to cover the banner's width with its top edge
  on the banner's top, so the pieces are 1.8 times their authored size (the price of covering a
  wide canvas with a portrait preset). `sparkle_burst` comes as a 302 px box; the example makes it
  460 px so the sparks clear the 353 × 111 button.

## The images

Opaque backgrounds are stored as JPEG (`prepare` takes PNG and JPEG layers alike); transparent
foreground layers are stored as PNGs (true 8-bit RGBA where soft edges matter, compact palette PNGs
elsewhere). In `lucky-treasure`, the DRAW NOW button plate is cropped cleanly without any rectangular
glow halo, and the soft glow above the ribbon fades out before its cropped box edge.
