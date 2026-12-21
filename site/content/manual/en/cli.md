# CLI reference

| Command | Purpose | Main arguments | Output |
| --- | --- | --- | --- |
| `kiwibeat split` | Split a flat image or crop layers and write a request | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Measure layers and save the context and prompts | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Add layer summaries with a vision model | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Generate and validate DSL with model retries | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Check DSL structure, geometry, stacking and particles | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Export JSON files and a standalone preview | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | List or export built-in particle presets | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` saves intermediate files. On the last attempt, `check --final` can turn some validation errors into warnings. Review `warnings`.

`check` and `generate` accept `--no-bridge` to skip Design Bridge validation. Use `convert --formats ge` for Galacean Effects alone or `--no-preview` to omit the HTML page.

[Image layers](../layers/) · [Generate and edit motion](../generation/)

## Layer summaries

After `prepare`, optionally run `kiwibeat enrich --context out/celebration-gift/ctx`. It sends layer images to a vision model and updates the context and prompts in place. Check `summaries` and `failed` for the count and failed indices.

## Particle presets

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

Built-in presets: `ambient_dust`, `bubbles`, `confetti`, `fire_embers`, `golden_rain`, `neon_pixels`, `petal_breeze`, `snow_drift` and `sparkle_burst`. All but `sparkle_burst`, a local burst, cover the whole canvas.

`show` displays settings. `request` creates a template. Add at least one image to `layer_urls` before running `prepare`. `export` copies the scene and textures for editing.

## Environment variables

| Purpose | Variable | Fallback |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Layer summaries | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Layer summaries | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Layer summaries | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Image splitting (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Image splitting | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Purpose | Variable |
| --- | --- |
| Fallback models | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Model requests (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Model requests · Defaults | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Time limits (seconds) · Defaults | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Results and exit codes

Commands print JSON to stdout. Exit codes are `0` for success, `1` for failure and `2` for invalid CLI usage.

Read `error_message` first. If present, `bridge.errors` lists layer IDs and field paths. `model_feedback` contains Chinese instructions for the model’s next attempt. In scripts, use `error_code`, `error_stage` and `retryable` when available.

These excerpts show how `check` handles the original `title.json` and a copy with the last segment ending at 3 s.

```json
{"ok": true, "pipeline": "text_only", "warnings": [], "bridge": {"checked": true, "warnings": []}}
```

```json
{
  "ok": false,
  "error_code": "MODEL_RESULT_INVALID",
  "error_stage": "result_validation",
  "retryable": true,
  "error_message": "layer title position.animation[1].t=[1, 3] is outside [0,2]",
  "model_feedback": "图层 title 的 position.animation[1].t=[1, 3] 超出 [0,2]"
}
```

## Troubleshooting

| `error_code` | What to check |
| --- | --- |
| `INVALID_REQUEST` | Check request fields, layer IDs and output paths. |
| `IMAGE_RESOURCE_FAILED` | Check local paths relative to `request.json` and verify that remote URLs are reachable. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Verify the endpoint, key and model name. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Wait before retrying. Check `retryable`. |
| `MODEL_RESULT_INVALID` | Fix the reported layer or time range in the draft and run `check` again. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

If the result includes `bridge.checked == false`, Design Bridge validation was skipped. Check Node.js and the dependencies in `bridge/`. Set `KIWIBEAT_BRIDGE_DIR` to its absolute path if the CLI cannot find it.

### Galacean Effects

`convert` looks for `context.json` next to the input DSL. If you used `prepare` and saved the DSL elsewhere, pass the original context folder with `--context`.

`particles.bound` lists matches and `particles.unbound` lists layers without a source.

Only Galacean Effects renders particles. If any layer lacks a source, the converter skips GE export and explains why in `skipped.ge`. Use `--particle-source` for a custom scene.

The gift example binds four particle layers. Here is the first entry from `convert`.

```json
{
  "ok": true,
  "skipped": {},
  "particles": {
    "bound": [{
      "layer": "kb_confetti_ribbons",
      "source": "preset confetti",
      "origin": "context",
      "ge_item": "kb-confetti-item-ribbons"
    }],
    "unbound": []
  }
}
```

[error-codes.md](https://github.com/galacean/kiwi-beat/blob/main/docs/error-codes.md) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md)
