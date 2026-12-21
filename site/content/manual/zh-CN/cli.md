# CLI 参考

| 命令 | 用途 | 主要参数 | 输出 |
| --- | --- | --- | --- |
| `kiwibeat split` | 拆解单图或裁剪已有图层，写出请求文件 | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | 测量图层并写出上下文与提示词 | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | 用视觉模型补充图层摘要 | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | 调用模型生成、校验并重试 | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | 检查 DSL 结构、布局、层序和粒子约束 | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | 导出 JSON 文件和独立预览页 | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | 列出或导出内置粒子预设 | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` 保存中间文件。最后一次校验时，`check --final` 会将部分错误降为警告，请检查 `warnings`。

`check` 和 `generate` 可用 `--no-bridge` 跳过 Design Bridge 校验。`convert --formats ge` 只导出 Galacean Effects，`--no-preview` 不生成 HTML 预览页。

[图片拆层](../layers/) · [动效生成与编辑](../generation/)

## 图层摘要

运行 `prepare` 后，可选用 `kiwibeat enrich --context out/celebration-gift/ctx`。它把图层图片发给视觉模型，原地更新上下文和提示词。`summaries` 是成功数量，`failed` 列出失败的图层索引。

## 粒子预设

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

内置预设：`ambient_dust`、`bubbles`、`confetti`、`fire_embers`、`golden_rain`、`neon_pixels`、`petal_breeze`、`snow_drift` 和 `sparkle_burst`。除局部爆发的 `sparkle_burst` 外，其余预设都覆盖整个画布。

`show` 查看配置，`request` 生成请求模板。在 `layer_urls` 中至少添加一张图片再运行 `prepare`。`export` 复制场景和纹理，方便修改。

## 环境变量

| 用途 | 变量 | 未设置时使用 |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| 图层摘要 | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| 图层摘要 | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| 图层摘要 | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| 图片拆层 (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| 图片拆层 | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| 用途 | 变量 |
| --- | --- |
| 备用模型 | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| 模型请求 (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| 模型请求 · 默认值 | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| 超时设置（秒） · 默认值 | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## 结果与退出码

命令将 JSON 写入标准输出。退出码 `0` 表示成功，`1` 表示执行失败，`2` 表示命令用法有误。

先看 `error_message`。若有 `bridge.errors`，按图层 ID 和字段路径定位。`model_feedback` 是供模型重试的中文提示。脚本可按返回的 `error_code`、`error_stage` 和 `retryable` 判断如何处理。

以下摘录 `check` 校验 `title.json` 的两次结果。第一次用原文件，第二次把最后一段的结束时间改成 3 秒。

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

## 常见问题

| `error_code` | 排查方法 |
| --- | --- |
| `INVALID_REQUEST` | 检查请求字段、图层 ID 和输出路径。 |
| `IMAGE_RESOURCE_FAILED` | 以 `request.json` 所在目录为基准核对本地路径，确认远程网址可访问。 |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | 核对接口地址、密钥和模型名。 |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | 查看 `retryable`，等待一段时间再重试。 |
| `MODEL_RESULT_INVALID` | 在草稿中修正报错的图层或时间段，重新运行 `check`。 |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

如果结果中出现 `bridge.checked == false`，说明跳过了 Design Bridge 校验。检查 Node.js 版本与 `bridge/` 中的依赖，必要时将 `KIWIBEAT_BRIDGE_DIR` 指向该目录的绝对路径。

### Galacean Effects

`convert` 默认读取输入文件同目录的 `context.json`。上下文在其他目录时，用 `--context` 指定。

`particles.bound` 列出已绑定的粒子层，`particles.unbound` 列出缺少来源的粒子层。

只有 Galacean Effects 能播放粒子。有图层未绑定时，`skipped.ge` 会说明跳过导出的原因。自定义场景用 `--particle-source` 指定。

礼盒示例绑定了 4 个粒子层。以下摘录 `convert` 返回的第一条绑定记录。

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
