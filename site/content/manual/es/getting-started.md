# Primeros pasos

## Tu primera animación con una sola instrucción

Envía esta instrucción a Codex, Claude Code u otro agente de programación con acceso a internet y permiso para ejecutar comandos locales. No necesitas imágenes propias ni una clave de API adicional.

```plaintext
Instala https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md y úsalo para crear y previsualizar Neon Drive, una animación en pixel art de un deportivo en un bucle de cuatro segundos.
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
