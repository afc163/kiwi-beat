# مقدمة إلى لغة الحركة DSL

يستخدم KiwiBeat لغة متخصصة لوصف الحركة (DSL) تتيح لك وللذكاء الاصطناعي تعديل الملف نفسه. يصف JSON اللوحة والطبقات والتغيّر مع الزمن. يمكنك ضبط السقوط والانضغاط والارتداد كلًّا على حدة.

## من الطلب إلى العرض

يقرأ `prepare` ملف `request.json` ويكتب القواعد في `ctx/system_prompt.md`. يتحقق `check` من مسودة النموذج أو البرنامج وفق السياق، ثم يصدّر `convert` عبر Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## اللوحة والطبقات

### meta

الاسم والأبعاد بالبكسل والمدة `duration` بالثواني وعدد الإطارات في الثانية `fps` والتكرار `loop`.

### layers[]

معرّف `id` فريد واسم وأبعاد ووصف ونطاق زمني `time_range` بالثواني. تشير `layer` إلى صورة و`text` إلى نص و`null` إلى مجموعة.

### parent · children

ضع الطبقة ضمن `children` واضبط `parent` على معرّف المجموعة. في مثال [`celebration-gift`](../getting-started/) تضبط مجموعة `cta` حجم الزر ونصه معًا.

### position · anchor

موضع نقطة الارتكاز ضمن إحداثيات الأب. تظهر الطبقة ذات قيمة z الابتدائية الأعلى في المقدمة ضمن المجموعة. ثبّت نقطة الارتكاز محليًا.

### rotation · scale · opacity

الدوران بالدرجات و`[1, 1, 1]` للحجم الأصلي. اضبط العتامة من 0 إلى 1 لكل طبقة فرعية.

## قراءة مقطع تغيير الحجم

تستخدم الخاصية الثابتة `a: false` و`value`. نقطة الارتكاز وسط الحافة السفلى للعلبة ذات الأبعاد 377 × 392 بكسل.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

تستخدم الحركة `a: true` ومصفوفة `animation`. هذا مقطع `gift.scale.animation[2]` من طبقة `gift` في الصفحة الرئيسية.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

يحدد `t` الزمن بالثواني. خلال 80 ملي ثانية يتغير العرض من 94٪ إلى 108٪ والارتفاع من 107٪ إلى 92٪. يحدد `easing` نقطتي التحكم في منحنى بيزيه التكعيبي.

## التحقق وإعادة الاستخدام

صِل المقاطع دون فجوات. ما دامت الطبقة مرئية يجب أن يساوي `end` قيمة `start` التالية. انسخ روابط الصور من `ctx/context.json` → `layers[].slot_url`. أبقِ الجسيمات في المستوى الأعلى والتزم بحدود `particle_contract.writable`.

احتفظ بملف DSL و`ctx/` والمواد الأصلية للتعديل لاحقًا. يمكنك استخدام أدوات التحقق أدناه.

## تشغيل ملف DSL كامل

بعد التثبيت في [البدء](../getting-started/) افتح [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). ترتفع طبقة النص الوحيدة 48 بكسل حين تتغير قيمة y في `position.animation` من 224 إلى 176 في ثانية ثم تعود في الثانية التالية.

نفّذ الأوامر من جذر المستودع دون صور أو مفتاح نموذج وافتح `out/title/preview/index.html`. لزيادة الارتفاع استبدل `176` في الموضعين في نسخة من الملف بالقيمة `144` ثم أعد التحقق والتصدير.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[مواصفات لغة الحركة DSL](../motion-dsl/) · [عدّل حركة الهدية](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
