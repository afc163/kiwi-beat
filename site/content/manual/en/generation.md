# Generate and edit motion

## Agent Skill

[Install the skill and preview Neon Drive in one prompt](../getting-started/)

For manual setup, install the CLI and bridge, then copy or link the repository’s `skills/kiwi-beat` directory to one of the paths below. Your coding agent writes the DSL. The local CLI only prepares the context, validates the draft and exports the preview, so it needs no separate model key.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Use KiwiBeat to animate the layers in examples/particles/celebration-gift in a four-second loop. Squash the gift slightly on landing, let it bounce, drop confetti behind it and reveal the button last. Validate and export a preview.

[Image layers](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

To call your own OpenAI-compatible model from the CLI, set these environment variables in your shell. Supply the key only through the environment. This example turns text into a banner and writes the validated DSL to `out/banner/dsl.json`.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Swap an image and change the duration

Run the gift example in [Get started](../getting-started/) first. Both requests use `out/celebration-gift/final.json` as `base_dsl`.

`replacement_assets` swaps the `gift` image and `meta_overrides` sets the duration to 3 s. This request has no `edit_instruction`, so `prepare` reports `code_only: true`. Run `check` without `--input`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Adjust a single layer

`target_layers` limits the edit to `gift`. The example script follows `edit_instruction` and scales the larger image to fit the original space. `meta_overrides` sets the total duration to 5 s.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI reference](../cli/)
