# Örnekleri çalıştır

[Başlarken](../getting-started/) bölümünü tamamladıktan sonra aşağıdaki komutlarda `example` değerini tablodan seçin. `out/$example/preview/index.html` dosyasını açıp parçacıkları görmek için Galacean Effects’i seçin.

| Animasyon örnekleri | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Kutlama hediyesi](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Gazlı içecek](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Anlık indirim](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Şans sandığı](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Gazlı içecek

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Görsel katmanları](../layers/) · [CLI kılavuzu](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
