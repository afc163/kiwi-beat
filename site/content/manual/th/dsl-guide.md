# พื้นฐาน DSL สำหรับแอนิเมชัน

KiwiBeat ใช้ภาษาเฉพาะด้านแอนิเมชัน (DSL) ให้คนและ AI แก้ไขไฟล์ต้นฉบับร่วมกัน JSON ระบุผืนงาน เลเยอร์ และการเปลี่ยนแปลงตามเวลา จึงปรับการตก การบีบตัว และการเด้งกลับแยกกันได้

## จากคำขอถึงการเล่น

`prepare` อ่าน `request.json` และเขียนกฎลงใน `ctx/system_prompt.md` จากนั้น `check` ตรวจฉบับร่างจากโมเดลหรือสคริปต์ตามบริบท แล้ว `convert` ส่งออกผ่าน Design Bridge

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## ผืนงานและเลเยอร์

### meta

ชื่อ ขนาดเป็นพิกเซล ระยะเวลา `duration` เป็นวินาที จำนวนเฟรมต่อวินาที `fps` และการวนซ้ำ `loop`

### layers[]

ระบุ `id` ที่ไม่ซ้ำ ชื่อ ขนาด คำอธิบาย และ `time_range` เป็นวินาที ใช้ `layer` สำหรับภาพ `text` สำหรับข้อความ และ `null` สำหรับกลุ่ม

### parent · children

ใส่เลเยอร์ลูกใน `children` และตั้ง `parent` เป็น ID กลุ่ม ในตัวอย่าง [`celebration-gift`](../getting-started/) กลุ่ม `cta` ปรับขนาดปุ่มและข้อความพร้อมกัน

### position · anchor

ตำแหน่งจุดยึดอิงพิกัดของเลเยอร์แม่ ค่า z เริ่มต้นที่สูงกว่าจะอยู่ด้านหน้าในกลุ่มเดียวกัน ตรึงจุดยึดในพิกัดของเลเยอร์

### rotation · scale · opacity

หมุนเป็นองศา ใช้ `[1, 1, 1]` สำหรับขนาดเดิม และตั้งความทึบจาก 0 ถึง 1 แยกกันในแต่ละเลเยอร์ลูก

## อ่านช่วงการปรับขนาด

ค่าคงที่ใช้ `a: false` และ `value` จุดยึดอยู่กลางขอบล่างของกล่องขนาด 377 × 392 พิกเซล

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

ค่าที่เปลี่ยนตามเวลาใช้ `a: true` และอาร์เรย์ `animation` ตัวอย่างนี้คือ `gift.scale.animation[2]` ของเลเยอร์ `gift` ในหน้าแรก

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` ระบุเวลาเป็นวินาที ภายใน 80 มิลลิวินาที ความกว้างเปลี่ยนจาก 94% เป็น 108% และความสูงจาก 107% เป็น 92% ส่วน `easing` ระบุจุดควบคุมของเส้นโค้งเบซิเยร์กำลังสาม

## ตรวจสอบและนำกลับมาใช้

ต่อช่วงเวลาให้สนิท ขณะเลเยอร์ปรากฏ `end` ต้องตรงกับ `start` ของช่วงถัดไป คัดลอก URL จาก `ctx/context.json` → `layers[].slot_url` วางอนุภาคไว้ระดับบนสุดและแก้ไขตาม `particle_contract.writable`

เก็บ DSL ที่ตรวจแล้ว `ctx/` และไฟล์ต้นฉบับไว้แก้ไขภายหลัง สามารถใช้เครื่องมือตรวจสอบด้านล่างในงานของคุณได้

## เรียกใช้ไฟล์ DSL ฉบับเต็ม

เมื่อติดตั้งตาม[เริ่มต้น](../getting-started/)แล้ว ให้เปิด [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json) เมื่อค่า y ใน `position.animation` เปลี่ยนจาก 224 เป็น 176 ภายในหนึ่งวินาที เลเยอร์ข้อความเดียวจะเลื่อนขึ้น 48 พิกเซลแล้วกลับที่เดิมในวินาทีถัดมา

เรียกใช้จากรากโครงการโดยไม่ต้องมีภาพหรือคีย์โมเดล แล้วเปิด `out/title/preview/index.html` หากต้องการให้สูงขึ้น ให้แก้ `176` ทั้งสองแห่งในสำเนาเป็น `144` แล้วตรวจสอบและส่งออกอีกครั้ง

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[ข้อกำหนด DSL สำหรับแอนิเมชัน](../motion-dsl/) · [แก้ไขแอนิเมชันกล่องของขวัญ](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
