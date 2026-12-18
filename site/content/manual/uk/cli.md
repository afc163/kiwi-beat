# Довідка з CLI

| Команда | Призначення | Основні аргументи | Виведення |
| --- | --- | --- | --- |
| `kiwibeat split` | Розділити зображення та створити запит | `--image poster.jpg --out out/split` · `--from-layers DIR` / `--provider ming` · `--text TEXT` · `--preset ID` | `layers/`, `request.json` |
| `kiwibeat prepare` | Виміряти шари й зберегти інструкції | `--request request.json --out ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat enrich` | Додати описи за допомогою моделі зору | `--context ctx` | `context.json`, `system_prompt.md`, `user_message.md` |
| `kiwibeat generate` | Створити й перевірити DSL за допомогою моделі | `--request request.json --out out/run` · `--debug` | `dsl.json`, `result.json`, `context.json` |
| `kiwibeat check` | Перевірити синтаксис, розміщення, порядок і частинки | `--context ctx --input raw.json --output final.json` · `--final` | `final.json` |
| `kiwibeat convert` | Експортувати JSON і попередній перегляд | `--input final.json --out preview` · `--context ctx` · `--serve` | `lottie.json`, `ge.json`, `index.html` |
| `kiwibeat presets` | Показати або експортувати налаштування частинок | `list` / `show` / `request` / `export` | `JSON`, `request.json`, `preset.json`, `source.ge.json`, `textures/` |

```bash
kiwibeat --help
kiwibeat convert --help
```

`generate --debug` зберігає проміжні файли. За останньої спроби `check --final` може замінити частину помилок попередженнями. Перевірте `warnings`.

Параметр `--no-bridge` вимикає перевірку Design Bridge у `check` і `generate`. `convert --formats ge` експортує лише Galacean Effects. `--no-preview` вимикає створення HTML.

[Шари зображення](../layers/) · [Створення й редагування](../generation/)

## Описи шарів

Після `prepare` можна запустити `kiwibeat enrich --context out/celebration-gift/ctx`. Команда надішле зображення моделі комп’ютерного зору й оновить контекст і підказки на місці. У `summaries` вказано кількість описів, а у `failed` — індекси шарів з помилками.

## Пресети частинок

```bash
kiwibeat presets list
kiwibeat presets show sparkle_burst
mkdir -p out
kiwibeat presets request confetti sparkle_burst --canvas 864 1152 --text "Celebrate" --out out/presets.json
kiwibeat presets export sparkle_burst --out out/sparkle
```

`show` показує налаштування, `request` створює шаблон запиту. До запуску `prepare` додайте в `layer_urls` хоча б одне зображення. `export` копіює сцену й текстури для редагування.

## Змінні середовища

| Призначення | Змінна | Запасне значення |
| --- | --- | --- |
| `generate` | `KIWIBEAT_LLM_BASE_URL` | `OPENAI_BASE_URL` |
| `generate` | `KIWIBEAT_LLM_API_KEY` | `OPENAI_API_KEY` |
| `generate` | `KIWIBEAT_MODEL` | — |
| Описи шарів | `KIWIBEAT_VISION_BASE_URL` | `KIWIBEAT_LLM_BASE_URL` |
| Описи шарів | `KIWIBEAT_VISION_API_KEY` | `KIWIBEAT_LLM_API_KEY` |
| Описи шарів | `KIWIBEAT_VISION_MODEL` | `KIWIBEAT_MODEL` |
| Поділ зображення (`ming`, `gemini`) | `KIWIBEAT_SPLITTER`, `KIWIBEAT_SPLIT_API_KEY` | — |
| Поділ зображення | `KIWIBEAT_SPLIT_BASE_URL`, `KIWIBEAT_SPLIT_MODEL` | Ming / Gemini |
| Ming | `KIWIBEAT_SPLIT_SIZE` (`WxH`, `auto`) | — |
| Design Bridge | `KIWIBEAT_BRIDGE_DIR` | `bridge/` |

| Призначення | Змінна |
| --- | --- |
| Запасні моделі | `KIWIBEAT_FALLBACK_MODELS`, `KIWIBEAT_VISION_FALLBACK_MODEL` |
| Запити до моделі (JSON) | `KIWIBEAT_LLM_HEADERS`, `KIWIBEAT_LLM_EXTRA_BODY`, `KIWIBEAT_VISION_EXTRA_BODY` |
| Запити до моделі · Типові значення | `KIWIBEAT_LLM_IMAGE_MODE=inline`, `KIWIBEAT_LLM_STREAM=1`, `KIWIBEAT_LLM_NETWORK_RETRIES=1`, `KIWIBEAT_LLM_RATE_LIMIT_RETRIES=2` |
| Обмеження часу (секунди) · Типові значення | `KIWIBEAT_CONNECT_TIMEOUT=30`, `KIWIBEAT_READ_TIMEOUT=180`, `KIWIBEAT_REQUEST_BUDGET_SECONDS=600`, `KIWIBEAT_POSTPROCESS_RESERVE_SECONDS=60`, `KIWIBEAT_SPLIT_TIMEOUT=300` |

## Результати й коди виходу

Команди виводять JSON у stdout. Код виходу `0` означає успіх, `1` — збій, `2` — неправильний виклик CLI.

Спершу прочитайте `error_message`. Якщо є `bridge.errors`, знайдіть там ID шару та шлях до поля. `model_feedback` містить інструкції китайською для наступної спроби моделі. У скриптах використовуйте `error_code`, `error_stage` й `retryable`, якщо вони є.

Фрагменти виведення `check` для `title.json` до й після перенесення кінця останнього відрізка на позначку 3 с.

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

## Усунення помилок

| `error_code` | Що перевірити |
| --- | --- |
| `INVALID_REQUEST` | Перевірте поля запиту, ID шарів і шляхи виведення. |
| `IMAGE_RESOURCE_FAILED` | Перевірте шляхи відносно `request.json` та доступність віддалених URL. |
| `MODEL_NOT_CONFIGURED` / `MODEL_GATEWAY_AUTH` | Перевірте адресу API, ключ і назву моделі. |
| `MODEL_RATE_LIMITED` / `MODEL_GATEWAY_UNAVAILABLE` | Перевірте `retryable` і зачекайте перед наступною спробою. |
| `MODEL_RESULT_INVALID` | Виправте шар або інтервал у чернетці й повторіть `check`. |
| `CONVERTER_NOT_AVAILABLE` | Node.js 20.19+ · `npm --prefix bridge ci` |

`bridge.checked == false` означає, що перевірку Design Bridge пропущено. Перевірте Node.js і залежності в `bridge/`. За потреби задайте абсолютний шлях у `KIWIBEAT_BRIDGE_DIR`.

### Galacean Effects

`convert` шукає `context.json` поряд із вхідним файлом. Інший шлях укажіть через `--context`.

У `particles.bound` перелічено прив’язки, у `particles.unbound` — шари без джерела.

Частинки відтворює лише Galacean Effects. Якщо шар не прив’язано, `skipped.ge` пояснює, чому пропущено експорт GE. Власну сцену задайте через `--particle-source`.

У прикладі з подарунком прив’язано чотири шари частинок. Нижче показано першу прив’язку з виведення `convert`.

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
