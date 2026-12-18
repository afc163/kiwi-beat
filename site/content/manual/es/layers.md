# Capas de imagen

## `request.json`

Guarda el ejemplo como `examples/particles/celebration-gift/short.json`. Las rutas de las imágenes son relativas al archivo de solicitud. Si lo guardas en otra carpeta, ajusta `layer_urls`.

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

| Campo | Descripción |
| --- | --- |
| `text` | Descripción del movimiento, obligatoria para generar la animación. |
| `canvas_size` | Lienzo [ancho, alto] en píxeles. |
| `layer_urls` | Rutas o URL de las imágenes, del fondo al frente. |
| `layer_positions` | En el orden de las imágenes, indica [x, y, ancho, alto] en píxeles desde la esquina superior izquierda. Usa `null` para la colocación automática. |
| `preserve_layer_order` | Mantiene el orden por defecto. Si se repiten URL, se omite la comprobación. |
| `particle_effects` | Efectos predefinidos o personalizados. Requiere el tamaño del lienzo y al menos una imagen. |
| `duration_hint` | Duración sugerida en segundos. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

El primer comando reconstruye las capas transparentes a tamaño original. `--from-layers` las recorta sin conexión y genera `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Para una sola imagen usa `kiwibeat split --image poster.png --provider ming --out out/split` o `--provider gemini`. Se requiere `KIWIBEAT_SPLIT_API_KEY`. La imagen se envía al proveedor y pueden aplicarse cargos.

[Guía de la CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Generar y editar](../generation/)
