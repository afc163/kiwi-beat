# Справка по CLI

| Команда | Назначение | Основные аргументы | Вывод |
| --- | --- | --- | --- |
| `kiwibeat split` | Разделить изображение и создать запрос | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Измерить слои и сохранить инструкции | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Добавить описания с помощью модели зрения | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Создать и проверить DSL с помощью модели | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Проверить синтаксис, размещение, порядок и частицы | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Экспортировать JSON и предпросмотр | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Показать или экспортировать настройки частиц | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` сохраняет промежуточные файлы. На последней попытке `check --final` может заменить часть ошибок предупреждениями. Проверьте `warnings`.

Параметр `--no-bridge` отключает проверку Design Bridge в `check` и `generate`. `convert --formats ge` экспортирует только Galacean Effects. `--no-preview` отключает создание HTML.

[Слои изображения](../layers/) · [Создание и правка](../generation/)

## Описания слоёв

После `prepare` можно запустить `kiwibeat enrich --context out/celebration-gift/ctx`. Команда отправит изображения модели компьютерного зрения и обновит контекст и подсказки на месте. В `summaries` указано число описаний, в `failed` — индексы слоёв с ошибками.

## Пресеты частиц

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` показывает настройки, `request` создаёт шаблон запроса. До запуска `prepare` добавьте в `layer_urls` хотя бы одно изображение. `export` копирует сцену и текстуры для правки.

## Переменные окружения

| Назначение | Переменная | Замена |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Описания слоёв | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Описания слоёв | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Описания слоёв | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Разделение изображения (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Разделение изображения | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Назначение | Переменная |
| --- | --- |
| Запасные модели | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Запросы к модели (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Запросы к модели · Значения по умолчанию | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Ограничения времени (секунды) · Значения по умолчанию | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Результаты и коды выхода

Команды выводят JSON в stdout. Код выхода `0` означает успех, `1` — сбой, `2` — неверный вызов CLI.

Сначала прочитайте `error_message`. Если есть `bridge.errors`, найдите там ID слоя и путь к полю. `model_feedback` содержит инструкции на китайском для следующей попытки модели. В скриптах используйте `error_code`, `error_stage` и `retryable`, если они есть.

Фрагменты вывода `check` для `title.json` до и после переноса конца последнего отрезка на отметку 3 с.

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

## Устранение ошибок

| `error_code` | Что проверить |
| --- | --- |
| `INVALID_REQUEST` | Проверьте поля запроса, ID слоёв и пути вывода. |
| `IMAGE_RESOURCE_FAILED` | Проверьте пути относительно `request.json` и доступность удалённых URL. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Проверьте адрес API, ключ и название модели. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Проверьте `retryable` и подождите перед повтором. |
| `MODEL_RESULT_INVALID` | Исправьте слой или интервал в черновике и повторите `check`. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` означает, что проверка Design Bridge пропущена. Проверьте Node.js и зависимости в `bridge/`. При необходимости задайте абсолютный путь в `KIWIBEAT_BRIDGE_DIR`.

### Galacean Effects

`convert` ищет `context.json` рядом с входным файлом. Другой путь укажите через `--context`.

В `particles.bound` перечислены привязки, в `particles.unbound` — слои без источника.

Частицы видны только в Galacean Effects. Если слой не привязан, `skipped.ge` объясняет, почему пропущен экспорт GE. Свою сцену укажите через `--particle-source`.

В примере с подарком привязаны четыре слоя частиц. Ниже показана первая привязка из вывода `convert`.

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
