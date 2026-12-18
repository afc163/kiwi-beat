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

## Ming / Gemini

只有一张图片时，用 `kiwibeat split --image poster.png --provider ming --out out/split` 或改用 `--provider gemini`。在线拆层需要设置 `KIWIBEAT_SPLIT_API_KEY`，会向服务商发送图片，可能产生费用。

[CLI 参考](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [动效生成与编辑](../generation/)
