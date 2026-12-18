# Beispiele ausführen

Folge zuerst der Anleitung [Erste Schritte](../getting-started/). Setze unten `example` auf einen Namen aus der Tabelle. Öffne `out/$example/preview/index.html` und wähle Galacean Effects, um die Partikel zu sehen.

| Animationen | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Geschenk](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Sprudel](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Blitzangebot](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Schatztruhe](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Sprudel

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Bildebenen](../layers/) · [CLI-Referenz](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
