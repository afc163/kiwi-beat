# Especificación de la DSL de animación

La DSL describe el archivo fuente de la animación. La petición, el contexto y los formatos de reproducción se guardan por separado.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Introducción a la DSL de animación](../dsl-guide/) · [Edita la animación del regalo](../edit-motion/)

KiwiBeat 0.1.0 y `@galacean/dsl-ir` 1.0.0. Solo los campos con `?` son opcionales. `[1..]` indica un arreglo no vacío. Usa números finitos y campos declarados.

## Composición · meta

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

Respeta las dimensiones solicitadas. Tiempo en segundos y frecuencia incluso fraccionaria. Fondo opcional o null. Colores #RGB, #RRGGBB o #RRGGBBAA.

## Capas · Layer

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

ID único y descripciones de la capa y del conjunto con sus hijos. Por defecto cubre toda la duración. Las imágenes tienen dimensiones positivas. El grupo usa `"null"`.

Incluye los hijos en `children` y el ID correspondiente en `parent`. Evita ciclos y referencias inexistentes.

## Transformaciones y opacidad

Desde arriba a la izquierda, x aumenta a la derecha e y hacia abajo. La posición sitúa el ancla fija respecto al padre. El mayor z inicial queda delante.

Rotación en grados, tamaño original [1,1,1]. Ajusta la opacidad de cada hijo.

## Propiedades y segmentos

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

Elige valor fijo o animación. Respeta `0 ≤ t0 < t1 ≤ duration` y une los segmentos sin saltos de tiempo ni valor.

Ambas x de Bézier están entre 0 y 1. Solo la posición admite desplazamientos desde el inicio (`out`) y el final (`in`).

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

La opacidad fija es un número. Cada extremo animado es un arreglo de un elemento.

## Imágenes · Asset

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

Copia exactamente cada `ctx/context.json` → `layers[].slot_url` y conserva la proporción.

Usa un SVG estático con espacio de nombres, dimensiones y viewBox. Excluye scripts, enlaces externos y animaciones.

## Estilos de texto · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Alinea en la primera línea base. `check` agrupa los campos planos bajo `text` y elimina `line_height`. No mezcles ambas formas.

## Partículas · ParticleLayer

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

Copia desde `ctx/context.json` a la raíz. La posición indica el centro. Conserva `shape` y respeta `particle_contract.writable`.

0 indica constante y 4 rango aleatorio con min ≤ max. Vida positiva y tasa no negativa.

Tiempo desde la activación. Un ciclo emite una vez. Cero u omisión repite hasta el final. Usa intervalo positivo al repetir y termina antes del fin de la capa.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Tres emisiones de 20 partículas.

## Ejemplo completo

Resultado validado de `title.json`. El título sube 48 píxeles y regresa.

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

## Validación y diagnóstico

Tras instalar, comprueba la estructura localmente desde la raíz del repositorio.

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

Usa `check` para validar ID, jerarquía, continuidad, recursos y límites de partículas.

Ejecuta los comandos para `title.json` de [Introducción a la DSL de animación](../dsl-guide/). Compara `out/title/final.json` con la entrada y abre `out/title/preview/index.html`.

- El valor `[1, 3]` en `position.animation[1].t` cumple el esquema, pero supera los 2 s de duración. `check` devuelve `MODEL_RESULT_INVALID`. Restablece `[1, 2]`.
- Cambiar solo la coordenada y inicial del segundo tramo a 175 causa un salto. A 30 fps, `check` inserta un fotograma de transición. Cambia los dos valores de la unión a la vez.

[Guía de la CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
