# サンプルを実行

[クイックスタート](../getting-started/)を終えたら、以下の `example` に表から選んだ名前を設定します。`out/$example/preview/index.html` を開き、Galacean Effects でパーティクルを確認します。

| アニメーション作例 | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [お祝いギフト](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [弾けるソーダ](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [タイムセール](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [幸運の宝箱](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## 弾けるソーダ

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[画像のレイヤー分解](../layers/) · [CLI リファレンス](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
