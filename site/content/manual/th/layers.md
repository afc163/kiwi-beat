# เลเยอร์ภาพ

## `request.json`

บันทึกตัวอย่างเป็น `examples/particles/celebration-gift/short.json` พาธรูปภาพอ้างอิงจากโฟลเดอร์ของไฟล์คำขอ หากบันทึกที่อื่นให้แก้ `layer_urls`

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

| ฟิลด์ | ความหมาย |
| --- | --- |
| `text` | คำอธิบายการเคลื่อนไหว จำเป็นเมื่อสร้างแอนิเมชัน |
| `canvas_size` | ขนาดผืนผ้าใบ [กว้าง, สูง] หน่วยเป็นพิกเซล |
| `layer_urls` | พาธหรือ URL รูปภาพเรียงจากด้านหลังมาด้านหน้า |
| `layer_positions` | ระบุ [x, y, กว้าง, สูง] เป็นพิกเซลจากมุมซ้ายบนตามลำดับรูปภาพ ใช้ `null` เพื่อจัดวางอัตโนมัติ |
| `preserve_layer_order` | ค่าเริ่มต้นจะรักษาลำดับเดิม หาก URL ซ้ำจะข้ามการตรวจลำดับ |
| `particle_effects` | เอฟเฟกต์สำเร็จรูปหรือกำหนดเอง ต้องระบุขนาดผืนผ้าใบและรูปภาพอย่างน้อยหนึ่งรูป |
| `duration_hint` | ระยะเวลาที่แนะนำเป็นวินาที |

[examples/particles/celebration-gift/request.json](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/request.json)

## `--from-layers`

คำสั่งแรกสร้างเลเยอร์โปร่งใสขนาดเท่าภาพเดิม จากนั้น `--from-layers` จะครอบตัดแบบออฟไลน์แล้วสร้าง `out/split/request.json`

```bash
python examples/split/full_canvas_layers.py examples/particles/celebration-gift out/full
kiwibeat split --image examples/particles/celebration-gift/poster.jpg \
  --from-layers out/full --out out/split \
  --text "The gift drops in, the button pulses." --preset confetti sparkle_burst
kiwibeat prepare --request out/split/request.json --out out/split/ctx
```

## Ming / Gemini

สำหรับภาพเดียวใช้ `kiwibeat split --image poster.png --provider ming --out out/split` หรือ `--provider gemini` ต้องใช้ `KIWIBEAT_SPLIT_API_KEY` ระบบจะส่งภาพไปยังผู้ให้บริการและอาจมีค่าใช้จ่าย

[คู่มือ CLI](../cli/) · [examples/split](https://github.com/galacean/kiwi-beat/tree/main/examples/split) · [สร้างและแก้ไข](../generation/)
