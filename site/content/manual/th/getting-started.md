# เริ่มต้น

## ติดตั้งในเครื่อง

ใช้ Python 3.9+ และ Node.js 20.19+ แนะนำให้ใช้สภาพแวดล้อมเสมือน เรียกใช้คำสั่งต่อไปนี้จากโฟลเดอร์หลักของโครงการ

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## กล่องของขวัญ

สร้างลูปสี่วินาทีโดยให้ `prepare` วัดขนาดเลเยอร์ของขวัญและ `make_raw.py` เขียน DSL โดยไม่ใช้โมเดลหรือคีย์ API

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

เปิด `out/celebration-gift/preview/index.html` แล้วเปรียบเทียบแสงวาบตอนกล่องตกถึงพื้นในเครื่องเล่นทั้งสอง เก็บ `final.json` และ `ctx/` ไว้

[เรียกใช้ตัวอย่าง](../examples/) · [เลเยอร์ภาพ](../layers/) · [สร้างและแก้ไข](../generation/) · [แก้ไขแอนิเมชันกล่องของขวัญ](../edit-motion/) · [คู่มือ CLI](../cli/)
