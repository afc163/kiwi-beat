# Редагування анімації подарунка

Змініть стискання під час приземлення, зберігши ритм, кнопку й частинки. Ключ моделі не потрібен.

Виконайте приклад із подарунком із розділу [Початок роботи](../getting-started/). У корені репозиторію прочитайте `out/celebration-gift/raw.json` і збережіть копію.

## Спільний ключовий кадр

Коробка приземляється на 0,45 с, стискається на 0,53 с і відскакує на 0,63 с. На позначці 0,53 с задайте `[1.20, 0.80, 1]` для `end` і наступного `start`. На схемі нижче показано лише масштаб. Пунктир позначає початковий розмір, ромб — опору.

![Стискання на 8 і 20 % на позначці 0,53 с зі спільною опорою](./gift-scale.webp)

```bash
python - <<'PY'
import json
from pathlib import Path

out = Path("out/celebration-gift")
dsl = json.loads((out / "raw.json").read_text(encoding="utf-8"))
gift = next(layer for layer in dsl["layers"] if layer["id"] == "gift")
segments = gift["scale"]["animation"]
landing, rebound = segments[2:4]
assert landing["t"][1] == rebound["t"][0] == 0.53
landing["end"] = rebound["start"] = [1.20, 0.80, 1]
(out / "squash.json").write_text(json.dumps(dsl, indent=2), encoding="utf-8")
PY
```

## Перевірка й експорт

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Переконайтеся, що `ok` і `bridge.checked` дорівнюють `true`. У разі помилки порівняйте час і масштаб з обох боків спільного ключового кадру. Див. розділ «[Довідка з CLI](../cli/)».

## Порівняння версій

Відкрийте `out/celebration-gift/preview/index.html` і `out/celebration-gift/edited-preview/index.html`. У другій версії коробка сильніше стискається, але на 0,63 с масштаби збігаються. Тривалість залишається 4 секунди.

[Специфікація DSL анімації](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
