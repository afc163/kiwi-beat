# Создание и правка

## Agent Skill

[Установить Skill и посмотреть ночной заезд за один запрос](../getting-started/)

Скопируйте `skills/kiwi-beat` или создайте ссылку по одному из путей ниже. Агент пишет DSL. Локальная CLI только готовит контекст, проверяет черновик и экспортирует предпросмотр, поэтому отдельный ключ модели ей не нужен.

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> Анимируй подарок в KiwiBeat с циклом в четыре секунды. При приземлении коробка подпрыгивает, позади падает конфетти. Покажи кнопку в конце и экспортируй предпросмотр.

[Слои изображения](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

Для модели с API, совместимым с OpenAI, задайте следующие переменные окружения в терминале. Передавайте ключ только через окружение. Пример создаёт баннер по тексту.

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## Замена изображения и изменение длительности

Сначала запустите пример с подарком из раздела «[Начало работы](../getting-started/)». В обоих запросах `base_dsl` указывает на `out/celebration-gift/final.json`.

`replacement_assets` заменяет изображение `gift`, а `meta_overrides` задаёт длительность 3 с. В этом запросе нет `edit_instruction`, поэтому `prepare` возвращает `code_only: true`. Запустите `check` без `--input`.

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## Правка одного слоя

`target_layers` ограничивает правку слоем `gift`. По инструкции `edit_instruction` скрипт меняет масштаб, чтобы новое крупное изображение поместилось в прежние границы. `meta_overrides` увеличивает длительность до 5 с.

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [Справка по CLI](../cli/)
