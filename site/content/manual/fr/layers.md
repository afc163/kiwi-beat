# Calques d’image

## `request.json`

Enregistrez cet exemple sous `examples/particles/celebration-gift/short.json`. Les chemins des images sont relatifs au fichier de requête. Si vous changez de dossier, adaptez `layer_urls`.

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

| Champ | Description |
| --- | --- |
| `text` | Mouvement souhaité, obligatoire pour la génération. |
| `canvas_size` | Canevas [largeur, hauteur] en pixels. |
| `layer_urls` | Chemins ou URL des images, de l’arrière-plan au premier plan. |
| `layer_positions` | Dans l’ordre des images, indiquez [x, y, largeur, hauteur] en pixels depuis le coin supérieur gauche. Utilisez `null` pour le placement automatique. |
| `preserve_layer_order` | Conserve l’ordre par défaut. Les URL en double désactivent cette vérification. |
| `particle_effects` | Préréglages ou effets personnalisés. Nécessite les dimensions du canevas et au moins une image. |
| `duration_hint` | Durée suggérée en secondes. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

La première commande reconstitue les calques transparents au format d’origine. `--from-layers` les recadre hors ligne et produit `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Pour une seule image, utilisez `kiwibeat split --image poster.png --provider ming --out out/split` ou `--provider gemini`. La clé `KIWIBEAT_SPLIT_API_KEY` est requise. L’image est envoyée au prestataire et des frais peuvent s’appliquer.

[Guide de la CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Créer et modifier](../generation/)
