# الإنشاء والتعديل

## Agent Skill

[ثبّت المهارة وعاين حركة السيارة الرياضية بأسلوب فن البكسل بطلب واحد](../getting-started/)

انسخ مجلد `skills/kiwi-beat` أو اربطه بأحد المسارين التاليين. يكتب وكيل البرمجة ملف DSL. تقتصر مهام واجهة الأوامر المحلية على إعداد السياق والتحقق من المسودة وتصدير المعاينة، لذا لا تحتاج إلى مفتاح إضافي للنموذج.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> استخدم KiwiBeat لتحريك الهدية في حلقة من أربع ثوانٍ. اجعلها ترتد عند الهبوط وتتساقط القصاصات خلفها ثم أظهر الزر في النهاية وصدّر المعاينة.

[طبقات الصورة](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

لاستخدام نموذج متوافق مع OpenAI اضبط متغيرات البيئة التالية في الطرفية. مرّر المفتاح عبر البيئة فقط. ينشئ المثال إعلانًا من نص.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## تبديل الصورة وتغيير المدة

شغّل أولًا مثال الهدية في قسم [البدء](../getting-started/). يشير `base_dsl` في كلا الطلبين إلى `out/celebration-gift/final.json`.

يبدّل `replacement_assets` صورة `gift` ويضبط `meta_overrides` المدة الكلية على 3 ثوانٍ. لغياب `edit_instruction` هنا يعيد `prepare` النتيجة `code_only: true`. احذف `--input` عند تشغيل `check`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## تعديل طبقة واحدة

يحصر `target_layers` التعديل في `gift`. يضبط البرنامج المقياس وفق `edit_instruction` لتناسب الصورة الأكبر المساحة الأصلية. يمدد `meta_overrides` المدة إلى 5 ثوانٍ.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [دليل الأوامر](../cli/)
