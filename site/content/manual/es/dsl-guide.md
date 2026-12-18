# Introducción a la DSL de animación

KiwiBeat usa un lenguaje específico de animación (DSL) que las personas y la IA pueden editar. El JSON describe el lienzo, las capas y sus cambios en el tiempo. Permite ajustar por separado la caída, la compresión y el rebote.

## De la petición a la reproducción

`prepare` lee `request.json` y escribe las reglas en `ctx/system_prompt.md`. `check` valida el borrador del modelo o script según el contexto. `convert` exporta mediante Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Lienzo y capas

### meta

Nombre, dimensiones en píxeles, `duration` en segundos, `fps` en fotogramas por segundo y `loop` para repetir.

### layers[]

Cada capa tiene un `id` único, nombre, tamaño, descripción y `time_range` en segundos. `layer` indica una imagen, `text` un texto y `null` un grupo.

### parent · children

Incluye los hijos en `children` y asigna el ID del grupo a `parent`. En [`celebration-gift`](../getting-started/), el grupo `cta` cambia a la vez el tamaño del botón y de su texto.

### position · anchor

Posición del ancla respecto al padre. Entre hermanos, el valor z inicial mayor se dibuja delante. Fija el ancla en coordenadas locales.

### rotation · scale · opacity

Rotación en grados, `[1, 1, 1]` para el tamaño original y opacidad de 0 a 1 por hijo.

## Leer un segmento de escala

Un valor fijo usa `a: false` y `value`. El ancla está en el centro del borde inferior del regalo de 377 × 392 px.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Una propiedad animada usa `a: true` y `animation`. Este es el segmento `gift.scale.animation[2]` de `gift` de la página de inicio.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` indica tiempos en segundos. En 80 ms el ancho pasa del 94 al 108 % y el alto del 107 al 92 %. `easing` define los puntos de control de una curva de Bézier cúbica.

## Validación y reutilización

Une los segmentos sin huecos. Mientras la capa sea visible, `end` debe coincidir con el siguiente `start`. Copia las URL de `ctx/context.json` → `layers[].slot_url`. Mantén las partículas en el nivel raíz y respeta `particle_contract.writable`.

Conserva la DSL validada, `ctx/` y los recursos para futuros cambios. Puedes reutilizar los validadores de abajo.

## Ejecutar una DSL completa

Tras la instalación en [Primeros pasos](../getting-started/), abre [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). Su única capa de texto sube 48 píxeles cuando la coordenada y de `position.animation` pasa de 224 a 176 en un segundo. Vuelve a su posición inicial entre 1 y 2 s.

Ejecuta los comandos en la raíz sin imágenes ni clave de modelo. Abre `out/title/preview/index.html`. Para subir más, cambia ambos `176` por `144` en una copia, valida y exporta de nuevo.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Especificación de la DSL de animación](../motion-dsl/) · [Edita la animación del regalo](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
