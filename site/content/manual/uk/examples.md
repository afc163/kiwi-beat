# Запустити приклади

Пройдіть розділ «[Початок роботи](../getting-started/)» і підставте в `example` будь-яку назву з таблиці. Відкрийте `out/$example/preview/index.html` і виберіть Galacean Effects, щоб побачити частинки.

| Приклади анімації | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Подарунок](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Лимонад](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Розпродаж](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Скриня удачі](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Лимонад

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Шари зображення](../layers/) · [Довідка з CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
