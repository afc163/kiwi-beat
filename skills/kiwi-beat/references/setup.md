# Setup

Requirements: Python 3.9 or newer, Node.js 20.19 or newer.

When starting from `SKILL.md`, use a sparse checkout in a new directory. This fetches the
skill, CLI, bridge and Neon Drive example without the site, history or other examples.
If you already have these files, skip the Git steps. Use a Python virtual environment.

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
git sparse-checkout set skills/kiwi-beat kiwibeat bridge examples/neon-drive
python -m pip install -e .
npm --prefix bridge ci
```

Check: `kiwibeat --help` lists `split`, `prepare`, `check`, `convert`. After this the command can be
run from any directory: `pip install -e` keeps the package in the cloned folder, and the converter
scripts in its `bridge/` folder are found from there.

## Installing the skill

Copy or link this folder (`skills/kiwi-beat`) into your agent's skills folder:
`~/.claude/skills/kiwi-beat` (or `.claude/skills/kiwi-beat` inside a project) for Claude Code;
`.agents/skills/kiwi-beat` inside a project for Antigravity (`agy`) and Codex. For other agents,
put the folder where that agent loads skills from, or point the agent at
`skills/kiwi-beat/SKILL.md` and ask it to follow it. The skill is self-contained: once `kiwibeat` is
installed as above, the agent can be started in any project folder.

## No model key is needed

In the skill workflow the agent writes the DSL, so `prepare`, `check` and `convert` need no model
configuration.

## Optional: splitting a flat picture into layers

- **Without an API key**: if your agent has a built-in Nano Banana / image subagent (such as
  Antigravity's `image-generator`) or you exported full-canvas layers from Google AI Studio web UI,
  pass them to `kiwibeat split --image <picture> --from-layers <bg> <fg1> ... --out <job>/split`
  (details in `split.md`).
- **With a public API key**: `kiwibeat split` calls a public layer-decomposition API directly:

```
export KIWIBEAT_SPLITTER=ming          # or: gemini
export KIWIBEAT_SPLIT_API_KEY=...      # never write the key into a file
```

Providers, endpoints, self-hosting links and options: `split.md` (next to this file). The key is
read from the environment only; it is not stored or printed.

## Troubleshooting

| Message | Fix |
|---|---|
| `CONVERTER_NOT_AVAILABLE` | Install Node 20.19+ and run `npm install` in the repository's `bridge/` folder. The folder is looked for in `KIWIBEAT_BRIDGE_DIR`, then next to the installed package (`pip install -e .`), then in `./bridge` of the current directory; set `KIWIBEAT_BRIDGE_DIR` if none of these applies. |
| `SPLITTER_NOT_CONFIGURED` | Set `KIWIBEAT_SPLITTER` and `KIWIBEAT_SPLIT_API_KEY`, or provide separate layer images. |
| `IMAGE_RESOURCE_FAILED` | An image path or URL in the request cannot be read; check the path relative to the request file. |
| `bridge: {"checked": false}` in the `check` result | Node or the bridge packages are missing; the DSL was checked by the Python rules only. |
