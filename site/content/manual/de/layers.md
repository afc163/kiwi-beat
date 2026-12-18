# Bildebenen

## `request.json`

Speichere das Beispiel als `examples/particles/celebration-gift/short.json`. Die Bildpfade sind relativ zur Anfragedatei. Passe `layer_urls` an, wenn du sie woanders speicherst.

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

| Feld | Bedeutung |
| --- | --- |
| `text` | Bewegungsbeschreibung, für die Generierung erforderlich. |
| `canvas_size` | Leinwand [Breite, Höhe] in Pixeln. |
| `layer_urls` | Bildpfade oder URLs von hinten nach vorne. |
| `layer_positions` | Pro Bild in derselben Reihenfolge [x, y, Breite, Höhe] in Pixeln ab links oben. `null` für automatische Platzierung. |
| `preserve_layer_order` | Behält standardmäßig die Reihenfolge bei. Bei doppelten URLs entfällt die Prüfung. |
| `particle_effects` | Vorgaben oder eigene Effekte. Erfordert Leinwandgröße und mindestens ein Bild. |
| `duration_hint` | Gewünschte Dauer in Sekunden. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

Der erste Befehl stellt transparente Ebenen in Originalgröße wieder her. `--from-layers` schneidet sie offline zu und schreibt `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Für ein einzelnes Bild nutze `kiwibeat split --image poster.png --provider ming --out out/split` oder `--provider gemini`. Dazu brauchst du `KIWIBEAT_SPLIT_API_KEY`. Das Bild geht an den Anbieter, es können Kosten entstehen.

[CLI-Referenz](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Erstellen und bearbeiten](../generation/)
