# Основы DSL анимации

В KiwiBeat человек и ИИ редактируют общий исходник на языке описания анимации (DSL). В JSON заданы холст, слои и изменения во времени. Падение, сжатие и отскок можно менять независимо.

## От запроса до просмотра

`prepare` читает `request.json` и записывает правила в `ctx/system_prompt.md`. `check` сверяет черновик модели или скрипта с контекстом, а `convert` экспортирует через Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Холст и слои

### meta

Имя, размеры в пикселях, `duration` в секундах, `fps` в кадрах в секунду и `loop` для повтора.

### layers[]

Уникальный `id`, имя, размеры, описание и `time_range` в секундах. `layer` означает изображение, `text` — текст, `null` — группу.

### parent · children

Вложите слой в `children` и укажите ID группы в `parent`. В примере [`celebration-gift`](../getting-started/) группа `cta` меняет масштаб кнопки и надписи одновременно.

### position · anchor

Положение опорной точки в координатах родителя. В группе больший начальный z выводит слой вперёд. Точку фиксируют в локальных координатах.

### rotation · scale · opacity

Поворот в градусах, `[1, 1, 1]` для исходного размера, непрозрачность от 0 до 1 для каждого дочернего слоя.

## Разбор участка масштабирования

Для постоянного значения нужны `a: false` и `value`. У коробки 377 × 392 пикселя опора в центре нижнего края.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Для анимации нужны `a: true` и массив `animation`. Вот фрагмент `gift.scale.animation[2]` слоя `gift` с главной страницы.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` задаёт время в секундах. За 80 мс ширина растёт с 94 до 108 %, высота падает со 107 до 92 %. `easing` задаёт контрольные точки кубической кривой Безье.

## Проверка и повторное использование

Стыкуйте интервалы без зазоров. Пока слой виден, `end` равен следующему `start`. Берите URL из `ctx/context.json` → `layers[].slot_url`. Частицы оставляйте на верхнем уровне, соблюдая `particle_contract.writable`.

Сохраните проверенный DSL, `ctx/` и материалы для правок. Ниже приведены инструменты проверки.

## Запуск полного файла DSL

После установки из раздела [Начало работы](../getting-started/) откройте [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). За секунду y в `position.animation` меняется с 224 до 176. Единственный текстовый слой поднимается на 48 пикселей и за следующую секунду возвращается.

Запустите команды из корня без картинок и ключа модели. Откройте `out/title/preview/index.html`. Чтобы поднять надпись выше, в копии замените оба значения `176` на `144`, повторите проверку и экспорт.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Спецификация DSL анимации](../motion-dsl/) · [Правка анимации подарка](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
