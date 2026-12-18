# دليل الأوامر

| الأمر | الغرض | الوسائط الأساسية | المخرجات |
| --- | --- | --- | --- |
| `kiwibeat split` | فصل الصورة وإنشاء الطلب | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | قياس الطبقات وحفظ التعليمات | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | وصف الطبقات بنموذج رؤية | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | إنشاء DSL والتحقق منه بنموذج | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | فحص البنية والتخطيط والترتيب والجسيمات | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | تصدير JSON والمعاينة | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | عرض إعدادات الجسيمات أو تصديرها | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

يحفظ `generate --debug` الملفات الوسيطة. قد يحوّل `check --final` بعض الأخطاء إلى تحذيرات في المحاولة الأخيرة. راجع `warnings`.

يتخطى `--no-bridge` تحقق Design Bridge مع `check` و`generate`. يصدّر `convert --formats ge` صيغة Galacean Effects فقط، ويحذف `--no-preview` صفحة HTML من المخرجات.

[طبقات الصورة](../layers/) · [الإنشاء والتعديل](../generation/)

## ملخصات الطبقات

بعد `prepare` يمكنك تشغيل `kiwibeat enrich --context out/celebration-gift/ctx`. يرسل الأمر صور الطبقات إلى نموذج الرؤية ويحدّث السياق والتعليمات في المجلد نفسه. يعرض `summaries` عدد الملخصات و`failed` فهارس الطبقات التي فشل تلخيصها.

## إعدادات الجسيمات الجاهزة

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

يعرض `show` الإعدادات وينشئ `request` قالب طلب. أضف صورة واحدة على الأقل إلى `layer_urls` قبل تشغيل `prepare`. ينسخ `export` المشهد والأنسجة لتعديلها.

## متغيرات البيئة

| الغرض | المتغير | البديل |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| ملخصات الطبقات | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| ملخصات الطبقات | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| ملخصات الطبقات | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| فصل الصور (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| فصل الصور | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| الغرض | المتغير |
| --- | --- |
| النماذج البديلة | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| طلبات النموذج (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| طلبات النموذج · القيم الافتراضية | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| المهل بالثواني · القيم الافتراضية | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## النتائج ورموز الخروج

تُطبع النتائج بصيغة JSON على المخرج القياسي. رمز الخروج `0` للنجاح و`1` للفشل و`2` لاستخدام الأمر بشكل خاطئ.

اقرأ `error_message` أولًا. يعرض `bridge.errors` إن وُجد معرّفات الطبقات ومسارات الحقول. يحتوي `model_feedback` على تعليمات بالصينية للمحاولة التالية للنموذج. في البرامج استخدم `error_code` و`error_stage` و`retryable` عند توفرها.

مقتطفان من نتيجة `check` لملف `title.json`، أولًا دون تعديل ثم بعد ضبط نهاية المقطع الأخير على 3 ثوانٍ.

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

## استكشاف الأخطاء

| `error_code` | ما يجب التحقق منه |
| --- | --- |
| `INVALID_REQUEST` | تحقق من حقول الطلب ومعرّفات الطبقات ومسارات الإخراج. |
| `IMAGE_RESOURCE_FAILED` | تحقق من المسارات بالنسبة إلى مجلد `request.json` ومن إمكانية الوصول إلى الروابط البعيدة. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | تحقق من عنوان الخدمة والمفتاح واسم النموذج. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | راجع `retryable` وانتظر قبل إعادة المحاولة. |
| `MODEL_RESULT_INVALID` | صحّح الطبقة أو الفترة في المسودة وأعد تشغيل `check`. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

تعني `bridge.checked == false` أن فحص Design Bridge لم يُنفذ. تحقق من Node.js وحزم `bridge/` وحدد المسار المطلق في `KIWIBEAT_BRIDGE_DIR` عند الحاجة.

### Galacean Effects

يبحث `convert` عن `context.json` بجانب ملف الإدخال. حدّد أي موقع آخر باستخدام `--context`.

يعرض `particles.bound` الارتباطات و`particles.unbound` الطبقات التي لا مصدر لها.

يعرض Galacean Effects وحده الجسيمات. إذا لم ترتبط طبقة بمصدر يشرح `skipped.ge` سبب تخطي تصدير GE. حدّد المشهد المخصص عبر `--particle-source`.

يربط مثال الهدية أربع طبقات من الجسيمات. هذا أول ارتباط في مخرجات `convert`.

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
