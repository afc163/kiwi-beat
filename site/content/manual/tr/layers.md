# Görsel katmanları

## `request.json`

Örneği `examples/particles/celebration-gift/short.json` olarak kaydedin. Görsel yolları istek dosyasına göredir. Başka bir klasöre kaydederseniz `layer_urls` değerlerini güncelleyin.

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

| Alan | Açıklama |
| --- | --- |
| `text` | Hareket açıklaması. Üretim için zorunludur. |
| `canvas_size` | Piksel cinsinden tuval [genişlik, yükseklik] değerleri. |
| `layer_urls` | Arkadan öne doğru görsel yolları veya URL’leri. |
| `layer_positions` | Görsel sırasıyla sol üstten başlayarak piksel cinsinden [x, y, genişlik, yükseklik] girin. Otomatik yerleşim için `null` kullanın. |
| `preserve_layer_order` | Varsayılan olarak girdi sırasını korur. Yinelenen URL’lerde bu kontrol atlanır. |
| `particle_effects` | Hazır veya özel efektler. Tuval boyutu ve en az bir görsel gerektirir. |
| `duration_hint` | Saniye cinsinden önerilen süre. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

İlk komut özgün boyutta saydam katmanlar oluşturur. `--from-layers` bunları çevrimdışı kırpar ve `out/split/request.json` dosyasını yazar.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Tek görsel için `kiwibeat split --image poster.png --provider ming --out out/split` veya `--provider gemini` kullanın. `KIWIBEAT_SPLIT_API_KEY` gerekir. Görsel sağlayıcıya gönderilir ve ücret alınabilir.

[CLI kılavuzu](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Oluşturma ve düzenleme](../generation/)
