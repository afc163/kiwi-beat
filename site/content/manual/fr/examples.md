# Lancer les exemples

Après avoir suivi le guide [Démarrer](../getting-started/), donnez à `example` l’une des valeurs du tableau dans les commandes ci-dessous. Ouvrez `out/$example/preview/index.html` et choisissez Galacean Effects pour voir les particules.

| Animations | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [Cadeau de fête](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [Boisson pétillante](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [Vente flash](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [Coffre au trésor](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## Boisson pétillante

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[Calques d’image](../layers/) · [Guide de la CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
