# عدّل حركة الهدية

عدّل انضغاط الهدية فقط مع الحفاظ على التوقيت والزر والجسيمات. لا تحتاج إلى مفتاح نموذج.

نفّذ مثال الهدية في [البدء](../getting-started/). من جذر المستودع اقرأ `out/celebration-gift/raw.json` واحفظ نسخة جديدة.

## تعديل الإطار الرئيسي المشترك

تهبط العلبة عند 0.45 ثانية وتنضغط عند 0.53 وترتد عند 0.63. اضبط `end` و`start` التالي عند 0.53 على `[1.20, 0.80, 1]`. يوضح الرسم أدناه تغيّر الحجم فقط. يمثل الخط المتقطع الحجم الأصلي والمعيّن نقطة الارتكاز.

![انضغاط بنسبة 8٪ و20٪ عند 0.53 ثانية حول نقطة ارتكاز ثابتة](./gift-scale.webp)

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

## التحقق والتصدير

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

تأكد من أن قيمتَي `ok` و`bridge.checked` هما `true`. إذا فشل التحقق فقارن التوقيت والمقياس على جانبي الإطار الرئيسي المشترك. راجع [دليل الأوامر](../cli/).

## مقارنة المعاينتين

افتح `out/celebration-gift/preview/index.html` و`out/celebration-gift/edited-preview/index.html`. تنضغط العلبة أكثر ثم تتطابق الأبعاد عند 0.63 ثانية. تظل المدة أربع ثوانٍ.

[مواصفات لغة الحركة DSL](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
