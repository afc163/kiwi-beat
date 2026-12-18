# Planning the motion: the storyboard

Write the storyboard before the DSL. The amplitudes and cycle lengths of the DSL writing guide
(`ctx/system_prompt.md`, 动效节奏默认值) are the floor; this guide says how to arrange them in time
so the piece looks directed. When the user's words say otherwise ("gently", "keep still", "no fade",
a number, a shot list), the user wins.

## 1. Roles decide importance

| Role | Entrance | After the entrance |
|---|---|---|
| Background | none, or a `1.03 → 1.0` camera settle | still; never competes |
| Hero subject | first, with physical mass: drop, rise or pop, then a landing squash | breathes: float + tilt or breath, its own period |
| Headline / ribbon / offer badge | 0.15–0.25 s after the hero: pop or unfurl with a small rotational snap | still (or an ultra-subtle drift) so the copy reads |
| Supporting props | one by one, 0.10–0.15 s apart | small loop on a different phase |
| CTA button group | **last**, anchoring the conversion | punch-settle-hold heartbeat |
| Decoration, particles | scattered, offset in time | twinkle or drift; never the star |

One element is the star. If everything moves equally, nothing reads.

## 2. Pick a loop architecture and say which

Do not drop the craft just because the piece loops. A loop where every layer oscillates in place
from `t = 0` with the same `ease-in-out` sine and the same period reads as a screensaver, not a
campaign. Pick the architecture that matches the placement and user intent:

- **Pick Mode A (3-Act Reveal + Crisp Curtain Reset, `loop: true`)** for popups, splash screens,
  prize-draw reveals, and hero launches where a dramatic entrance is desired.
- **Pick Mode B (Seamless First-Frame = Last-Frame Loop, `loop: true`)** for ad-delivery feed
  banners, product cards, and always-on display placements — where frame `0.0 s` must already show
  the complete poster layout with the first frame matching the last frame (never blank at `t = 0`) —
  or whenever the user asks for seamless / first-and-last-frame-matching motion.
- **Pick Play Once (`loop: false`)** whenever the user asks for a one-shot animation, entrance,
  state transition, or reveal without looping: run Act 1 into a clean settle/hold, set
  `meta.loop: false`, and omit Act 3's curtain reset.
- **Scale intensity to the genre (non-marketing / luxury / UI fallback)**: for calm luxury/editorial
  showcases, icons, or informational UI cards rather than loud promo sales, dial down amplitudes
  (`4–8 px` travel, `1.02–1.04` gentle breath, restrained micro-glints) instead of forcing `1.09`
  promo punches.

### Mode A — Campaign Showpiece Loop (3-Act Reveal + Curtain Reset)

For popups, splash screens, prize-draw reveals, and hero launches where a dramatic entrance is
desired. Timings for a 4.0 s loop (scale them for another duration):

**Act 1 (0.00–1.10 s) — staggered tactile reveal**

| Time | Who | Motion |
|---|---|---|
| 0.00 | background | still, or scale `1.03 → 1.0` over 1.0 s (anchor at the centre) |
| 0.05–0.65 | hero | drop / rise / pop with `[0.16, 1, 0.3, 1]` or overshoot `[0.34, 1.56, 0.64, 1]`, then a bottom-anchored squash: scale `[1.06, 0.94, 1] → [0.98, 1.02, 1] → [1, 1, 1]` |
| 0.22–0.80 | headline / ribbon / starburst | scale `0.82 → 1.05 → 1.0` with rotation `±4° → 0°` |
| 0.38–0.95 | supporting props | the same kind of pop or slide, 0.10–0.15 s apart |
| 0.55–1.05 | CTA group | `translateY +24 px → 0` and scale `0.86 → 1.06 → 1.0` |

- Before its entrance a layer waits invisible: a hold segment at `opacity 0` from 0.0, then the fade
  in. Fade in over the first 0.10–0.20 s of the motion so the overshoot is seen fully opaque.
- When the hero's contact shadow is painted into the background, keep its vertical travel compact
  (a short drop of 6–10% of its height, or a pop) so it never floats away from its own shadow.

**Act 2 (1.05–3.55 s) — asymmetric living hold and heartbeat CTA**

- Headlines stay still. Copy that keeps moving is copy nobody reads; secondary offer badges stay still
  or keep to an ultra-subtle accent (`≤3°`, `≤3%`) so they never upstage the hero or CTA.
- **Call-and-response staggering (no clashes, no dead air)**: alternate hero hops/peaks with CTA
  heartbeats (for example CTA beats at `1.15 s` and `2.55 s`, hero peaks/hops at `1.95 s` and
  `3.25 s`) so the two strongest motions never collide on the same beat and never leave a `>0.5 s`
  dead-air freeze before Act 3.
- Couple a **secondary follow-through** to each breath: a vertical float with a tilt of ±1.5°–3°
  that lags it by a quarter cycle, a hop with a squash, a float with a 2–3% breath.
- **CTA heartbeat (punch-settle-hold)** instead of a continuous sine pulse, on the button group:

  | Segment | Duration | Scale | Easing |
  |---|---|---|---|
  | punch | 0.16 s | `1.0 → 1.09` | `[0.16, 1, 0.3, 1]` |
  | dip | 0.16 s | `1.09 → 0.98` | `[0.45, 0, 0.55, 1]` |
  | second pop | 0.18 s | `0.98 → 1.06` | `[0.16, 1, 0.3, 1]` |
  | settle | 0.22 s | `1.06 → 1.0` | `[0.45, 0, 0.55, 1]` |
  | hold | 0.45–0.65 s | `1.0` (dead still) | hold segment |

  Repeat 2–3 times in Act 2. The stillness between beats is what makes the beat visible.

**Act 3 (3.80–4.00 s) — crisp curtain reset (avoid X-ray ghosting)**

- Keep the curtain reset **crisp and brief (`0.15–0.22 s`, e.g. `3.82 → 4.00 s` with
  `[0.55, 0, 1, 0.45]` accelerating exit)** when opaque 3D subjects sit in front of ambient
  particles (`confetti`, `golden_rain`) or over a contact shadow painted into the background; the
  background stays opaque at `1.0`, so `4.0 s → 0.0 s` replays Act 1 cleanly.
- **Why not a slow `0.45 s` dissolve?** Lingering half-transparent over falling particles turns a
  solid 3D hero into an X-ray ghost and leaves its painted background shadow stranded on an empty
  pedestal. Keep foreground opacity at `1.0` until the final `0.15–0.22 s` snap (optionally paired
  with a slight `1.0 → 0.94` scale tuck), or choose **Mode B** when continuous grounded presence on
  a painted shadow matters more than replaying entrances.
- **Opacity is not inherited.** A `null` group does not fade its children: give every child inside
  the group the same opacity segments (hidden wait, fade in, hold, fade out) as the group itself.
- Motion values may jump only while a layer is invisible; land every visible property on the
  value Act 1 starts from or keep it unchanged through the curtain snap.

### Mode B — Seamless First-Frame = Last-Frame Loop

Pick **Mode B** for ad-delivery feed banners and always-on display placements (where frame `0.0 s`
must already show the complete poster layout with the first frame matching the last frame, never
blank at `t = 0`), or whenever the user asks for seamless, first-and-last-frame-matching, continuous,
or non-resetting motion ("no fade out", "always-on", "idle"). Every animated value ends where it
started; no entrances, no fade. Still forbidden: identical `t = 0` synchronous `ease-in-out` sine
wobbles on every layer. Require:

- **staggered phase offsets**: stagger the peaks of different layers by 0.25–0.5 s (start a layer
  mid-cycle, or rotate its keyframe list so its peak falls later);
- **coupled multi-property follow-through**: float + tilt, hop + squash, sway + breath, each pair
  on the same period but offset;
- **punch-and-hold CTA heartbeats**: about 0.45 s of action (punch, dip, settle) and 0.55 s of hold
  per 1.0 s beat, or the heartbeat table above if it divides the duration;
- periods that divide the duration (4.0 s: 2.0, 1.333, 1.0, 0.8 s) so the loop closes exactly.

Keep full-canvas atmosphere layers (vignettes, hazes, floor reflections) still at their position
with scale 1 in both modes.

## 3. Easing vocabulary

| Name | Value | Use for |
|---|---|---|
| Crisp luxury arrival | `[0.16, 1, 0.3, 1]` | one-way entrances and CTA punch launches only: fast launch, long silky settle (never use inside continuous back-and-forth float/sway loops, where it causes a twitch every half-cycle) |
| Tactile elastic overshoot | `[0.34, 1.56, 0.64, 1]` | pops and landings that overshoot and settle |
| Snappy launch / exit | `[0.55, 0, 1, 0.45]` | leaving, the start of a hop, a crisp `0.15–0.20 s` curtain snap |
| Smooth buoyant float | `[0.45, 0, 0.55, 1]` | continuous floats, tilts, breaths, settles (required for back-and-forth loops) |
| Linear | `[0, 0, 1, 1]` | continuous spin only |

## 4. Space

- Give every functional element its own area first (subject, title, price, button); then animate.
- Stable positions stay inside the canvas with a margin; entrances may start outside.
- The largest excursion of any loop must not hit the canvas edge or cover text.
- Positions from the request (`start_bbox` in `ctx/user_message.md`) are the rest layout: animate
  around them. Scale and squash about the visible object's foot or centre, not the layer box.

## 5. Template (Mode A, 4.0 s)

```
Duration 4 s, loops, Mode A (campaign showpiece, curtain reset).
Star: gift box. Secondary: ribbon headline. CTA: button group. Particles: confetti behind the box
(z 1.5), sparkle_burst in front (z 3.6) on the landing 0.45 s and the heartbeats.
0.00 background — still, settle 1.03 → 1.0 by 1.0
0.05 gift box — drops 60 px with [0.16,1,0.3,1], squash 1.06/0.94 → 0.98/1.02 → 1 by 0.65
0.25 ribbon + headline (group) — scale 0.82 → 1.05 → 1, rotation −4° → 0°, then still
0.45 stars ×2 — pop 0.12 s apart, then twinkle on 0.85 s / 1.1 s periods
0.60 button + label (group) — rises 24 px, scale 0.86 → 1.06 → 1
1.05–3.80 box floats 12 px + tilts ±2.2° (1.25 s, smooth [0.45,0,0.55,1], tilt lags a quarter cycle);
     button heartbeat punch 1.09, dip 0.98, pop 1.06, settle, hold 0.55 s (×2, staggered against hover peaks)
3.82 every foreground layer and every group child snaps out by 4.00 with [0.55,0,1,0.45]; background stays
Still: background, headline after its entrance. Not added: no new text or shapes.
```
