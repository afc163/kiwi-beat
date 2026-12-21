# 图片拆层

## `request.json`

将下例保存为 `examples/particles/celebration-gift/short.json`。图片路径相对于请求文件，存到其他目录时要修改 `layer_urls`。

```json
{
  "text": "Drop the gift onto the stage and add a sparkle.",
  "canvas_size": [864, 1152],
  "layer_urls": ["layers/00-background.jpg", "layers/01-foreground.png"],
  "layer_positions": [[0, 0, 864, 1152], [243, 365, 377, 392]],
  "preserve_layer_order": true,
  "duration_hint": 4,
  "particle_effects": [{"preset": "sparkle_burst"}]
}
```

```bash
kiwibeat prepare --request examples/particles/celebration-gift/short.json --out out/short/ctx
```

| 字段 | 含义 |
| --- | --- |
| `text` | 描述动作，生成时必填。 |
| `canvas_size` | 画布的 [宽, 高]，单位为像素。 |
| `layer_urls` | 图片路径或网址，按从底到顶的顺序排列。 |
| `layer_positions` | 与图片一一对应。以画布左上角为原点，填写 [x, y, 宽, 高]，单位为像素。用 `null` 自动布局。 |
| `preserve_layer_order` | 默认保留输入层序。图片地址重复时跳过层序检查。 |
| `particle_effects` | 预设或自定义粒子效果。需指定画布尺寸和至少一张图片。 |
| `duration_hint` | 建议时长，单位为秒。 |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

有与原图对齐的整幅透明图层时，可以离线裁剪。第一条命令用示例素材还原这些图层，第二条生成裁剪后的图片和 `out/split/request.json`，最后检查得到的图层上下文。

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## 单图自动拆层

只有一张海报、活动头图或商品图时，先用 `kiwibeat split` 拆出干净背景和可独立运动的前景透明图层，再生成动效。支持 Ming 与 Nano Banana 两类拆层模型。

> 也可以直接让你的 AI Agent 阅读仓库里的 [skills/kiwi-beat/references/split.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/split.md)，由它规划图层、完成配置并调用拆层。

### Ming（`ming-image-0.1-design-layer`）

| 调用方式 | 入口 | 接口地址 |
| --- | --- | --- |
| 国内在线调用 | [Ant Digital MaaS 模型服务](https://maas.antdigital.com/models/modelservice-1788923727244001352) | 设置 `KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1` |
| 海外在线调用 | [Novita AI 接入指南](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/) | `https://api.novita.ai/openai/v1/images/edits`（默认） |
| 开源与私有化部署 | [inclusionAI/Ming-Image](https://github.com/inclusionAI/Ming-Image) · [Hugging Face 模型权重](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer) | 自建 OpenAI 兼容的 `/v1/images/edits`，填入 `KIWIBEAT_SPLIT_BASE_URL` |

```bash
export KIWIBEAT_SPLIT_API_KEY=...   # 服务商密钥，只从环境变量读取
export KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1   # 用 Novita AI 时省略
kiwibeat split --image poster.png --provider ming --out out/split \
  --text "红包柔和悬浮，闪电独立高频电击" --preset sparkle_burst
```

### Nano Banana

- **宿主内置免密钥拆层**：在内置 Nano Banana 图像子代理的宿主（如 Antigravity）中，逐个生成与原图对齐的整幅透明图层；或在 [Google AI Studio](https://aistudio.google.com/) 选择 Nano Banana 拆解并导出对齐图层。然后用上文的 `kiwibeat split --from-layers` 在本地裁剪组装，不需要密钥，也不发起网络请求。
- **Gemini Interactions 在线接口**：设置 `KIWIBEAT_SPLITTER=gemini`（或传 `--provider gemini`）和 `KIWIBEAT_SPLIT_API_KEY`，调用 `https://generativelanguage.googleapis.com/v1beta/interactions` 图层分解接口，默认模型为 `gemini-nano-banana-3`。

```bash
export KIWIBEAT_SPLITTER=gemini
export KIWIBEAT_SPLIT_API_KEY=...
kiwibeat split --image poster.png --out out/split --text "宝箱弹起，按钮脉冲" --preset golden_rain
```

在线拆层会把图片发送给服务商，可能产生费用。`KIWIBEAT_SPLIT_MODEL`、`KIWIBEAT_SPLIT_TIMEOUT` 等其余变量、拆层前的图层规划和拆完后的检查，见 split.md。

[CLI 参考](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [动效生成与编辑](../generation/)
