# Основи DSL анімації

У KiwiBeat людина та ШІ редагують спільний вихідний файл мовою опису анімації (DSL). JSON описує полотно, шари та зміни в часі. Падіння, стискання й відскок можна налаштувати окремо.

## Від запиту до перегляду

`prepare` читає `request.json` і записує правила до `ctx/system_prompt.md`. `check` перевіряє чернетку моделі або скрипту за контекстом, а `convert` експортує через Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Полотно й шари

### meta

Назва, розміри в пікселях, `duration` у секундах, `fps` у кадрах за секунду та `loop` для повтору.

### layers[]

Унікальний `id`, назва, розміри, опис і `time_range` у секундах. `layer` позначає зображення, `text` — текст, `null` — групу.

### parent · children

Вкладіть шар у `children` та вкажіть ID групи в `parent`. У прикладі [`celebration-gift`](../getting-started/) група `cta` одночасно масштабує кнопку й напис.

### position · anchor

Положення опорної точки в координатах батьківського шару. Більше початкове z виводить шар уперед у групі. Точку фіксують у локальних координатах.

### rotation · scale · opacity

Поворот у градусах, `[1, 1, 1]` для початкового розміру, непрозорість від 0 до 1 окремо для кожного дочірнього шару.

## Як читати сегмент масштабування

Для сталого значення потрібні `a: false` і `value`. Опора коробки розміром 377 × 392 пікселі розташована посередині нижнього краю.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Для анімації потрібні `a: true` і масив `animation`. Ось фрагмент `gift.scale.animation[2]` шару `gift` з головної сторінки.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` задає час у секундах. За 80 мс ширина зростає з 94 до 108 %, висота зменшується зі 107 до 92 %. `easing` визначає контрольні точки кубічної кривої Безьє.

## Перевірка та повторне використання

З’єднуйте інтервали без прогалин. Для видимого шару `end` збігається з наступним `start`. Копіюйте URL із `ctx/context.json` → `layers[].slot_url`. Залишайте частинки на верхньому рівні й дотримуйтеся `particle_contract.writable`.

Збережіть перевірений DSL, `ctx/` і матеріали для редагування. Нижче наведені засоби перевірки.

## Запуск повного файлу DSL

Після встановлення з розділу [Початок роботи](../getting-started/) відкрийте [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). За секунду y у `position.animation` змінюється з 224 до 176. Єдиний текстовий шар піднімається на 48 пікселів і за наступну секунду повертається.

Виконайте команди з кореня без зображень і ключа моделі. Відкрийте `out/title/preview/index.html`. Щоб підняти напис вище, у копії замініть обидва значення `176` на `144`, повторіть перевірку й експорт.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Специфікація DSL анімації](../motion-dsl/) · [Редагування анімації подарунка](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
