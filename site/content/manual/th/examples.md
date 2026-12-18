# เรียกใช้ตัวอย่าง

เมื่อทำตามหัวข้อ[เริ่มต้น](../getting-started/)แล้ว ให้แทนค่า `example` ในคำสั่งด้านล่างด้วยชื่อจากตาราง เปิด `out/$example/preview/index.html` แล้วเลือก Galacean Effects เพื่อดูอนุภาค

| ตัวอย่างแอนิเมชัน | `example` | `duration` | `particle_effects` |
| --- | --- | --- | --- |
| [กล่องของขวัญ](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/celebration-gift) | `celebration-gift` | 4 s | `confetti`, `sparkle_burst` |
| [เครื่องดื่มซ่า](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/fresh-beverage) | `fresh-beverage` | 5 s | `bubbles` |
| [ลดราคาพิเศษ](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/flash-sale-banner) | `flash-sale-banner` | 4 s | `confetti`, `sparkle_burst` |
| [หีบนำโชค](https://github.com/galacean/kiwi-beat/tree/main/examples/particles/lucky-treasure) | `lucky-treasure` | 4.5 s | `golden_rain`, `sparkle_burst` |

## เครื่องดื่มซ่า

```bash
example=fresh-beverage
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[เลเยอร์ภาพ](../layers/) · [คู่มือ CLI](../cli/) · [examples/particles](https://github.com/galacean/kiwi-beat/tree/main/examples/particles)
