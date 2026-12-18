# تشغيل الأمثلة

بعد إكمال خطوات [البدء](../getting-started/)، اختر قيمة `example` من الجدول وضعها في الأوامر أدناه. افتح `out/$example/preview/index.html` واختر Galacean Effects لرؤية الجسيمات.

| أمثلة متحركة | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [هدية احتفالية](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [مشروب غازي](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [عرض سريع](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [صندوق الحظ](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## مشروب غازي

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[طبقات الصورة](../layers/) · [دليل الأوامر](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
