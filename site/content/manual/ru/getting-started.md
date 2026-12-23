# Начало работы

## Первая анимация за один запрос

Отправьте этот запрос Codex, Claude Code или другому агенту для программирования с доступом в интернет и разрешением выполнять локальные команды. Свои изображения и отдельный ключ API не нужны.

```plaintext
Установи навык https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md и с его помощью создай четырёхсекундную зацикленную пиксельную анимацию Neon Drive со спорткаром и открой предпросмотр.
```

Если предпросмотр не открылся автоматически, откройте в браузере файл `preview/index.html` по указанному агентом пути.

![На закате пиксельный спорткар разгоняется среди неоновых огней города. Из выхлопной трубы вырывается ярко-синее пламя, а дома проносятся мимо с разной скоростью.](./neon-drive.webp)

## Установка

Используйте Python 3.9+ и Node.js 20.19+. Рекомендуем виртуальное окружение. Выполняйте следующие команды из корня репозитория.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Подарок

Создайте четырёхсекундный цикл. `prepare` измеряет слои подарка, а `make_raw.py` пишет DSL без модели и ключа API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Откройте `out/celebration-gift/preview/index.html` и сравните вспышку при приземлении в двух проигрывателях. Сохраните `final.json` и `ctx/`.

[Запустить примеры](../examples/) · [Слои изображения](../layers/) · [Создание и правка](../generation/) · [Правка анимации подарка](../edit-motion/) · [Справка по CLI](../cli/)
