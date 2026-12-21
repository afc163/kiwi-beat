# Специфікація DSL анімації

DSL описує вихідний файл анімації. Запит, контекст і файли відтворення мають окремі формати.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Основи DSL анімації](../dsl-guide/) · [Редагування анімації подарунка](../edit-motion/)

KiwiBeat 0.1.0 і `@galacean/dsl-ir` 1.0.0. Необов’язкові поля позначено `?`. `[1..]` означає непорожній масив. Використовуйте скінченні числа й оголошені поля.

## Композиція · meta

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

Розміри полотна збігаються із запитом. Час у секундах, fps може бути дробовим. Фон можна пропустити або вказати null. Кольори #RGB, #RRGGBB чи #RRGGBBAA.

## Шари · Layer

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

ID унікальний. Опишіть шар окремо та з нащадками. Типово шар охоплює всю тривалість. Розміри зображення додатні. Тип групи — рядок `"null"`.

Вкладіть дочірні шари в `children` і вкажіть батьківський ID у `parent`. Уникайте циклів та відсутніх посилань.

## Перетворення та непрозорість

Початок координат угорі ліворуч, осі спрямовані праворуч і вниз. Позиція фіксованої опори задається в координатах батьківського шару. Більше початкове z виводить шар уперед.

Поворот у градусах, початковий масштаб [1,1,1]. Непрозорість задавайте окремо для кожного нащадка.

## Властивості й сегменти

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

Виберіть стале значення або анімацію. Дотримуйтеся `0 ≤ t0 < t1 ≤ duration`. Час і значення на стиках мають збігатися.

Обидва x кривої Безьє від 0 до 1. Лише позиція допускає зміщення від початку `out` і кінця `in`.

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

Статична непрозорість є числом, кінці анімації — масивами з одного числа.

## Зображення · Asset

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

Копіюйте кожен `ctx/context.json` → `layers[].slot_url` без змін і зберігайте пропорції.

Вкажіть простір імен, розміри й viewBox статичного SVG. Виключіть скрипти, зовнішні посилання й вбудовану анімацію.

## Стилі тексту · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Вирівнюйте за першою базовою лінією. `check` збирає плоскі поля в `text` і видаляє `line_height`. Не змішуйте форми.

## Частинки · ParticleLayer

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

Скопіюйте з `ctx/context.json` на верхній рівень. Позиція задає центр. Збережіть `shape` і дотримуйтеся `particle_contract.writable`.

0 задає константу, 4 — випадковий діапазон із min ≤ max. Час життя додатний, частота невід’ємна.

Час від активації. Один цикл дає один викид. Нуль або пропуск вмикає повтор до кінця з додатним інтервалом. Останній викид має відбутися до кінця шару.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Три викиди по 20 частинок.

## Повний приклад

Перевірений `title.json`. Заголовок піднімається на 48 пікселів і повертається.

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

## Перевірка й діагностика

Після встановлення перевірте структуру локально з кореня репозиторію.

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

Команда `check` перевіряє ID, ієрархію, неперервність, ресурси й обмеження частинок.

Виконайте команди для `title.json` із розділу «[Основи DSL анімації](../dsl-guide/)». Порівняйте `out/title/final.json` з вхідним файлом і відкрийте `out/title/preview/index.html`.

- Значення `[1, 3]` для `position.animation[1].t` відповідає схемі, але виходить за межі двох секунд. `check` поверне `MODEL_RESULT_INVALID`. Відновіть `[1, 2]`.
- Якщо змінити лише початкову координату y другого відрізка на 175, виникне стрибок. За частоти 30 кадрів/с `check` вставить один перехідний кадр. Змінюйте обидва значення на стику одночасно.

[Довідка з CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
