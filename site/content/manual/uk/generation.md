# Створення й редагування

## Agent Skill

[Установити Skill і переглянути нічний заїзд за один запит](../getting-started/)

Скопіюйте `skills/kiwi-beat` або створіть посилання за одним зі шляхів нижче. Агент пише DSL. Локальна CLI лише готує контекст, перевіряє чернетку й експортує попередній перегляд, тому їй не потрібен окремий ключ моделі.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Анімуй подарунок у KiwiBeat з циклом у чотири секунди. Нехай коробка підстрибне під час приземлення, а позаду падає конфеті. Покажи кнопку наприкінці та експортуй попередній перегляд.

[Шари зображення](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Для моделі з API, сумісним з OpenAI, задайте такі змінні середовища в терміналі. Передавайте ключ лише через середовище. Приклад створює банер за текстом.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Заміна зображення та зміна тривалості

Спочатку запустіть приклад із подарунком із розділу «[Початок роботи](../getting-started/)». В обох запитах `base_dsl` указує на `out/celebration-gift/final.json`.

`replacement_assets` замінює зображення `gift`, а `meta_overrides` задає тривалість 3 с. У цьому запиті немає `edit_instruction`, тому `prepare` повертає `code_only: true`. Запустіть `check` без `--input`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Редагування одного шару

`target_layers` обмежує редагування шаром `gift`. За вказівкою `edit_instruction` скрипт змінює масштаб, щоб більше зображення вмістилося в попередні межі. `meta_overrides` збільшує тривалість до 5 с.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [Довідка з CLI](../cli/)
