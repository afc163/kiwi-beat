# Executar exemplos

Após concluir [Primeiros passos](../getting-started/), atribua a `example` um dos nomes da tabela nos comandos abaixo. Abra `out/$example/preview/index.html` e selecione Galacean Effects para ver as partículas.

| Animações | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Presente](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Bebida refrescante](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Oferta relâmpago](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Baú da sorte](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Bebida refrescante

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Camadas de imagem](../layers/) · [Guia da CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
