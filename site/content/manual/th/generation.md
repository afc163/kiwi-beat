# สร้างและแก้ไข

## Agent Skill

[ติดตั้งสกิลและดูตัวอย่างแอนิเมชันรถสปอร์ตสไตล์พิกเซลด้วยพรอมต์เดียว](../getting-started/)

คัดลอกหรือสร้างลิงก์ `skills/kiwi-beat` ไปยังพาธใดพาธหนึ่งด้านล่าง เอเจนต์เขียนโค้ดเป็นผู้เขียน DSL ส่วน CLI ในเครื่องทำหน้าที่เตรียมบริบท ตรวจสอบฉบับร่าง และส่งออกหน้าตัวอย่าง จึงไม่ต้องใช้คีย์โมเดลแยกต่างหาก

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> ใช้ KiwiBeat ทำให้กล่องของขวัญเคลื่อนไหววนซ้ำสี่วินาที ให้กล่องเด้งเมื่อถึงพื้น มีเศษกระดาษโปรยด้านหลัง แสดงปุ่มเป็นอย่างสุดท้ายแล้วส่งออกตัวอย่าง

[เลเยอร์ภาพ](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

สำหรับโมเดลที่รองรับ API ของ OpenAI ให้ตั้งค่าตัวแปรสภาพแวดล้อมต่อไปนี้ในเทอร์มินัล ส่งคีย์ผ่านตัวแปรเท่านั้น ตัวอย่างนี้สร้างแบนเนอร์จากข้อความ

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## เปลี่ยนภาพและระยะเวลา

เรียกใช้ตัวอย่างกล่องของขวัญในหัวข้อ[เริ่มต้น](../getting-started/)ก่อน ทั้งสองคำขอระบุ `out/celebration-gift/final.json` ใน `base_dsl`

`replacement_assets` เปลี่ยนรูป `gift` และ `meta_overrides` กำหนดความยาวรวมเป็น 3 วินาที คำขอนี้ไม่มี `edit_instruction` จึงได้ `code_only: true` จาก `prepare` ให้เรียก `check` โดยละ `--input`

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## ปรับเฉพาะเลเยอร์ที่เลือก

`target_layers` จำกัดการแก้ไขไว้ที่ `gift` สคริปต์ปรับขนาดตาม `edit_instruction` ให้รูปใหม่ที่ใหญ่กว่าพอดีกับพื้นที่เดิม และ `meta_overrides` ขยายเวลาเป็น 5 วินาที

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [คู่มือ CLI](../cli/)
