# Camadas de imagem

## `request.json`

Salve o exemplo como `examples/particles/celebration-gift/short.json`. Os caminhos são relativos ao arquivo de solicitação. Se mudar de pasta, ajuste `layer_urls`.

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

| Campo | Descrição |
| --- | --- |
| `text` | Descrição do movimento, obrigatória para gerar a animação. |
| `canvas_size` | Tela [largura, altura] em pixels. |
| `layer_urls` | Caminhos ou URLs das imagens, do fundo para a frente. |
| `layer_positions` | Na ordem das imagens, informe [x, y, largura, altura] em pixels a partir do canto superior esquerdo. Use `null` para posicionamento automático. |
| `preserve_layer_order` | Mantém a ordem por padrão. URLs repetidas desativam essa verificação. |
| `particle_effects` | Predefinições ou efeitos personalizados. Exige o tamanho da tela e ao menos uma imagem. |
| `duration_hint` | Duração sugerida em segundos. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

O primeiro comando restaura camadas transparentes no tamanho original. `--from-layers` recorta as imagens localmente e gera `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Para uma imagem única, use `kiwibeat split --image poster.png --provider ming --out out/split` ou `--provider gemini`. É preciso definir `KIWIBEAT_SPLIT_API_KEY`. A imagem vai ao provedor e pode haver cobrança.

[Guia da CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Gerar e editar](../generation/)
