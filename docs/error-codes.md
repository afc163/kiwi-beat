# Error codes and warnings

Every failed request carries a stable `error_code`; every successful one may carry
`warnings`. Both are part of the public contract: codes are only ever added, never
renamed or reused. Messages (`error_message`, a warning's `message`) are English,
meant for people and logs, and their wording may change: branch on the codes and the
structured fields, never on message text.

The code list lives in `kiwibeat/core/error_codes.py` (`CODES`) and the warnings in
`kiwibeat/core/response_warnings.py`; `tests/test_error_codes_doc.py` checks that this
page lists all of them with the same stage, retry flag and hint.

## Failure fields

`kiwibeat.core.error_codes.describe_failure(exc)` turns any exception the run raises into:

| Field | Meaning |
|---|---|
| `error_code` | Stable code from the table below. Decided by the exception's type and structured attributes (`http_status`, `particle_contract`, `truncated`, `missing_count`, `content_filter`, `config_invalid`, `not_configured`, `stage`), never by its message |
| `error_stage` / `error_stage_name` | Where the request failed: the stage key and its English name (table below) |
| `retryable` | Whether sending the same request again can succeed |
| `user_hint` | Suggested text for end users; callers may replace it |
| `error_detail` | Structured data of some codes; absent otherwise |

`kiwibeat generate` prints `{"ok": false, "error_code", "error_stage", "retryable",
"error_message"[, "error_detail", "bridge"]}` (exit 1). `error_message` is the exception's own
message. `kiwibeat check` adds `model_feedback`: the diagnostic a retry inside `generate`
would send the model (the model-facing text is Chinese, like the prompts).

Both `generate` and `check` validate the final DSL with design-bridge when Node and the bridge's
npm packages are installed (`--no-bridge` skips it). Its errors fail the command with
`MODEL_RESULT_INVALID` and `"bridge": {"checked": true, "warnings", "errors"}` (each issue
`{"code", "path", "layer_id", "message"}`); `generate` does not send them back to the model.
On success `bridge` is `{"checked": true, "warnings"}`, or `{"checked": false, "reason"}` when
the validation did not run.

## Stages

| `error_stage` | `error_stage_name` | What runs there | Pipeline stages |
|---|---|---|---|
| `request` | Request | request fields are missing or invalid | `request_setup`, `resolve_base`, `resolve_targets` |
| `model_gateway` | Model endpoint | calling the model endpoint (rate limit, availability, credentials) | `initialize_llm` |
| `splitter` | Reference image splitter | splitting a reference image into layers | `split_reference_image`, `resolve_reference_canvas` |
| `layer_understanding` | Layer understanding | describing each input layer image | `enrich_layers` |
| `animation_model` | Animation model | the animation model call and parsing its answer | `llm_generate` |
| `result_validation` | Result validation | checking and repairing the DSL the model wrote | `validate_dsl`, `validate_particle_dsl`, `postprocess_dsl` |
| `format_conversion` | Format conversion | DSL to Lottie / GE | `dsl_to_lottie`, `write_output_artifacts` |
| `image_resources` | Image reading and upload | reading input images, storing embedded ones | `image_resources` |
| `internal` | Internal | anything not classified | - |
| `configuration` | Configuration | the package configuration (environment variables) | - |

A failure outside the listed pipeline stages takes the code's default stage.

## Codes

| `error_code` | Default `error_stage` | `retryable` | Meaning and what the caller should do | `user_hint` |
|---|---|---|---|---|
| `INVALID_REQUEST` | `request` | no | A request field is missing or invalid, or an edit request cannot be used (no base DSL, an oversized or malformed one, an unusable inline SVG in it). Fix the request: sent again unchanged it fails the same way. | The request is invalid; check its fields and send it again. |
| `PARTICLE_SOURCE_UNSUPPORTED` | `request` | no | A particle source's `startLifetime` or `rateOverTime` uses a valid GE value type the particle contract cannot rescale (tag 5 LINE, 6 CURVE, 21 BEZIER_CURVE). Use a source whose values are constant (`[0, v]`) or a random range (`[4, [min, max]]`). | A particle source uses a GE value type that is not supported yet; use another particle source. |
| `MODEL_RATE_LIMITED` | `model_gateway` | yes | The model endpoint answered HTTP 429 (the error's `http_status`). Retry later, with a backoff. | The model endpoint is rate limited; try again later. |
| `MODEL_GATEWAY_UNAVAILABLE` | `model_gateway` | yes | The model endpoint failed with another HTTP error (5xx included), a timeout or a dropped connection. Retry later. | The model endpoint is temporarily unavailable; try again later. |
| `MODEL_GATEWAY_AUTH` | `model_gateway` | no | The model endpoint answered 401 or 403. Fix the configured API key or endpoint; a retry does not help. | The model endpoint rejected the credentials; this is a configuration problem: check the API key or contact the service operator. |
| `MODEL_OUTPUT_TRUNCATED` | `animation_model` | yes | The model's answer was cut off before the JSON closed. Retry the request unchanged; do not remove layers to make it fit. | The model output was too long and got cut off; retry the request unchanged, without removing layers. |
| `GENERATION_TIMEOUT` | `animation_model` | yes | The request's time budget ran out: too little time was left for another model call, or a call passed the deadline (a partial answer is never used). `error_detail.budget_seconds` is the budget; `KIWIBEAT_REQUEST_BUDGET_SECONDS` (600 by default, of which `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS`, 60, is kept for post-processing) sets it. Retry later, or allow a longer budget for requests with many layers. | Generation ran past the time limit; try again later. With many layers, allow a longer call timeout. |
| `MODEL_OUTPUT_INVALID` | `animation_model` | yes | The model's answer was complete but not a valid JSON object. Retry. | The model output was not valid JSON; try again. |
| `MODEL_CONTENT_FILTERED` | `animation_model` | no | The model provider's content filter blocked the answer. Change the request text or images; the same request is blocked again. | The model provider's content filter blocked the answer; change the request text or images. |
| `MODEL_DROPPED_LAYERS` | `result_validation` | yes | The model's last answer left out input layers; `error_detail` has `input_layers` and `missing_layers`. The retries inside the run already tell the model which layer indices (and which `text_layers` ids) it dropped. Retry the request unchanged. | The model left out some of the input layers; retry the request unchanged, without removing or merging layers. |
| `MODEL_ASSET_MISMATCH` | `result_validation` | yes | The model referenced a URL that is not an input, used an input more often than it was given, or made too few copies of a repeated input. Retry. | The assets the model referenced do not match the input; try again. |
| `PARTICLE_CONTRACT_VIOLATION` | `result_validation` | yes | The model's Particle Layers break the particle contract: an edit outside its allowed range, a changed id, type or structure, a Particle Layer below the top level. Decided by the error's `particle_contract` attribute or the `validate_particle_dsl` stage. Retry. | The particle parameters the model wrote break the particle contract; try again. |
| `MODEL_RESULT_INVALID` | `result_validation` | yes | Any other invalid DSL from the model: tree structure (ids, parents, types, `meta`), animation curves, SVG content, caller texts not copied verbatim, the requested layer order, text larger than the canvas, design-bridge's validation of the final DSL (`bridge.errors`). Retry. | The animation the model wrote is invalid; try again. |
| `SPLITTER_TIMEOUT` | `splitter` | yes | Splitting the reference image into layers timed out. Retry later. | Splitting the reference image timed out; try again later. |
| `SPLITTER_FAILED` | `splitter` | yes | The layer splitter failed or returned no layers. Retry later or use another image. | Splitting the reference image failed; use another image or try again later. |
| `IMAGE_RESOURCE_FAILED` | `image_resources` | yes | Reading an input image, decoding an embedded `data:` image (format, 16 MiB per image, 16M pixels, 256 images or 64 MiB per request) or storing an image failed. Check the image URLs and data. | Reading or uploading an image failed; check the image URLs and try again. |
| `CONVERSION_FAILED` | `format_conversion` | no | Converting the DSL to Lottie or GE failed. Report it with the DSL; a retry does not help. | Converting the animation format failed; contact the service operator. |
| `INTERNAL_ERROR` | `internal` | no | An unclassified exception (a bug). Report it with the `run_id` and the logs. | Unexpected error; contact the service operator. |
| `CONFIG_INVALID` | `configuration` | no | An environment variable holds an invalid value; the message names it. | A configuration value (environment variable) is invalid; fix it and run again. |
| `MODEL_NOT_CONFIGURED` | `configuration` | no | No model endpoint is configured. | No usable model endpoint is configured; set the endpoint URL, API key and model name. |
| `CONVERTER_NOT_AVAILABLE` | `format_conversion` | no | `kiwibeat convert` cannot run design-bridge: Node or the npm packages in `bridge/` are missing. | The design-bridge converter cannot run; install Node 20.19 or newer and run `npm install` in the bridge folder. |
| `SPLITTER_NOT_CONFIGURED` | `splitter` | no | The request sets `use_ref_splitter: true` but no layer splitter is configured. | No layer splitter is configured; inject one, or send use_ref_splitter: false to animate the whole reference image. |

Example failure (`describe_failure` output):

```json
{
  "error_code": "MODEL_DROPPED_LAYERS",
  "error_stage": "result_validation",
  "error_stage_name": "Result validation",
  "retryable": true,
  "user_hint": "The model left out some of the input layers; retry the request unchanged, without removing or merging layers.",
  "error_detail": {
    "input_layers": 12,
    "missing_layers": 2
  }
}
```

## Warnings

A successful run may still have adjusted part of the request or not honoured it.
`warnings` lists those cases, one object each:

```json
{"code": "layer_order_unresolved", "stage": "postprocess", "layer_id": null, "path": null,
 "message": "after the rotation wrappers or the sibling z separation ...", "reason": "postprocess_conflict"}
```

`code`, `stage`, `layer_id` (the layer concerned, else `null`), `path` (the field
concerned, else `null`) and the English `message` are always present; the other fields
depend on the code.

| `code` | Meaning | Extra fields |
|---|---|---|
| `particle_edit_clamped` | The retries ran out with a particle number edit still outside its allowed range; the last answer was clamped to the nearest bound instead of failing (no extra model call). A burst schedule is compared in effective rounds within `meta.duration`: finite `cycles` are clamped on the model's time/interval (`reason` `edit_factor`, `edit_budget` or `burst_duration`); when those cannot fit the rounds, the source time/interval come back and `cycles` is clamped (`schedule_retimed`); when nothing fits, the whole source schedule comes back (`schedule_restored`). `count` is always kept | `source`, `requested`, `applied`, `bounds`, `reason` (also `size_budget`, `position_range`); `effective_source` for the rounds clamps |
| `size_over_budget` | The particle area (after the aspect-ratio repair) is larger than the engineering budget (4x the canvas side), because the source already was; kept, not rejected | `width`, `height`, `source_width`, `source_height`, `budget_width`, `budget_height` |
| `position_over_budget` | The particle position is outside the budget range (-4x to 8x the canvas side), because the source already was; kept | `position`, `source_position`, `budget_x`, `budget_y` |
| `capacity_over_budget` | The estimated number of live particles is over the limit; `maxCount` was capped | `estimated`, `cap` |
| `maxcount_runtime_capped` | `maxCount` is over the GE runtime limit (16384) and was capped | `source`, `requested`, `cap` |
| `particle_warning` | Another particle audit entry (generic message) | the audit entry's fields |
| `particle_id_restored` | The model renamed a Particle Layer; the source id was put back | `from`, `to`, `reason` |
| `particle_intent_unsupported` | The request text asks to stop or fade a whole particle group at a given time, which the particle contract cannot express; that part was not applied | `matches` (the matched request text) |
| `layout_overlap_unresolved` | Images without `layer_positions` still pile up or sit mostly off canvas after the retries; returned with that layout | `reason` (`attempts_exhausted`, `later_attempt_failed`), `violation_count` |
| `animation_missing` | Every layer of the result is static and the retries did not add motion; returned as a still picture. Generation requests only; `KIWIBEAT_MOTION_CHECK=0` turns the check off | `reason`, `layer_count` |
| `anchor_animation_unsupported` | Layers of an edit result keep an animated anchor their base DSL already had; design-bridge plays the anchor static at its first value. (A new anchor animation is an error the model retries.) | `count`, `layer_ids` |
| `layer_order_unresolved` | `preserve_layer_order` is on (the default) but the result does not stack the images in `layer_urls` order: duplicate URLs (`duplicate_urls`), the retries ran out (`attempts_exhausted`), an earlier unordered result was used after a later attempt failed (`later_attempt_failed`), or the rotation wrappers / sibling z separation changed the order (`postprocess_conflict`). The result is what the request without the field returns | `reason` |
| `layer_positions_corrected` | Layers whose anchor and position the model paired the wrong way, whose canvas coordinates were not converted into their group, or whose width/height the model wrote at the image's pixel size were moved onto (or fitted to) their `layer_positions`; motion unchanged. `KIWIBEAT_LAYOUT_OFFSET_MODE` (`repair`, `log`, `off`) controls it | `count` (layers), `layers` (`[{"layer_id", "rule", "delta"}]`, plus `via_group` for a group move and `size_from` / `size_to` for a size fit) |
| `svg_layers_removed` | The model drew SVG layers other than one solid rectangle, which these requests do not allow (text-only generation excepted); they were removed, or turned into `null` groups when they had children. `KIWIBEAT_ALLOW_LLM_SVG=1` restores the earlier behaviour (drawing allowed) | `count`, `layers` (`[{"layer_id", "name", "action"}]`, `action` `removed` / `grouped` / `pruned`) |
| `glyph_shape_layers_removed` | The model faked colour blocks or shapes with oversized glyph text (█ ■ ● ...); handled like `svg_layers_removed`. Caller `text_layers` and base texts are never touched | `count`, `layers` (as above) |
| `svg_assets_restored` | An edit changed SVG drawings of its base, which is not supported; the base version is kept | `count`, `layers` (`action` `restored` / `reverted` / `reinserted` / `not_reinserted`, the last with `reason` `parent_missing` or `duration`) |
| `particle_edit_ignored` | An edit touched a Particle Layer of its base (named in `target_layers`, changed or deleted by the model); the base version is kept (its wrapper group keeps only a new position z). Particle changes need a generation request with `particle_effects` | `reason` (`target_layers`, `restored`, `reinserted`), `wrapper_id` |
| `preview_images_not_saved` | `kiwibeat generate` only (stage `write_context`): remote images of the DSL got no local copy in `<out>/image_copies/` (the download failed or ran out of the request's time budget, the file is not a PNG, JPEG, WebP or GIF, or the folder holds a `context.json` that `generate` did not write, which is kept). `kiwibeat convert` then leaves those images remote in its preview page, where the Galacean Effects tab may fail to load them (WebGL needs the image host's CORS headers). The DSL itself is not affected | `count`, `images` (`[{"url", "layer_ids", "reason"}]`; `url` with its userinfo and query values masked) |
