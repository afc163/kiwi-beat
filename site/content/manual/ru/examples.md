# Запустить примеры

Пройдите раздел «[Начало работы](../getting-started/)» и подставьте в `example` любое имя из таблицы. Откройте `out/$example/preview/index.html` и выберите Galacean Effects, чтобы увидеть частицы.

| Примеры анимации | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Подарок](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Лимонад](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Распродажа](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Сундук удачи](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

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

[Слои изображения](../layers/) · [Справка по CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
