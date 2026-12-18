# 运行示例

完成[快速开始](../getting-started/)后，把下方命令中的 `example` 换成表中的任一示例名。打开 `out/$example/preview/index.html`，选择 Galacean Effects 查看粒子效果。

| 动效示例 | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [礼盒庆典](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [清爽气泡](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [限时特卖](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [幸运宝箱](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## 清爽气泡

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[图片拆层](../layers/) · [CLI 参考](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
