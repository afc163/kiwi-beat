# คู่มือ CLI

| คำสั่ง | หน้าที่ | อาร์กิวเมนต์หลัก | ผลลัพธ์ |
| --- | --- | --- | --- |
| `kiwibeat split` | แยกภาพและสร้างคำขอ | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | วัดเลเยอร์และบันทึกคำสั่ง | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | ใช้โมเดลภาพเพิ่มคำอธิบาย | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | ใช้โมเดลสร้างและตรวจสอบ DSL | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | ตรวจสอบไวยากรณ์ ตำแหน่ง ลำดับและอนุภาค | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | ส่งออก JSON และตัวอย่าง | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | ดูหรือส่งออกค่าตั้งล่วงหน้าของอนุภาค | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` บันทึกไฟล์ระหว่างประมวลผล ในการลองครั้งสุดท้าย `check --final` อาจเปลี่ยนข้อผิดพลาดบางอย่างเป็นคำเตือน ให้ตรวจ `warnings`

ใช้ `--no-bridge` กับ `check` และ `generate` เพื่อข้ามการตรวจด้วย Design Bridge ใช้ `convert --formats ge` เพื่อส่งออกเฉพาะ Galacean Effects และ `--no-preview` เพื่อข้ามการสร้างหน้า HTML

[เลเยอร์ภาพ](../layers/) · [สร้างและแก้ไข](../generation/)

## สรุปเลเยอร์

หลัง `prepare` คุณเลือกเรียก `kiwibeat enrich --context out/celebration-gift/ctx` ได้ คำสั่งนี้ส่งภาพเลเยอร์ให้โมเดลวิเคราะห์ภาพและอัปเดตบริบทกับพรอมต์ในไฟล์เดิม `summaries` คือจำนวนสรุป ส่วน `failed` ระบุดัชนีเลเยอร์ที่สรุปไม่สำเร็จ

## พรีเซ็ตอนุภาค

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` แสดงการตั้งค่า ส่วน `request` สร้างแม่แบบคำขอ เพิ่มรูปอย่างน้อยหนึ่งรูปใน `layer_urls` ก่อนเรียก `prepare` ใช้ `export` เพื่อคัดลอกฉากและพื้นผิวไปแก้ไข

## ตัวแปรสภาพแวดล้อม

| หน้าที่ | ตัวแปร | ค่าที่ใช้แทน |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| สรุปเลเยอร์ | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| สรุปเลเยอร์ | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| สรุปเลเยอร์ | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| แยกภาพ (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| แยกภาพ | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| หน้าที่ | ตัวแปร |
| --- | --- |
| โมเดลสำรอง | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| คำขอไปยังโมเดล (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| คำขอไปยังโมเดล · ค่าเริ่มต้น | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| ขีดจำกัดเวลา (วินาที) · ค่าเริ่มต้น | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## ผลลัพธ์และรหัสออก

คำสั่งแสดง JSON ทางเอาต์พุตมาตรฐาน รหัส `0` หมายถึงสำเร็จ `1` หมายถึงทำงานล้มเหลว และ `2` หมายถึงใช้คำสั่งผิด

อ่าน `error_message` ก่อน หากมี `bridge.errors` ให้ดู ID เลเยอร์และพาธของฟิลด์ ส่วน `model_feedback` เป็นคำแนะนำภาษาจีนสำหรับให้โมเดลลองใหม่ ในสคริปต์ให้ใช้ `error_code`, `error_stage` และ `retryable` เมื่อมีค่าเหล่านี้

ตัวอย่างผลลัพธ์บางส่วนจาก `check` สำหรับ `title.json` ก่อนและหลังเปลี่ยนเวลาสิ้นสุดของช่วงสุดท้ายเป็น 3 วินาที

```json
{"ok": true, "pipeline": "text_only", "warnings": [], "bridge": {"checked": true, "warnings": []}}
```

```json
{
  "ok": false,
  "error_code": "MODEL_RESULT_INVALID",
  "error_stage": "result_validation",
  "retryable": true,
  "error_message": "layer title position.animation[1].t=[1, 3] is outside [0,2]",
  "model_feedback": "图层 title 的 position.animation[1].t=[1, 3] 超出 [0,2]"
}
```

## การแก้ปัญหา

| `error_code` | สิ่งที่ควรตรวจสอบ |
| --- | --- |
| `INVALID_REQUEST` | ตรวจฟิลด์คำขอ ID เลเยอร์ และพาธเอาต์พุต |
| `IMAGE_RESOURCE_FAILED` | ตรวจพาธเทียบกับโฟลเดอร์ของ `request.json` และตรวจว่าเปิด URL ภายนอกได้ |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | ตรวจปลายทาง API คีย์ และชื่อโมเดล |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | ตรวจ `retryable` แล้วรอก่อนลองใหม่ |
| `MODEL_RESULT_INVALID` | แก้เลเยอร์หรือช่วงเวลาที่มีปัญหาในฉบับร่าง แล้วเรียก `check` อีกครั้ง |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` หมายถึงข้ามการตรวจสอบด้วย Design Bridge ตรวจสอบ Node.js และแพ็กเกจใน `bridge/` หากจำเป็นให้กำหนดพาธเต็มใน `KIWIBEAT_BRIDGE_DIR`

### Galacean Effects

`convert` ค้นหา `context.json` ในโฟลเดอร์เดียวกับไฟล์นำเข้า หากอยู่ที่อื่นให้ระบุด้วย `--context`

`particles.bound` แสดงรายการที่ผูกแล้ว ส่วน `particles.unbound` แสดงเลเยอร์ที่ไม่มีแหล่งข้อมูล

เฉพาะ Galacean Effects ที่แสดงอนุภาค หากมีเลเยอร์ที่ไม่ได้ผูกกับแหล่งข้อมูล `skipped.ge` จะบอกเหตุผลที่ข้ามการส่งออก GE ใช้ `--particle-source` เพื่อระบุฉากที่กำหนดเอง

ตัวอย่างกล่องของขวัญผูกเลเยอร์อนุภาคสี่เลเยอร์ ด้านล่างคือรายการแรกจากผลลัพธ์ของ `convert`

```json
{
  "ok": true,
  "skipped": {},
  "particles": {
    "bound": [{
      "layer": "kb_confetti_ribbons",
      "source": "preset confetti",
      "origin": "context",
      "ge_item": "kb-confetti-item-ribbons"
    }],
    "unbound": []
  }
}
```

[error-codes.md](https://github.com/galacean/kiwi-beat/blob/main/docs/error-codes.md) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md)
