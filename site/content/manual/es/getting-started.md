# Primeros pasos

## Tu primera animación con una sola instrucción

Envía esta instrucción a Codex, Claude Code u otro agente de programación con acceso a internet y permiso para ejecutar comandos locales. No necesitas imágenes propias ni una clave de API adicional.

```plaintext
Clona https://github.com/galacean/kiwi-beat e instala el Agent Skill kiwi-beat, la CLI y el puente de conversión, luego ejecuta el ejemplo examples/neon-drive para crear un bucle de cuatro segundos en pixel art con un deportivo a toda velocidad de noche, valida la animación, abre la vista previa y dime la ruta del archivo.
```

Si la vista previa no se abre automáticamente, abre en el navegador el archivo `preview/index.html` que te indique el agente.

![Un deportivo en pixel art acelera entre las luces de neón de la ciudad al atardecer. Una llama azul brillante sale del escape y los edificios pasan a distintas velocidades.](./neon-drive.webp)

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
