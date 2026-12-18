# طبقات الصورة

## `request.json`

احفظ المثال باسم `examples/particles/celebration-gift/short.json`. تُحسب مسارات الصور انطلاقًا من مجلد ملف الطلب. إذا حفظته في مكان آخر فعدّل `layer_urls`.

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

| الحقل | المعنى |
| --- | --- |
| `text` | وصف الحركة، وهو مطلوب للتوليد. |
| `canvas_size` | أبعاد اللوحة [العرض، الارتفاع] بالبكسل. |
| `layer_urls` | مسارات الصور أو روابطها من الخلف إلى الأمام. |
| `layer_positions` | لكل صورة بالترتيب حدّد [x, y, العرض, الارتفاع] بالبكسل من الزاوية العلوية اليسرى. استخدم `null` للتموضع التلقائي. |
| `preserve_layer_order` | يحافظ على ترتيب الإدخال افتراضيًا. يُتخطى التحقق عند تكرار الروابط. |
| `particle_effects` | تأثيرات جاهزة أو مخصصة. تتطلب أبعاد اللوحة وصورة واحدة على الأقل. |
| `duration_hint` | المدة المقترحة بالثواني. |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

يعيد الأمر الأول بناء الطبقات الشفافة بالحجم الأصلي. يقصها `--from-layers` محليًا ويكتب `out/split/request.json`.

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

لصورة واحدة استخدم `kiwibeat split --image poster.png --provider ming --out out/split` أو `--provider gemini`. يلزم `KIWIBEAT_SPLIT_API_KEY`. تُرسل الصورة إلى المزوّد وقد تُفرض رسوم.

[دليل الأوامر](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [الإنشاء والتعديل](../generation/)
