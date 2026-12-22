# ข้อกำหนด DSL สำหรับแอนิเมชัน

DSL อธิบายไฟล์ต้นฉบับแอนิเมชัน ส่วนคำขอ บริบท และไฟล์เล่นมีรูปแบบแยกกัน

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [พื้นฐาน DSL สำหรับแอนิเมชัน](../dsl-guide/) · [แก้ไขแอนิเมชันกล่องของขวัญ](../edit-motion/)

อิง KiwiBeat 0.1.0 และ `@galacean/dsl-ir` 1.0.0 ฟิลด์ที่มี `?` ละได้ ที่เหลือจำเป็น `[1..]` คืออาร์เรย์ที่ไม่ว่าง ใช้ตัวเลขจำกัดและฟิลด์ที่กำหนดไว้เท่านั้น

## องค์ประกอบและผืนผ้าใบ · meta

```text
Composition
  meta            Meta
  layers          (Layer | ParticleLayer)[1..]

Meta
  name            string
  width, height   number > 0  (px)
  duration        number > 0  (s)
  fps             number > 0  (frames/s)
  loop            boolean
  background_color?  Hex | null
```

ขนาดผืนงานต้องตรงกับคำขอ เวลาเป็นวินาที fps เป็นทศนิยมได้ ละพื้นหลังหรือใช้ null สีใช้ #RGB, #RRGGBB หรือ #RRGGBBAA

## เลเยอร์ · Layer

```text
id                string
name              string
type              "layer" | "text" | "null"
width, height     number >= 0  (px)
description
  self            string
  composite       string
parent?           string | null
children?         Layer[]
time_range?       [start, end]  (s)
position          Property<Vec3>
anchor            Static<Vec3>
rotation          Property<Vec3>
scale             Property<Vec3>
opacity           Property<Unit>

"layer"           + asset: Asset
"text"            + text: TextFields
"null"            —
```

ID ต้องไม่ซ้ำ ระบุคำอธิบายเลเยอร์เดี่ยวและรวมลูก ช่วงเวลาเริ่มต้นครอบคลุมทั้งงาน ขนาดภาพต้องเป็นบวก กลุ่มใช้สตริง `"null"`

ใส่ลูกใน `children` และ ID แม่ใน `parent` ห้ามวนเป็นวงหรืออ้าง ID ที่ไม่มี

## การแปลงและความทึบ

วัดจากมุมซ้ายบนไปทางขวาและลงล่าง ระบุตำแหน่งจุดยึดคงที่ในพิกัดของแม่ ค่า z เริ่มต้นสูงอยู่ด้านหน้า

หมุนเป็นองศา ขนาดเดิม [1,1,1] ตั้งความทึบแยกในแต่ละเลเยอร์ลูก

## คุณสมบัติและคีย์เฟรม

```text
Unit             number in [0, 1]
Vec3             [number, number, number]
Static<T>        { a: false, value: T }
Property<T>      Static<T> | { a: true, animation: Segment[1..] }

Segment
  t              [startTime, endTime]  (s)
  start, end     Vec3 | [Unit]
  easing         [x1, y1, x2, y2]
  out?, in?      Vec3  (position)
```

เลือกค่าคงที่หรือแอนิเมชัน ใช้ `0 ≤ t0 < t1 ≤ duration` เวลาและค่าตรงรอยต่อต้องตรงกัน

ค่า x ทั้งคู่ของเส้นเบซิเยร์อยู่ระหว่าง 0 ถึง 1 เฉพาะตำแหน่งใช้ระยะจากจุดเริ่ม `out` และจุดจบ `in` ได้

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

ความทึบคงที่เป็นตัวเลข ส่วนปลายช่วงเคลื่อนไหวเป็นอาร์เรย์สมาชิกเดียว

## รูปภาพ · Asset

```text
source = "user"
  url             string
  prompt          ""
  format?         ""

source = "llm_svg"
  format          "svg"
  svg             string
  prompt          string
  url?            "" | URL
```

คัดลอก `ctx/context.json` → `layers[].slot_url` ของแต่ละภาพตามต้นฉบับและรักษาสัดส่วน

ใช้ SVG คงที่ที่มีเนมสเปซ ขนาด และ viewBox ห้ามใช้สคริปต์ ลิงก์ภายนอก และแอนิเมชันภายใน

## รูปแบบข้อความ · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

จัดแนวตามเส้นฐานบรรทัดแรก `check` รวมฟิลด์ระดับเดียวไว้ใน `text` และลบ `line_height` อย่าใช้สองรูปแบบปนกัน

## อนุภาค · ParticleLayer

```text
id, name          string
type              "particle"
width, height     number > 0  (px)
description       { self: string, composite: string }
position          Static<Vec3>
particle.shape    object
particle.options
  maxCount        integer in [1, 16384]
  startLifetime   Expression  (s, > 0)
particle.emission
  rateOverTime    Expression  (/s, >= 0)
  bursts?         Burst[]

Expression        [0, n] | [4, [min, max]]
Burst
  time            number >= 0  (s)
  count           integer >= 0
  cycles?         integer >= 0
  interval?       number >= 0  (s)
```

คัดลอกจาก `ctx/context.json` ไว้ระดับบนสุด ตำแหน่งคือจุดกลาง คง `shape` เดิมและทำตาม `particle_contract.writable`

0 คือค่าคงที่ 4 คือช่วงสุ่มที่ min ≤ max อายุเป็นบวก อัตราไม่ติดลบ

เวลานับจากเริ่มทำงาน หนึ่งรอบปล่อยครั้งเดียว ศูนย์หรือละไว้จะทำซ้ำจนจบโดยมีช่วงห่างเป็นบวก ครั้งสุดท้ายต้องก่อนจบเลเยอร์

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

ปล่อยครั้งละ 20 อนุภาค 3 ครั้ง

## ตัวอย่างเต็ม

ผลตรวจ `title.json` ข้อความเลื่อนขึ้น 48 พิกเซลแล้วกลับที่เดิม

```json
{
  "meta": {
    "name": "Floating title", "width": 640, "height": 360,
    "duration": 2, "fps": 30, "loop": true
  },
  "layers": [{
    "id": "title", "name": "KiwiBeat", "type": "text",
    "parent": null, "children": [],
    "width": 320, "height": 80, "time_range": [0, 2],
    "description": {
      "self": "Green KiwiBeat title",
      "composite": "Green KiwiBeat title"
    },
    "text": {
      "content": "KiwiBeat", "font": "AlibabaPuHuiTi", "size": 64,
      "color": "#609321", "align": "center"
    },
    "anchor": { "a": false, "value": [0, 0, 0] },
    "position": {
      "a": true,
      "animation": [
        {
          "t": [0, 1], "start": [320, 224, 0], "end": [320, 176, 0],
          "easing": [0.45, 0, 0.55, 1]
        },
        {
          "t": [1, 2], "start": [320, 176, 0], "end": [320, 224, 0],
          "easing": [0.45, 0, 0.55, 1]
        }
      ]
    },
    "rotation": { "a": false, "value": [0, 0, 0] },
    "scale": { "a": false, "value": [1, 1, 1] },
    "opacity": { "a": false, "value": 1 }
  }]
}
```

## ตรวจสอบและวิเคราะห์

หลังติดตั้งให้ตรวจโครงสร้างในเครื่องจากรากโครงการ

```bash
python -m pip install "jsonschema>=4.18"
python - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = read("site/public/schemas/motion-dsl.schema.json")
Draft202012Validator(schema).validate(read("examples/motion-dsl/title.json"))
PY
```

ใช้ `check` ตรวจ ID ลำดับชั้น ความต่อเนื่อง ทรัพยากร และขีดจำกัดอนุภาค

เรียกใช้คำสั่งสำหรับ `title.json` ใน[พื้นฐาน DSL สำหรับแอนิเมชัน](../dsl-guide/) เปรียบเทียบ `out/title/final.json` กับไฟล์ต้นฉบับ แล้วเปิด `out/title/preview/index.html`

- ค่า `[1, 3]` ใน `position.animation[1].t` ผ่านการตรวจสคีมาแต่เกินระยะเวลา 2 วินาที `check` จึงคืนค่า `MODEL_RESULT_INVALID` ให้เปลี่ยนกลับเป็น `[1, 2]`
- หากเปลี่ยนเฉพาะค่า y เริ่มต้นของช่วงที่สองเป็น 175 ตำแหน่งจะกระโดด ที่ 30 fps คำสั่ง `check` จะแทรกเฟรมเชื่อมหนึ่งเฟรม ให้แก้ค่าทั้งสองด้านของรอยต่อพร้อมกัน

[คู่มือ CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
