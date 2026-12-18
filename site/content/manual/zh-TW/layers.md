# 圖片分層

## `request.json`

將下例儲存為 `examples/particles/celebration-gift/short.json`。圖片路徑以請求檔所在目錄為準，若存到其他目錄，請修改 `layer_urls`。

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

| 欄位 | 說明 |
| --- | --- |
| `text` | 描述動作，產生動畫時必填。 |
| `canvas_size` | 畫布的 [寬, 高]，單位為像素。 |
| `layer_urls` | 圖片路徑或網址，從底層排到頂層。 |
| `layer_positions` | 依圖片順序填入 [x, y, 寬, 高]，以畫布左上角為原點，單位為像素。用 `null` 自動定位。 |
| `preserve_layer_order` | 預設保留輸入順序。圖片網址重複時略過圖層順序檢查。 |
| `particle_effects` | 預設或自訂粒子效果。需指定畫布尺寸與至少一張圖片。 |
| `duration_hint` | 建議時長，單位為秒。 |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

第一行重建與原圖對齊的全尺寸透明圖層。`--from-layers` 可離線裁切，產生 `out/split/request.json`。

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

單張圖片可用 `kiwibeat split --image poster.png --provider ming --out out/split` 或 `--provider gemini`。線上拆圖需要 `KIWIBEAT_SPLIT_API_KEY`，會傳送圖片給供應商，可能產生費用。

[CLI 參考](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [產生與編輯動畫](../generation/)
