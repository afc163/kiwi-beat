# Правка анимации подарка

Измените сжатие при приземлении, сохранив ритм, кнопку и частицы. Ключ модели не нужен.

Выполните пример с подарком из раздела [Начало работы](../getting-started/). В корне репозитория прочитайте `out/celebration-gift/raw.json` и сохраните копию.

## Общий ключевой кадр

Коробка приземляется в 0,45 с, сжимается в 0,53 с и отскакивает в 0,63 с. На отметке 0,53 с задайте `[1.20, 0.80, 1]` для `end` и следующего `start`. На схеме ниже показан только масштаб. Пунктир обозначает исходный размер, ромб — опору.

![Сжатие 8 и 20 % на отметке 0,53 с при одной точке опоры](./gift-scale.webp)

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

## Проверка и экспорт

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Убедитесь, что `ok` и `bridge.checked` равны `true`. При ошибке сравните время и масштаб с обеих сторон общего ключевого кадра. См. раздел «[Справка по CLI](../cli/)».

## Сравнение версий

Откройте `out/celebration-gift/preview/index.html` и `out/celebration-gift/edited-preview/index.html`. Во второй версии коробка сильнее сжимается, но к 0,63 с масштабы совпадают. Длительность остаётся 4 секунды.

[Спецификация DSL анимации](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
