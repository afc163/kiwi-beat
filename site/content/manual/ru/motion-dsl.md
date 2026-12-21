# Спецификация DSL анимации

DSL описывает исходный файл анимации. У запроса, контекста и файлов воспроизведения свои форматы.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Основы DSL анимации](../dsl-guide/) · [Правка анимации подарка](../edit-motion/)

KiwiBeat 0.1.0 и `@galacean/dsl-ir` 1.0.0. Необязательные поля помечены `?`. `[1..]` означает непустой массив. Используйте конечные числа и объявленные поля.

## Композиция · meta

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

Размеры холста совпадают с запросом. Время в секундах, fps может быть дробным. Фон можно опустить или указать null. Цвета #RGB, #RRGGBB или #RRGGBBAA.

## Слои · Layer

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

ID уникален. Опишите слой отдельно и вместе с потомками. По умолчанию слой виден весь ролик. Размеры изображения положительны. Тип группы — строка `"null"`.

Поместите дочерние слои в `children` и укажите ID родителя в `parent`. Циклы и висячие ссылки запрещены.

## Преобразования и непрозрачность

Начало координат вверху слева, оси направлены вправо и вниз. Положение фиксированной опоры задано в координатах родителя. Больший начальный z выводит слой вперёд.

Поворот в градусах, исходный масштаб [1,1,1]. Непрозрачность задавайте отдельно для каждого потомка.

## Свойства и сегменты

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

Выберите постоянное значение или анимацию. Соблюдайте `0 ≤ t0 < t1 ≤ duration`. Время и значения на стыках должны совпадать.

Оба x кривой Безье от 0 до 1. Только позиция допускает смещения от начала `out` и конца `in`.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

Статическая непрозрачность задаётся числом, концы анимации — массивами из одного числа.

## Изображения · Asset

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

Копируйте каждый `ctx/context.json` → `layers[].slot_url` без изменений и сохраняйте пропорции.

Укажите пространство имён, размеры и viewBox статического SVG. Исключите скрипты, внешние ссылки и встроенную анимацию.

## Стили текста · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Выравнивание по первой базовой линии. `check` собирает плоские поля в `text` и удаляет `line_height`. Не смешивайте формы.

## Частицы · ParticleLayer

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

Скопируйте из `ctx/context.json` на верхний уровень. Позиция задаёт центр. Сохраните `shape` и соблюдайте `particle_contract.writable`.

0 задаёт константу, 4 — случайный диапазон при min ≤ max. Время жизни положительно, частота неотрицательна.

Время от активации. Один цикл даёт один выброс. Ноль или пропуск включает повтор до конца с положительным интервалом. Последний выброс должен быть раньше конца слоя.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Три выброса по 20 частиц.

## Полный пример

Проверенный `title.json`. Заголовок поднимается на 48 пикселей и возвращается.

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

## Проверка и диагностика

После установки проверьте структуру локально из корня репозитория.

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

Команда `check` проверяет ID, иерархию, непрерывность, ресурсы и лимиты частиц.

Выполните команды для `title.json` из раздела «[Основы DSL анимации](../dsl-guide/)». Сравните `out/title/final.json` с исходным файлом и откройте `out/title/preview/index.html`.

- Значение `[1, 3]` для `position.animation[1].t` соответствует схеме, но выходит за пределы двух секунд. `check` вернёт `MODEL_RESULT_INVALID`. Восстановите `[1, 2]`.
- Если изменить только начальную координату y второго отрезка на 175, возникнет скачок. При 30 кадрах/с `check` вставит один переходный кадр. Меняйте оба значения на стыке одновременно.

[Справка по CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
