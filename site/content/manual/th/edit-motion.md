# แก้ไขแอนิเมชันกล่องของขวัญ

ปรับเฉพาะการบีบตัวตอนแตะพื้น โดยคงจังหวะ ปุ่ม และอนุภาคไว้ ไม่ต้องใช้คีย์โมเดล

ทำตัวอย่างกล่องของขวัญใน[เริ่มต้น](../getting-started/)ก่อน จากโฟลเดอร์รากของโครงการ อ่าน `out/celebration-gift/raw.json` แล้วบันทึกสำเนา

## แก้ไขคีย์เฟรมร่วม

กล่องแตะพื้นที่ 0.45 วินาที บีบตัวที่ 0.53 และเด้งกลับที่ 0.63 ตั้ง `end` และ `start` ที่เชื่อมกัน ณ 0.53 วินาทีเป็น `[1.20, 0.80, 1]` ภาพด้านล่างแสดงเฉพาะการปรับขนาด เส้นประคือขนาดเดิมและสี่เหลี่ยมข้าวหลามตัดคือจุดยึด

![การบีบตัว 8% และ 20% ที่ 0.53 วินาทีโดยจุดยึดเดิมไม่ขยับ](./gift-scale.webp)

```bash
python - <<'PY'
import json
from pathlib import Path

out = Path("out/celebration-gift")
dsl = json.loads((out / "raw.json").read_text(encoding="utf-8"))
gift = next(layer for layer in dsl["layers"] if layer["id"] == "gift")
segments = gift["scale"]["animation"]
landing, rebound = segments[2:4]
assert landing["t"][1] == rebound["t"][0] == 0.53
landing["end"] = rebound["start"] = [1.20, 0.80, 1]
(out / "squash.json").write_text(json.dumps(dsl, indent=2), encoding="utf-8")
PY
```

## ตรวจสอบและส่งออก

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

ตรวจว่า `ok` และ `bridge.checked` เป็น `true` ทั้งคู่ หากไม่ผ่าน ให้เทียบเวลาและขนาดทั้งสองด้านของคีย์เฟรมร่วม ดูวิธีแก้ใน[คู่มือ CLI](../cli/)

## เปรียบเทียบตัวอย่าง

เปิด `out/celebration-gift/preview/index.html` และ `out/celebration-gift/edited-preview/index.html` กล่องใหม่แบนลงกว่าเดิมและกลับมามีขนาดเท่ากันที่ 0.63 วินาที ความยาวยังคงเป็น 4 วินาที

[ข้อกำหนด DSL สำหรับแอนิเมชัน](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
