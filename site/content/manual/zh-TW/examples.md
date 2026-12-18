# 執行範例

完成[快速開始](../getting-started/)後，將下方指令中的 `example` 換成表中的任一範例名稱。開啟 `out/$example/preview/index.html`，選擇 Galacean Effects 查看粒子效果。

| 動態範例 | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [禮盒慶典](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [清爽氣泡](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [限時特賣](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [幸運寶箱](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## 清爽氣泡

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[圖片分層](../layers/) · [CLI 參考](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
