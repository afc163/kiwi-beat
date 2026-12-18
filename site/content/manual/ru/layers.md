# Слои изображения

## `request.json`

Сохраните пример как `examples/particles/celebration-gift/short.json`. Пути к изображениям отсчитываются от папки файла запроса. Если выберете другую папку, исправьте `layer_urls`.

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

| Поле | Описание |
| --- | --- |
| `text` | Описание движения, обязательное при генерации. |
| `canvas_size` | Холст [ширина, высота] в пикселях. |
| `layer_urls` | Пути или URL изображений от заднего плана к переднему. |
| `layer_positions` | Для каждого изображения по порядку укажите [x, y, ширина, высота] в пикселях от левого верхнего угла. Для автоматического размещения используйте `null`. |
| `preserve_layer_order` | По умолчанию сохраняет порядок. Если URL повторяются, порядок не проверяется. |
| `particle_effects` | Готовые или собственные эффекты. Нужны размер холста и хотя бы одно изображение. |
| `duration_hint` | Желаемая длительность в секундах. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

Первая команда восстанавливает прозрачные слои исходного размера. `--from-layers` обрезает их локально и записывает `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Для одной картинки используйте `kiwibeat split --image poster.png --provider ming --out out/split` или `--provider gemini`. Нужен `KIWIBEAT_SPLIT_API_KEY`. Изображение передаётся поставщику, возможна оплата.

[Справка по CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Создание и правка](../generation/)
