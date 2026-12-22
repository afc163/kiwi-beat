# Particle presets

KiwiBeat ships nine particle effects that work out of the box. Each one is a
[Galacean Effects](https://github.com/galacean/effects-runtime) (GE) particle scene
plus the small JSON item a request needs to use it.

| id | What it looks like | Area | Emission |
|---|---|---|---|
| `bubbles` | soft sky-blue bubbles rise from the bottom edge, small warm specks twinkle between them | full canvas | continuous |
| `confetti` | paper streamers and paper bits in six colours fall from above the top edge, tumbling | full canvas | continuous |
| `sparkle_burst` | golden star dust and a few four-pointed glints burst from one point | 400 x 400 around a point | a burst every 1.6 s |
| `golden_rain` | spinning gold coins and red gift-envelope tokens fall and speed up under gravity | full canvas | continuous |
| `fire_embers` | hot golden sparks and glowing orange-red embers fly up from the bottom edge, weaving sideways and flickering | full canvas | continuous |
| `ambient_dust` | warm-gold light motes and soft out-of-focus orbs drift slowly, each fading in, glowing and fading out (no burst) | full canvas | continuous |
| `snow_drift` | large soft out-of-focus near flakes and small sharp far ice crystals fall with a gentle left-right sway | full canvas | continuous |
| `petal_breeze` | soft pink petals blow diagonally from the upper left to the lower right, fluttering and tumbling | full canvas | continuous |
| `neon_pixels` | cyan, magenta and electric-green pixel squares and tiny 0/1 digits hop upward and flicker | full canvas | continuous |

The scenes, the textures and the scripts that draw the textures were made for this
project and are released with it under the MIT license.

## Using a preset

```bash
kiwibeat presets list                       # ids, titles, use cases, layer ids
kiwibeat presets show confetti              # everything about one preset
kiwibeat presets request confetti --out request.json --text "Launch day" --canvas 750 1334
```

`presets request` writes a request whose `particle_effects` holds the presets' items,
placed on the canvas (a full-canvas preset is scaled to cover it, a local one to fit;
the aspect ratio is kept). Add your layer images to `layer_urls` (a particle request
needs at least one), then run `kiwibeat prepare` / `kiwibeat generate` as usual. A
request may also name a preset directly: `"particle_effects": [{"preset": "confetti"}]`.

The model only ever sees the request item (the "model-safe view"): where the particles
go, how many, how long they live and when they burst. `kiwibeat convert` finds the GE
scene again from the particle layer ids (`kb_<preset id>_...`) and lets design-bridge
merge it into the Galacean Effects output. Lottie cannot draw GE particle systems:
the Lottie output leaves particle layers out.

## What is in a preset folder

```
particles/<id>/
  preset.json        metadata, the request item and the bindings
  source.ge.json     the GE particle scene (standard format, version >= 3.5)
  textures/*.png     the particle textures, referenced from source.ge.json by relative path
  draw_textures.py   draws textures/*.png from scratch (Pillow only)
```

`preset.json`:

| field | meaning |
|---|---|
| `id` | the folder name (lowercase letters, digits, `_`) |
| `title`, `description`, `use_cases` | what it is and where it fits |
| `default_size` | the canvas the scene was authored on (`[750, 1000]` for all nine) |
| `authoring_bounds` | `[x, y, width, height]`: the area the particles mainly cover on that canvas, in pixels |
| `scaling_note` | what happens when the preset is placed at another size (measured, see below) |
| `ge_source`, `ge_version` | the GE scene file and its `version` |
| `bindings` | particle layer id -> GE item id in `source.ge.json` |
| `texture_fills` | GE ParticleSystem component id -> mean alpha of its texture, in (0, 1] |
| `particle_effect` | one item of a request's `particle_effects`: `motion_profile` and `particle_layers` |

How the pieces fit:

- every particle layer id starts with `kb_<preset id>_` and appears both in `bindings`
  and in `particle_effect.particle_layers`;
- a particle layer's `width`, `height` and `position` describe its box on the authored
  canvas: by default the `authoring_bounds` box, centred on its centre. design-bridge maps
  the box of the layer in the final DSL onto `authoring_bounds` with one uniform scale;
- `particle.shape`, `particle.options` (`maxCount`, `startLifetime`) and
  `particle.emission` (`rateOverTime`, `bursts`) must be exactly what design-bridge reads
  from the GE scene: the DSL's values replace the scene's when it converts, and `shape`
  is in the form of design-bridge's `parseParticleShape`;
- `texture_fills` feeds design-bridge's `particleTextureFills`: its sprite-size
  compensation needs the mean alpha of textures it has not measured itself.

## Making a preset

1. Author a particle scene for a 750 x 1000 canvas in the GE editor or by hand, and keep
   it in the current standard format (version 3.5 or newer; the GE player's
   `getStandardJSON` upgrades older files). design-bridge imports a scene older than 3.5
   as an empty scene, without an error.
2. Keep every particle item's rotation `[0, 0, z]`: design-bridge 1.0 bakes the velocity
   of an emitter tilted around X or Y wrongly. Aim the motion with the emitter shape
   (`Edge` emits along +Y, `Circle` outward in the image plane; `Rectangle` and `Cone`
   emit towards the camera, so use them with a start speed of 0), `positionOverLifetime`
   `linearX` / `linearY` and `gravity`.
3. Use only constant (`[0, v]`) or random-range (`[4, [min, max]]`) values for
   `startLifetime` and `rateOverTime`; curves are fine elsewhere. Give a repeating burst
   (`cycles` 0 or above 1) an `interval` above 0, and give a `Circle` / `Cone` shape an
   explicit `arc` (and `angle` for a cone).
4. Reference textures by relative path (`textures/x.png`), as small straight-alpha
   PNGs with transparent edges. Use invented ids; at most two particle systems per
   preset is a good rule (design-bridge binds either one system or the whole group of a
   source to one placement).
5. Write `preset.json`: copy `shape` (through `parseParticleShape`), `maxCount`,
   `startLifetime`, `rateOverTime` and `bursts` from the scene, set the layer boxes to
   `authoring_bounds`, and name the layers `kb_<id>_<system>`. Make `maxCount` at least
   `rateOverTime x lifetime + the burst particles alive at once`, so the request contract
   does not raise it.
6. Check it: `python -m pytest tests/test_presets.py` (the contract round trip, the ids,
   the files, and, with Node and the bridge installed, the import through design-bridge),
   then convert a small DSL that uses it and watch it in the preview page.

## Scaling notes

The presets were rendered with the GE player 2.11.0 after design-bridge 1.0 merged
them into a DSL, on their authored canvas and at other sizes. What that showed:

- **Canvas and box scaled together** (a 375 x 500 or 1125 x 1500 canvas with the box
  scaled 0.5x / 1.5x): the frames match the authored ones at display size. Positions,
  speeds and gravity are scaled with the box; time is not.
- **A box that is small for its canvas** (0.5x on 750 x 1000): design-bridge enlarges
  the sprites (up to about 2x here) so they keep their authored pixel size; the effect
  looks denser. A full-canvas preset then emits from an edge inside the canvas, where its
  particles fade in mid-air.
- **A box larger than its canvas** (1.5x on 750 x 1000, or a full-canvas preset scaled
  1.624x to cover a 750 x 1624 canvas): sprites grow with the box, the emitting edge
  moves off-canvas, and the canvas fills later and more sparsely.
- **Another aspect ratio** (a full-canvas preset scaled 1.792x to cover a 1344 x 756
  canvas): only 42% of the box is on the canvas. With an entry edge, the kept edge decides
  which part: the lower part for `fire_embers` and `neon_pixels`, where they are densest
  (a wide banner fills well), the upper part for `snow_drift` (its far crystals get sparser).
  `ambient_dust` and `petal_breeze` stay centred and get sparser. Sprites are 1.8x larger.
- **Safe range**: full-canvas presets covering the canvas at about 0.5x to 1.6x of
  750 x 1000 (up to 1.8x for `fire_embers`, `ambient_dust`, `snow_drift`, `petal_breeze`
  and `neon_pixels`, checked at 0.5x, 1.28x and 1.792x); `sparkle_burst` with boxes from
  about 200 to 600 px on a canvas about 750 px wide.
- **Backgrounds**: `fire_embers` and `ambient_dust` read best on dark backgrounds (on very
  light ones they become soft orange or golden dots); `snow_drift` relies on its cool blue
  edges on light backgrounds; `petal_breeze` and `neon_pixels` read on both.

A continuous preset starts empty when its composition starts (and again when a looping
DSL restarts): it takes a second or two to fill the canvas. Particles that appear over
the whole area (`ambient_dust`, `petal_breeze`, the far crystals of `snow_drift`, the pixel
squares of `neon_pixels`) fill it within about 1.5 s; particles that enter from an edge
take longer to reach the far side.
