# 画像のレイヤー分解

## `request.json`

次の例を `examples/particles/celebration-gift/short.json` として保存します。画像のパスはリクエストファイルからの相対パスです。別の場所に保存する場合は `layer_urls` を変更してください。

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

| フィールド | 意味 |
| --- | --- |
| `text` | 動きの説明。生成時は必須。 |
| `canvas_size` | キャンバスの [幅, 高さ]（px）。 |
| `layer_urls` | 画像のパスまたは URL を背面から前面の順に指定。 |
| `layer_positions` | 画像と同じ順で左上を原点とする [x, y, 幅, 高さ]（px）を指定。`null` で自動配置。 |
| `preserve_layer_order` | 既定で入力順を維持。URL が重複すると順序の検証を省略。 |
| `particle_effects` | プリセットまたは独自のエフェクト。キャンバスのサイズと画像が 1 枚以上必要。 |
| `duration_hint` | 希望する長さ（秒）。 |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

最初に原寸の透明レイヤーを復元します。`--from-layers` でオフラインで切り抜き、`out/split/request.json` を生成します。

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

一枚の画像には `kiwibeat split --image poster.png --provider ming --out out/split` または `--provider gemini` を使います。`KIWIBEAT_SPLIT_API_KEY` が必要です。画像を外部に送信し、料金が発生する場合があります。

[CLI リファレンス](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [生成と編集](../generation/)
