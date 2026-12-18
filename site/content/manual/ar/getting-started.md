# البدء

## التثبيت المحلي

استخدم Python 3.9 أو أحدث وNode.js 20.19 أو أحدث. نوصي ببيئة افتراضية. شغّل الأوامر التالية من جذر المستودع.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## هدية احتفالية

أنشئ حركة تتكرر كل أربع ثوانٍ. يقيس `prepare` طبقات الهدية ويكتب `make_raw.py` ملف DSL دون نموذج أو مفتاح API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

افتح `out/celebration-gift/preview/index.html` وقارن الوميض لحظة الهبوط في المشغّلين. احتفظ بملف `final.json` ومجلد `ctx/`.

[تشغيل الأمثلة](../examples/) · [طبقات الصورة](../layers/) · [الإنشاء والتعديل](../generation/) · [عدّل حركة الهدية](../edit-motion/) · [دليل الأوامر](../cli/)
