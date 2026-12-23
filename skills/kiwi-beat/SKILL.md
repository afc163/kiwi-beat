---
name: kiwi-beat
description: Turn layer images, a flat reference image, a text description, or an existing KiwiBeat DSL into a marketing motion-graphics animation (Lottie and Galacean Effects) with a browser preview page. Use when the user asks to animate images or a poster, make a banner / popup / button animation, generate Lottie from pictures or text, or edit an animation made with KiwiBeat. You look at the images, plan the motion, write the animation DSL yourself, and the `kiwibeat` command line checks and converts it.
---

# KiwiBeat

You are the animator. The `kiwibeat` command line never calls a model in this workflow: it prepares
the inputs for you, checks what you write, and converts the result. Looking at the images, deciding
the motion and writing the DSL are **your** job.

```
(flat reference image) --split-->  layer images + request.json
request.json  --prepare-->  ctx/   (previews to look at, writing guide, this request's brief)
you: roles & text inventory  ->  storyboard  ->  raw.json
raw.json  --check-->  final.json   (fix and repeat on errors, at most 3 rounds)
final.json  --convert-->  preview/index.html + lottie.json + ge.json
```

## Before you start

- For installation, follow the [setup guide](references/setup.md) to fetch only the required files.
- For the **Neon Drive** quickstart, run the commands in
  [examples/neon-drive/README.md](../../examples/neon-drive/README.md) from the checkout root
  and share the preview path. The example script supplies the DSL for this run.
- The `kiwibeat` command works from any directory once it is installed (`references/setup.md`);
  you do not need to be inside the KiwiBeat repository. Check with `kiwibeat --help`; if the command
  is not on the path, use `python -m kiwibeat` with the Python it was installed into.
- Work in a new folder per job (anywhere; e.g. `work/<short-name>/`, or a folder the user names).
  Keep `request.json`, `ctx/`, `raw.json`, `final.json` and `preview/` together there. Never edit
  files inside `ctx/`. Commands accept absolute paths.
- Every command prints exactly one JSON object. `"ok": false` means it failed: read `error_message`
  (and `model_feedback` from `check`) and act on it. Do not continue past a failed step.

## Step 1 — Build the request

Decide which case you are in and write `request.json` (field reference: `references/request.md`).

| The user gave you | Do this |
|---|---|
| Several separate images (one per element) | `layer_urls`: the image paths **bottom to top**, plus `text` and `canvas_size`. Add `layer_positions` only if the user gave a layout. |
| One flat picture (a poster, a screenshot, a design) | Split it into layers first (`references/split.md`), after planning the motion and layering (below). **With a splitter key**: `kiwibeat split --image <picture> --out <job>/split --text "<what to animate>" --layers-description "<front-to-back layer plan>"` (add `--preset <id> ...` if particles are wanted). **Without a key**: if your environment provides a built-in Nano Banana / image subagent (such as Antigravity's `image-generator`), or the user exported full-canvas aligned layers from Google AI Studio web UI, separate the background plate and each movable foreground element onto full-canvas transparent PNGs and run `kiwibeat split --image <picture> --from-layers <bg> <fg1> ... --out <job>/split --text "<what to animate>"`. Either way writes `<job>/split/request.json`; use that file as the request. If neither path is available, tell the user; you may still animate the whole picture as a single layer, and say so. |
| Only a description | `text` (and `canvas_size`). You will draw simple shapes as inline SVG and write text layers. |
| An existing KiwiBeat DSL and a change that touches **a few named layers**, swaps an image, or changes the total duration / frame rate | A **targeted edit** — prefer it whenever the change is local: `base_dsl`, `target_layers` (ids or names of the layers that may change), optionally `replacement_assets` (`{layer id: new image}`), `meta_overrides` (`{"duration": 5}`) and `edit_instruction`. Everything outside the targets is locked and cannot drift. |
| An existing KiwiBeat DSL and a change to the whole piece (restyle the pacing of everything, reorder the entrances) | A **whole-DSL edit**: `edit_instruction` and `base_dsl` only (no `canvas_size`, no `text`). |
| A request for confetti, sparkles, bubbles, falling coins, embers, drifting dust, snow, petals, neon pixels and the like | Add `particle_effects` with built-in presets to a `layer_urls` request (`particle_effects` requires at least one image in `layer_urls` and `canvas_size`; if the user gave only text, generate or draw at least a background/hero PNG for `layer_urls` first): see `references/particles.md`. |

Use paths relative to `request.json`. Copy the user's wording into `text` unchanged; your own plan
does not go into the request.

**Plan motion & layering before splitting.** Before `kiwibeat split`, look at the flat picture and
decide which 4–7 planes need independent motion (hero, CTA button, badge or ribbon, a floating
prop), which move as a group (a label with its button, a number with its badge: text glyphs on
their own layer in front of a text-free plate), and which stay merged into the background. Pass that
as a structured front-to-back `--layers-description` (`Decompose this image into N layers ...
Layer 1: <front-most text> ... Layer N: <clean full-bleed background>`); the format, the rules and
how to generate a split-friendly poster are in `references/split.md`.

## Step 2 — Prepare, look, and take inventory

```
kiwibeat prepare --request <job>/request.json --out <job>/ctx
```

For a `"code_only": true` result (see step 3) there is nothing to read or inventory: skip to the
`check` command given there. Otherwise read, in this order:

1. `ctx/system_prompt.md` — the DSL writing guide (in Chinese, long). It is the rulebook for the DSL
   you will write: structure, coordinates, text, easing, pacing defaults, worked examples. Read all
   of it. (For an edit this file is short and only lists what must not change; the structure rules
   you need are in `references/dsl-checklist.md`.)
2. `ctx/user_message.md` — this request: canvas, the layer list with each image's exact URL, size,
   position and stacking order, and the requirements that `check` will enforce.
3. `ctx/context.json` — for every layer, `preview_image_path` (relative to `ctx/`). **Open every
   preview image and look at it.** Previews of transparent images sit on a solid backdrop
   (`preview_note` says so); the backdrop is not part of the image. A fully opaque image has no
   separate preview: its `preview_image_path` is the copy under `images/`. Do not guess what a layer
   shows from its file name.

Before planning anything, write down for the user a short **layer inventory**:

- for each layer `[index]`: what it shows, its visual role — background / main subject / headline /
  body text / button or call to action / badge or price / decoration — and whether it should move;
- every piece of text that is already painted **inside** an image (so you never add it again as a
  text layer), and every text the request asks you to add;
- anything unclear (an image that looks cropped, two layers that look identical, text you cannot read).

## Step 3 — Plan the motion (storyboard)

Before writing an edit request, list the base DSL's layers (`id`, `name`, `type`, nested `children`)
so you target the right ones. `target_layers` takes ids or exact names; `prepare` records how each
was resolved in `ctx/context.json` → `edit.target_resolution` — check it. (`"layers"` in `prepare`'s
printed result counts image rows, not DSL layers.)

For a targeted edit made only of image swaps and `meta_overrides` (no `edit_instruction`), `prepare`
prints `"code_only": true`: there is nothing to write. Run
`kiwibeat check --context <job>/ctx --output <job>/final.json` **without `--input`**, then convert.
**Do not use this shortcut when the new image's pixel size differs much from the old layer** (either
side by more than about 25% — typically a high-resolution product render replacing a layer cut out
of a poster): the swap gives the layer the new pixel size and leaves `scale` alone, so the new image
would be drawn far too large. Add an `edit_instruction` and write the answer with the size rule in
step 4.

For an **edit**, skip the storyboard: list the changes you will make (layer, property, old → new)
and how you read anything ambiguous ("twice as fast" → same distance in half the time, or double
the angle in the same time: say which), and go straight on to step 4 in the same turn without
pausing for confirmation.

If the user gave a detailed shot-by-shot description, follow it and only fill the gaps. Otherwise
**you must plan before writing any DSL**: produce a short storyboard, show it to the user, and go
straight on to step 4 in the same turn without pausing for confirmation (do not end your turn after
printing the inventory or plan). A storyboard is what makes the result look
directed instead of everything wobbling at once. How to build one, with the pacing numbers to use:
`references/storyboard.md`. Pick one of its two loop architectures: **Mode A — Campaign Showpiece
Loop** (3-act staggered reveal, living hold with a heartbeat CTA, curtain reset) for popups, splash
screens, prize-draw reveals and hero launches where a dramatic entrance is desired; or **Mode B —
Seamless Ambient Loop** (first frame = last frame, complete layout already visible at `t = 0`, still
with staggered phases, multi-property follow-through and punch-and-hold CTA heartbeats rather than
synchronous sine wobbles) for ad-delivery feed banners, always-on display placements, or whenever
the user asks for seamless / first-and-last-frame-matching motion. It must state:

- total duration, whether the animation loops, and which loop architecture (Mode A or Mode B);
- the hierarchy: one main subject, then secondary elements, then decoration;
- an entrance order with start times (background first or already there → main subject → headline
  → supporting elements → button last), each with its motion and direction (or rest-state staggered
  phases for Mode B);
- what keeps moving after the entrances (the "breathing" of the loop): which elements, how strongly,
  with what period and phase offset — headlines stay still, the call to action gets a punch-settle-hold
  heartbeat (not a continuous sine pulse), the background the weakest motion or none;
- particles, if any: their depth (whole-canvas ambient presets behind the hero, `sparkle_burst` in
  front) and the beats `sparkle_burst` fires on (`references/particles.md`);
- how the loop closes: every animated value ends where it started, or the foreground fades out and
  the entrances replay (fade every child of a group too: opacity is not inherited);
- what stays completely still, because the user said so or because moving it would hurt legibility.

Keep to what the user asked. Do not invent new elements, texts or decorations that were not
requested, and do not move something the user asked to keep still. Detail that belongs to a
requested element is fine (a drawn badge that must visibly spin needs something asymmetric on it).

## Step 4 — Write the DSL, check, convert

Write the DSL to `<job>/raw.json` as one JSON object, following `ctx/system_prompt.md` and your
storyboard. For an edit, copy `ctx/base_dsl.json` to `raw.json` and change only what the instruction
asks (do not start from the other job's `final.json`: `check` writes text layers in a different,
nested shape there, and `base_dsl.json` is that DSL turned back into the shape you write). In a
targeted edit, `ctx/context.json` → `edit` tells you exactly what is yours to change: `target_ids`,
the fields of a target layer you may edit (`editable.target_fields`), the locked layers, and for
each replaced image its new size and anchor (`replacements[].result` — applied by `check`, do not
apply it yourself). **For a layer whose image is replaced, leave `width`, `height` and `anchor`
exactly as they are in `base_dsl.json`**: `check` rescales all three to the new image (the anchor
keeps its relative place, e.g. bottom-centre stays bottom-centre). Changing only some of them makes
the anchor land in the wrong place, and `check` will not notice. Animate the layer as if it still had
its old box; look at the preview afterwards, because a differently shaped image may now touch its
neighbours.

What `check` does on a swap, exactly: `width` and `height` become the new image's pixel size, and
`anchor` is multiplied by (new_w / old_w, new_h / old_h). **`scale` is not touched.** So when the new
image's size differs from the old layer's (`edit.replacements[]` gives `old_size` and `new_size`):
- keep `width`, `height` and `anchor` in the **old** size's coordinates. If the base anchor is the
  top-left `[0, 0, 0]`, you may move it — still in old coordinates — to the bottom centre
  `[old_w/2, old_h, 0]` (an object standing on a surface) or the centre `[old_w/2, old_h/2, 0]`,
  adding the same offset to every `position` value; `check` turns it into the new image's bottom
  centre / centre;
- multiply **every** `scale` value of that layer (the static value, or each keyframe's `start` and
  `end`, x and y) by `fit = min(old_w / new_w, old_h / new_h)`. Example: a 721×731 render replacing
  a 377×392 layer gives fit = min(0.523, 0.536) = 0.523; a pulse 1 → 1.08 → 1 becomes
  0.523 → 0.565 → 0.523. The new image then occupies the old layer's place — same foot or centre,
  no larger than before.

`base_dsl.json` already carries a `meta_overrides` duration: every keyframe in it has
been retimed (`edit.meta_overrides.retime_factor`), so write new motion against those times.
Anything you change outside the targets is silently put back to the base. To confirm, compare
`final.json` with `base_dsl.json` layer by layer (text layers: `final.json` nests `content`, `font`,
`size`, `color`, `align` under `text`; compare them after flattening).
The rules people break most often are collected in `references/dsl-checklist.md`; go through it
before the first check.

```
kiwibeat check --context <job>/ctx --input <job>/raw.json --output <job>/final.json
```

- `"ok": true` → go on to convert. Report any `warnings` to the user in plain words
  (`references/dsl-checklist.md` explains the common ones). `check` may adjust what you wrote
  (for example it separates layers that share the same z); `final.json` is the result to use.
- `"ok": false` → `model_feedback` (Chinese) says exactly what is wrong and usually how to fix it.
  Fix `raw.json` — the whole file must stay valid, do not patch `final.json` — and run `check` again.
- A failure with `"soft": true` is a judgement call the tool lets you overrule (most often two
  images overlapping heavily). If the overlap is what you intend — a glow or light layer behind the
  subject — rerun the same file with `--final` right away and report the warning; otherwise fix the
  layout.
- At most **3 rounds**. On the third round add `--final`: remaining soft problems (`"soft": true`,
  e.g. a crowded layout, a particle value outside its allowed range) are then accepted with a
  warning or clamped into range. If the third round still fails,
  stop, show the user the error, and do not present a result.

```
kiwibeat convert --input <job>/final.json --out <job>/preview --context <job>/ctx
```

This writes `preview/index.html` (open it by double-click; it plays both the Lottie and the Galacean
Effects output), `preview/lottie.json`, `preview/ge.json`, `preview/vendor/` (the player scripts the
page needs) and, when the animation uses image files, `preview/assets/` with the images referenced
by relative path. When the animation has particle layers, the page opens on the Galacean Effects
renderer: particles exist only there (the Lottie file simply has no particle layers, and the page
says so) — tell the user. `"skipped": {"ge": ...}` in the result means no particle source was found;
`references/particles.md` says how to supply one. If `convert` reports `CONVERTER_NOT_AVAILABLE`, Node or the bridge
packages are missing: see `references/setup.md`. `--out` must be a new or empty folder, or a preview
folder `convert` wrote before (it carries a `.kiwibeat-preview` marker); any other non-empty folder
is refused with `INVALID_REQUEST` — choose another folder, never delete the user's files to make room.

## What to tell the user at the end

- where the preview page and the Lottie / GE files are;
- the storyboard you followed, in two or three lines;
- every warning from `check` and `convert`, and anything you could not do as asked;
- that the preview's fonts depend on the fonts installed on the viewing machine, if the animation
  has text layers.

Do not say the animation "looks good": you have not watched it. Say what you built and where it is.
If you can open pages or take screenshots in your environment, check a few moments (start, after
the entrances, mid-loop) before reporting: `index.html?t=1.5` opens the page paused at 1.5 s, and
`&renderer=ge` (or `lottie`) picks the renderer. The page works straight from disk (`file://`).
The Galacean Effects renderer needs WebGL: in headless Chrome pass
`--use-angle=swiftshader --enable-unsafe-swiftshader`, and wait until `window.__kiwibeat.ready` is
true (`window.__kiwibeat.error` holds the message if the renderer failed). A command that works:
`chrome --headless=new --use-angle=swiftshader --enable-unsafe-swiftshader --hide-scrollbars
--window-size=1200,900 --virtual-time-budget=5000 --screenshot=<out.png>
"file://<job>/preview/index.html?t=1.5&renderer=ge"` (the budget only gives the page time to load;
the frame shown is the one `t` asks for, `t=0` included). If you cannot take screenshots, say so.
