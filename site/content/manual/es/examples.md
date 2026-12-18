# Ejecutar ejemplos

Tras completar [Primeros pasos](../getting-started/), asigna a `example` un nombre de la tabla en los comandos de abajo. Abre `out/$example/preview/index.html` y elige Galacean Effects para ver las partículas.

| Animaciones | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Regalo sorpresa](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Refresco](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Oferta fugaz](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Cofre de la suerte](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Refresco

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Capas de imagen](../layers/) · [Guía de la CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
