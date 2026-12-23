<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./site/public/brand-mark-dark.svg">
    <img src="./site/public/brand-mark.svg" width="40" height="40" align="top" alt="">
  </picture>
  KiwiBeat
</h1>

English | [简体中文](./README-zh_CN.md)

KiwiBeat is an AI motion-graphics agent (Python CLI and Agent Skill) for generating, validating, and editing
structured animation data. It combines natural language with user-supplied layer images or single static images (via
automatic layer splitting) to author editable animation DSL, binds Galacean Effects particle presets, and converts the
result through [Design Bridge](https://github.com/galacean/design-bridge) into Lottie and Galacean Effects JSONScene.

## Your first animation in one prompt

Paste this into Codex, Claude Code or any coding agent that can go online and run local commands. No artwork or extra API key needed.

```text
Clone https://github.com/galacean/kiwi-beat, install the kiwi-beat skill, CLI and bridge,
then run examples/neon-drive to animate a pixel-art sports car racing through a neon city
in a four-second loop, validate it,
open the preview and give me the file path.
```

If the preview doesn’t open, use the path from your agent to open `preview/index.html` in a browser.

<p align="center">
  <a href="./examples/neon-drive"><img src="./site/content/manual/zh-CN/getting-started/neon-drive.webp" alt="A red pixel-art sports car trails blue flames as it races past the city at sunset" width="720"></a>
</p>

## Contents

- [Install](#install)
- [Usage](#usage)
- [Usage by asset availability](#usage-by-asset-availability)
- [Commands and components](#commands-and-components)
- [Compatibility](#compatibility)
- [Examples and documentation](#examples-and-documentation)
- [Related projects and acknowledgements](#related-projects-and-acknowledgements)
- [Contributing](#contributing)
- [License](#license)

## Install

Requirements: Python 3.9+, Node.js 20.19+.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
pip install -e .            # run `python -m pip install -U pip` first if an older pip fails
npm --prefix bridge ci      # installs Design Bridge converters and preview players
```

With GNU Make, `make install` runs both installation steps from the repository root.
The CLI and bridge do not require pnpm or the documentation site.

For non-editable installs (`pip install .`) run outside the repository root, point
`KIWIBEAT_BRIDGE_DIR=/path/to/kiwi-beat/bridge` at the `bridge` folder.

## Usage

### 1. Use as an Agent Skill (recommended, no extra model key)

Copy or symlink [`skills/kiwi-beat`](./skills/kiwi-beat) into your coding agent's skills directory
(`~/.claude/skills/kiwi-beat` for Claude Code, `.agents/skills/kiwi-beat` for Codex or Antigravity), then describe what
you want in plain language.

### 2. Use with your own model (CLI)

```bash
export KIWIBEAT_LLM_BASE_URL=https://your-endpoint.example/v1  # OpenAI-compatible API endpoint
export KIWIBEAT_LLM_API_KEY=...                                # Model API key
export KIWIBEAT_MODEL=your-model-name                          # Model name for DSL generation

kiwibeat generate --request examples/particles/celebration-gift/request.json --out out/gift # Generate & validate DSL
kiwibeat convert  --input out/gift/dsl.json --out out/gift/preview                          # Export Lottie, GE & preview
```

See `kiwibeat/config.py` for optional environment variables (`KIWIBEAT_VISION_MODEL`, `KIWIBEAT_FALLBACK_MODELS`,
`KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY`). Keys are read from environment variables only and redacted from logs.

## Usage by asset availability

### With split layer images

Pass your background and transparent foreground PNGs directly, optionally attaching built-in particle presets or applying targeted edits to an existing animation.

| Promotional Banner (Staggered Entrance + Heartbeat Recoil) | Check-in Reward Popup (Layers + `sparkle_burst`) |
| :---: | :---: |
| <img src="./docs/assets/showcase-layers-banner.gif" alt="Horizontal layered banner animation" height="228"> | <img src="./docs/assets/showcase-layers-popup.gif" alt="Vertical check-in reward popup animation" height="228"> |

```text
Animate bg.png, heart.png, play_badge.png, ticket.png, copy_left.png, copy_right.png, and cta.png into a 4s banner:
pop the 3D heart in with squash-and-stretch, slingshot the play badge and 11.11 ticket in from opposite sides, then pump the heart in double-beats that recoil both badges outward.
```

```text
Animate the check-in popup layers into a 4s reward reveal with sparkle_burst bursting from the open gift box and four floating gold coins.
```

### With a single image

Whether you have a poster, product banner, illustration, or any single static image, run `kiwibeat split` first to decompose it into a clean background and movable transparent foreground layers, then animate. Two splitter families are supported (see the **[Split Calling & Setup Guide](./skills/kiwi-beat/references/split.md)**, or ask your AI coding agent to read the guide and configure it for you):

- **Ming (`ming-image-0.1-design-layer`)**
  - Ant Digital MaaS (China cloud API): [Model Service Page](https://maas.antdigital.com/models/modelservice-1788923727244001352) (`https://maas-api.antdigital.com/v1`)
  - Novita AI (Global cloud API): [Novita AI Integration Guide](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/) (`https://api.novita.ai/openai/v1/images/edits`)
  - Open-source repository & self-hosting: [inclusionAI/Ming-Image](https://github.com/inclusionAI/Ming-Image) · [Hugging Face Weights](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer)
- **Nano Banana**
  - Key-free host decomposition: separate background and foreground planes via a built-in Nano Banana subagent (e.g. Antigravity) or export aligned layers from [Google AI Studio](https://aistudio.google.com/), then assemble locally with `kiwibeat split --from-layers`
  - Cloud API: Gemini Interactions layer decomposition endpoint (`KIWIBEAT_SPLITTER=gemini`)

<p align="center">
  <img src="./docs/assets/showcase-single-split.gif" alt="Single image split into 7 transparent layers and animated with independent lightning and pouch motion" width="860">
</p>

```text
Split poster.png into a clean background and independent foreground layers (separating the 3D red packet and yellow lightning bolt),
then build a 4s seamless hover where the red packet floats smoothly, the lightning bolt zaps on its own beat, and sparkle_burst fires behind the packet.
```

### Without existing image assets

For 3D or rich visual scenes, chain an upstream image-generation model or skill (such as Nano Banana, [`Ming-Image-Design`](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design), or FLUX) in a **Generate Image → Split Layers → Attach Particles & Animate** pipeline; for lightweight badges or UI cards, generate vector shapes and text directly from natural language.

| Step 1: Upstream AI-Generated Single Image | Steps 2–3: Auto Layer Split + `golden_rain` / `sparkle_burst` Motion |
| :---: | :---: |
| <img src="./docs/assets/showcase-gen-mascot.jpg" alt="AI-generated 3D star mascot daily bonus poster" height="240"> | <img src="./docs/assets/showcase-gen-mascot.gif" alt="Split and animated game bonus reveal with golden rain and sparkles" height="240"> |

```text
First generate a 3D cute star mascot holding a diamond on a cloud with a 'DAILY BONUS' ribbon and 'CLAIM +100' button;
then split it into independent layers and animate a 4s reward reveal with golden_rain and sparkle_burst particles.
```

## Commands and components

| Command / Component | Purpose | Documentation |
| --- | --- | --- |
| `kiwibeat split` | Split a flat image into transparent layers and write `request.json` (API or `--from-layers`; ask your AI agent to configure it via the guide) | [Calling guide](./skills/kiwi-beat/references/split.md) · [Example](./examples/split/README.md) |
| `kiwibeat prepare` | Measure layer assets, build inspection previews, and write the DSL guide and request context | [request.md](./skills/kiwi-beat/references/request.md) |
| `kiwibeat enrich` | Generate one-line visual summaries per layer with a vision model | [SKILL.md](./skills/kiwi-beat/SKILL.md) |
| `kiwibeat check` | Validate and auto-repair DSL geometry, timing, layer order, particle contracts, and Design Bridge schema | [dsl-checklist.md](./skills/kiwi-beat/references/dsl-checklist.md) |
| `kiwibeat generate` | Run the end-to-end prompt, generation, validation, and self-repair loop with your model | [error-codes.md](./docs/error-codes.md) |
| `kiwibeat convert` | Convert validated DSL into Lottie, Galacean Effects JSONScene, and a standalone browser preview | [particles.md](./skills/kiwi-beat/references/particles.md) |
| `kiwibeat presets` | Inspect, scaffold requests for, or export the nine built-in 2.5D particle presets (`bubbles`, `confetti`, `sparkle_burst`, `golden_rain`, `fire_embers`, `ambient_dust`, `snow_drift`, `petal_breeze`, `neon_pixels`) | [presets/README.md](./kiwibeat/presets/README.md) |
| [`skills/kiwi-beat`](./skills/kiwi-beat/SKILL.md) | Agent Skill for four-stage planning, layer splitting, choreography, and targeted editing | [SKILL.md](./skills/kiwi-beat/SKILL.md) |
| [`bridge/`](./bridge/package.json) | Node.js conversion and validation bridge powered by `@galacean/dsl-ir`, `@galacean/lottie-ir`, and `@galacean/ge-ir` | [How DSL validation and export work][design-bridge-guide] |

[design-bridge-guide]: https://galacean.github.io/design-bridge/en/manual/kiwi-beat/

## Compatibility

| Component | Runtime and entry-point notes |
| --- | --- |
| `kiwibeat` (Python CLI & core) | Python 3.9+; installable via `pip` (`setuptools >= 77`) with `kiwibeat` and `python -m kiwibeat` entry points |
| `bridge/` (Node bridge for Design Bridge) | Node.js 20.19+; ESM scripts wrapping `@galacean/dsl-ir`, `@galacean/lottie-ir`, `@galacean/ge-ir`, and `@galacean/animation-ir` |
| `kiwibeat split` | Supports `ming` ([Ant Digital MaaS](https://maas.antdigital.com/models/modelservice-1788923727244001352), [Novita AI](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/), self-hosted [`Ming-Image`](https://github.com/inclusionAI/Ming-Image)), `gemini`, and key-free `--from-layers`; see [calling guide](./skills/kiwi-beat/references/split.md) |
| Particle presets & GE playback | Particle layers render in Galacean Effects (WebGL); Lottie output plays all standard image, vector, and text layers |

See the reference guides under [`skills/kiwi-beat/references/`](./skills/kiwi-beat/references) for request schemas,
particle preset bounds, and format-specific behavior.

## Examples and documentation

- The [motion DSL specification](./site/content/manual/en/motion-dsl.md) defines layers, timing, assets and particles. Validate the document structure with the [JSON Schema](./site/public/schemas/motion-dsl.schema.json), then use `kiwibeat check` to verify hierarchy, continuity and asset references.
- The [motion DSL example](./examples/motion-dsl/title.json) describes a two-second loop with one text layer. Compare it with the [request](./examples/motion-dsl/request.json), edit the keyframes, then run `check` and `convert` to validate and export.
- The [examples directory](./examples) contains runnable workflows for single-image layer splitting, 2.5D particle posters, targeted layer editing, and text-only generation.
- The [Skill & reference manuals](./skills/kiwi-beat/SKILL.md) and [error code reference](./docs/error-codes.md) cover splitter configuration, motion choreography, and CLI diagnostics.
- Report bugs and request features in [GitHub Issues](https://github.com/galacean/kiwi-beat/issues).

## Related projects and acknowledgements

KiwiBeat builds on the following sibling open-source projects — special thanks to their teams:

- **[Design Bridge](https://github.com/galacean/design-bridge)** — Powers KiwiBeat's schema validation, particle binding, and cross-format compilation. Thanks to the Design Bridge and [Galacean Effects](https://github.com/galacean/effects-runtime) teams for the unified Animation IR toolchain targeting both Lottie and Galacean Effects.
- **[Ming-Image](https://github.com/inclusionAI/Ming-Image)** — Thanks to the inclusionAI team for open-sourcing the `Ming-Image-Design` visual generation and `Ming-Image-Design-Layer` RGBA decomposition models that power KiwiBeat's single-image splitting and image-to-motion workflows.

## Contributing

From the repository root, activate a Python virtual environment and run the core and bridge tests with GNU Make.

```bash
make install-dev
make test
```

Contributions are welcome through [GitHub pull requests](https://github.com/galacean/kiwi-beat/pulls). Include the
affected module, validation commands, compatibility impact, and fixture or asset licensing details when applicable.

## License

[MIT](./LICENSE) © 2026-present Ant Group Co., Ltd. Third-party notices: [NOTICE](./NOTICE).
