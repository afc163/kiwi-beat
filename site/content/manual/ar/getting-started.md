# البدء

## ثبّت المهارة وأنشئ أول حركة بطلب واحد

أرسل الطلب التالي إلى Codex أو Claude Code أو أي وكيل برمجة يمكنه الاتصال بالإنترنت وتشغيل الأوامر محليًا. لا تحتاج إلى تجهيز صور أو إعداد مفتاح API إضافي.

```plaintext
استنسخ المستودع https://github.com/galacean/kiwi-beat وثبّت مهارة kiwi-beat وواجهة سطر الأوامر CLI وجسر التحويل، ثم شغّل المثال examples/neon-drive لإنشاء مشهد متحرك بأسلوب فن البكسل لسيارة رياضية تنطلق ليلًا في حلقة مدتها أربع ثوانٍ، وتحقّق من النتيجة وافتح صفحة المعاينة وأخبرني بمسار الملف.
```

إذا لم تُفتح المعاينة تلقائيًا، فافتح ملف `preview/index.html` في المتصفح باستخدام المسار الذي أعطاك إياه الوكيل.

![سيارة رياضية بأضواء نيون مرسومة بأسلوب فن البكسل تتسارع عبر المدينة عند الغروب، ويخرج من عادمها لهب أزرق ساطع بينما تمرّ المشاهد القريبة والبعيدة بسرعات مختلفة](./neon-drive.webp)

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
