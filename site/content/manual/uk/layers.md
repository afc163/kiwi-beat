# Шари зображення

## `request.json`

Збережіть приклад як `examples/particles/celebration-gift/short.json`. Шляхи до зображень відлічуються від теки файлу запиту. Якщо виберете іншу теку, змініть `layer_urls`.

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

| Поле | Опис |
| --- | --- |
| `text` | Опис руху, обов’язковий для генерації. |
| `canvas_size` | Полотно [ширина, висота] у пікселях. |
| `layer_urls` | Шляхи або URL зображень від заднього плану до переднього. |
| `layer_positions` | Для кожного зображення за порядком укажіть [x, y, ширина, висота] у пікселях від верхнього лівого кута. Для автоматичного розташування вкажіть `null`. |
| `preserve_layer_order` | Типово зберігає порядок. Якщо URL повторюються, порядок не перевіряється. |
| `particle_effects` | Готові або власні ефекти. Потрібні розмір полотна й хоча б одне зображення. |
| `duration_hint` | Бажана тривалість у секундах. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

Перша команда відновлює прозорі шари початкового розміру. `--from-layers` обрізає їх локально та записує `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

Для одного зображення використовуйте `kiwibeat split --image poster.png --provider ming --out out/split` або `--provider gemini`. Потрібен `KIWIBEAT_SPLIT_API_KEY`. Зображення передається постачальнику, можлива оплата.

[Довідка з CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [Створення й редагування](../generation/)
