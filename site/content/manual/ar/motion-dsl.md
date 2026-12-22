# مواصفات لغة الحركة DSL

تصف لغة الحركة ملف المصدر. للطلب والسياق وملفات العرض صيغ مستقلة.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [مقدمة إلى لغة الحركة DSL](../dsl-guide/) · [عدّل حركة الهدية](../edit-motion/)

وفق KiwiBeat 0.1.0 و`@galacean/dsl-ir` 1.0.0. الحقول المميزة بعلامة `?` اختيارية والبقية مطلوبة. تشير `[1..]` إلى مصفوفة غير فارغة. استخدم أرقامًا منتهية والحقول المعرّفة فقط.

## التكوين واللوحة · meta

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

طابق أبعاد اللوحة مع الطلب. الوقت بالثواني ومعدل الإطارات يقبل الكسور. الخلفية اختيارية أو null. صيغ الألوان هي `#RGB` و`#RRGGBB` و`#RRGGBBAA`.

## الطبقات · Layer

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

معرّف فريد ووصف للطبقة وحدها ومع أبنائها. المدة الافتراضية كامل المشهد. أبعاد الصورة موجبة ونوع المجموعة هو النص `"null"`.

ضع الأبناء في `children` ومعرّف الأب في `parent`. تجنّب الحلقات والمراجع المفقودة.

## التحويلات والعتامة

يبدأ القياس من أعلى اليسار باتجاه اليمين والأسفل. يحدد الموضع مكان الارتكاز الثابت ضمن الأب. تتقدم الطبقة ذات قيمة z الأولية الأعلى.

الدوران بالدرجات والمقياس الأصلي `[1,1,1]`. حدّد العتامة لكل ابن.

## الخصائص والإطارات الرئيسية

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

اختر قيمة ثابتة أو حركة. التزم بـ `0 ≤ t0 < t1 ≤ duration` ووحّد الوقت والقيمة عند التقاء المقاطع.

قيمتا x في منحنى بيزيه بين 0 و1. الموضع وحده يقبل إزاحة من البداية `out` ومن النهاية `in`.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

العتامة الثابتة عدد وأطراف الحركة مصفوفات بعنصر واحد.

## الصور · Asset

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

انسخ كل `ctx/context.json` → `layers[].slot_url` كما هو وحافظ على النسب.

استخدم SVG ثابتًا مع نطاق أسماء وأبعاد وviewBox. استبعد البرامج النصية والروابط الخارجية والحركة المضمّنة.

## تنسيق النص · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

حاذِ النص على خط الأساس الأول. يجمع `check` الحقول المباشرة داخل `text` ويحذف `line_height`. لا تخلط الصيغتين.

## الجسيمات · ParticleLayer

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

انسخ من `ctx/context.json` إلى الجذر. الموضع يمثل المركز. احتفظ بـ `shape` كما هو والتزم بـ `particle_contract.writable`.

0 يعني ثابتًا و4 نطاقًا عشوائيًا حيث `min ≤ max`. العمر موجب ومعدل الانبعاث غير سالب.

يبدأ الوقت من التنشيط. دورة واحدة تعني دفعة واحدة. الصفر أو الغياب يعني التكرار حتى النهاية بفاصل موجب. يجب أن تسبق الدفعة الأخيرة نهاية الطبقة.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

ثلاث دفعات من 20 جسيمًا.

## مثال كامل

نتيجة التحقق من `title.json`. يرتفع العنوان 48 بكسل ثم يعود.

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

## التحقق والتشخيص

تحقق من البنية محليًا بعد التثبيت من جذر المستودع.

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

استخدم `check` لفحص المعرّفات والتسلسل واستمرارية الحركة والموارد وحدود الجسيمات.

نفّذ أوامر `title.json` في [مقدمة إلى لغة الحركة DSL](../dsl-guide/). قارن `out/title/final.json` بالمدخل وافتح `out/title/preview/index.html`.

- توافق القيمة `[1, 3]` في `position.animation[1].t` المخطط لكنها تتجاوز مدة الثانيتين. يعيد `check` الرمز `MODEL_RESULT_INVALID`. أعد القيمة إلى `[1, 2]`.
- تغيير قيمة y في بداية المقطع الثاني وحدها إلى 175 يسبب قفزة. عند 30 إطارًا في الثانية يضيف `check` إطارًا انتقاليًا. عدّل القيمتين عند نقطة الالتقاء معًا.

[دليل الأوامر](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
