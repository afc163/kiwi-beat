# Especificação da DSL de animação

A DSL descreve o arquivo-fonte da animação. O pedido, o contexto e os formatos de reprodução são separados.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Introdução à DSL de animação](../dsl-guide/) · [Edite a animação do presente](../edit-motion/)

KiwiBeat 0.1.0 e `@galacean/dsl-ir` 1.0.0. Só os campos com `?` são opcionais. `[1..]` indica um vetor não vazio. Use números finitos e campos declarados.

## Composição · meta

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

Respeite as dimensões solicitadas. Tempo em segundos e taxa de quadros inclusive fracionária. Fundo opcional ou null. Cores #RGB, #RRGGBB ou #RRGGBBAA.

## Camadas · Layer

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

ID único e descrições da camada e do conjunto com suas filhas. Por padrão cobre toda a duração. Imagens têm dimensões positivas. Grupos usam `"null"`.

Inclua as filhas em `children` e o ID correspondente em `parent`. Evite ciclos e referências inexistentes.

## Transformações e opacidade

A partir do canto superior esquerdo, x cresce para a direita e y para baixo. A posição situa a âncora fixa em relação à camada pai. O maior z inicial fica à frente.

Rotação em graus e tamanho original [1,1,1]. Ajuste a opacidade em cada filha.

## Propriedades e segmentos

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

Escolha valor fixo ou animação. Respeite `0 ≤ t0 < t1 ≤ duration` e conecte os tempos e valores sem saltos.

Ambos os valores x da curva de Bézier ficam entre 0 e 1. Apenas a posição aceita deslocamentos do início (`out`) e do fim (`in`).

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

Opacidade fixa é um número. Cada extremo animado é um vetor de um elemento.

## Imagens · Asset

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

Copie cada `ctx/context.json` → `layers[].slot_url` sem alterações e preserve as proporções.

Use um SVG estático com espaço de nomes, dimensões e viewBox. Exclua scripts, links externos e animações.

## Estilos de texto · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Alinhe na primeira linha de base. `check` agrupa os campos planos em `text` e remove `line_height`. Não misture as duas formas.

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

Copie de `ctx/context.json` para a raiz. A posição indica o centro. Preserve `shape` e respeite `particle_contract.writable`.

0 indica constante e 4 intervalo aleatório com min ≤ max. Vida positiva e taxa não negativa.

Tempo desde a ativação. Um ciclo emite uma vez. Zero ou omissão repete até o fim. Use intervalo positivo ao repetir e emita antes do fim da camada.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Três emissões de 20 partículas.

## Exemplo completo

Resultado validado de `title.json`. O título sobe 48 pixels e retorna.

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

## Validação e diagnóstico

Após a instalação, confira a estrutura localmente na raiz do repositório.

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

Use `check` para validar IDs, hierarquia, continuidade, recursos e limites de partículas.

Execute os comandos de `title.json` em [Introdução à DSL de animação](../dsl-guide/). Compare `out/title/final.json` com a entrada e abra `out/title/preview/index.html`.

- Usar `[1, 3]` em `position.animation[1].t` atende ao esquema, mas ultrapassa a duração de 2 s. `check` retorna `MODEL_RESULT_INVALID`. Restaure `[1, 2]`.
- Mudar só o y inicial do segundo trecho para 175 causa um salto. A 30 fps, `check` insere um quadro de transição. Altere os dois valores da junção ao mesmo tempo.

[Guia da CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
