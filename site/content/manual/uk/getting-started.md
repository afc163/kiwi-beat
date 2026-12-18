# Початок роботи

## Встановлення

Використовуйте Python 3.9+ і Node.js 20.19+. Радимо віртуальне середовище. Наступні команди виконуйте з кореня репозиторію.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Подарунок

Створіть чотирисекундний цикл. `prepare` вимірює шари подарунка, а `make_raw.py` пише DSL без моделі та ключа API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Відкрийте `out/celebration-gift/preview/index.html` і порівняйте спалах під час приземлення в обох програвачах. Збережіть `final.json` і `ctx/`.

[Запустити приклади](../examples/) · [Шари зображення](../layers/) · [Створення й редагування](../generation/) · [Редагування анімації подарунка](../edit-motion/) · [Довідка з CLI](../cli/)
