# Primeros pasos

## Instalación local

Usa Python 3.9+ y Node.js 20.19+. Recomendamos un entorno virtual. Ejecuta los siguientes comandos desde la raíz del repositorio.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Regalo sorpresa

Crea un bucle de cuatro segundos. `prepare` mide las capas del regalo y `make_raw.py` escribe la DSL sin modelo ni clave de API.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Abre `out/celebration-gift/preview/index.html` y compara el destello al aterrizar en ambos reproductores. Guarda `final.json` y `ctx/`.

[Ejecutar ejemplos](../examples/) · [Capas de imagen](../layers/) · [Generar y editar](../generation/) · [Edita la animación del regalo](../edit-motion/) · [Guía de la CLI](../cli/)
