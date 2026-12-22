# Spécification du DSL d’animation

Ce format décrit le fichier source de l’animation. La demande, le contexte et les formats de lecture sont distincts.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Introduction au DSL d’animation](../dsl-guide/) · [Modifier l’animation du cadeau](../edit-motion/)

KiwiBeat 0.1.0 et `@galacean/dsl-ir` 1.0.0. Seul `?` indique un champ facultatif. `[1..]` désigne un tableau non vide. Utilisez des nombres finis et les champs déclarés.

## Composition · meta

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

Respectez les dimensions demandées. Temps en secondes, fréquence éventuellement fractionnaire. Fond facultatif ou null. Couleurs #RGB, #RRGGBB ou #RRGGBBAA.

## Calques · Layer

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

Identifiant unique et descriptions du calque seul et de son sous-arbre. Par défaut le calque couvre toute la durée. Dimensions positives pour une image. Un groupe a pour type `"null"`.

Placez les enfants dans `children` et indiquez le bon identifiant dans `parent`. Évitez les cycles et les références manquantes.

## Transformations et opacité

Mesurez depuis le coin supérieur gauche vers la droite et le bas. La position situe l’ancrage fixe dans le repère parent. Le z initial le plus élevé passe devant.

Rotation en degrés, taille initiale [1,1,1]. Réglez l’opacité de chaque enfant.

## Propriétés et segments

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

Choisissez valeur fixe ou animation. Respectez `0 ≤ t0 < t1 ≤ duration` et raccordez temps et valeurs.

Les deux x de Bézier restent entre 0 et 1. Seule la position accepte des décalages par rapport au début (`out`) et à la fin (`in`).

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

L’opacité fixe est un nombre. Chaque extrémité animée est un tableau à un élément.

## Images · Asset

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

Copiez chaque `ctx/context.json` → `layers[].slot_url` à l’identique et conservez les proportions.

Utilisez un SVG statique avec espace de noms, dimensions et viewBox. Excluez scripts, liens externes et animations.

## Styles de texte · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Alignez sur la première ligne de base. `check` regroupe les champs à plat dans `text` et supprime `line_height`. Ne mélangez pas les formes.

## Particules · ParticleLayer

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

Copiez depuis `ctx/context.json` à la racine. La position indique le centre. Gardez `shape` intact et respectez `particle_contract.writable`.

0 indique une constante, 4 une plage aléatoire avec min ≤ max. Durée de vie positive, débit positif ou nul.

Temps relatif à l’activation. Un cycle produit une seule émission. Zéro ou omission entraîne une répétition jusqu’à la fin. Intervalle positif en cas de répétition, dernière émission avant la fin.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Trois émissions de 20 particules.

## Exemple complet

Version validée de `title.json`. Le titre monte de 48 pixels puis revient.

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

## Validation et diagnostic

Après installation, vérifiez la structure localement à la racine du dépôt.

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

Lancez `check` pour vérifier les identifiants, la hiérarchie, les raccords, les ressources et les limites des particules.

Exécutez les commandes de [Introduction au DSL d’animation](../dsl-guide/) pour `title.json`. Comparez `out/title/final.json` à l’entrée et ouvrez `out/title/preview/index.html`.

- La valeur `[1, 3]` de `position.animation[1].t` respecte le schéma mais dépasse la durée de 2 s. `check` renvoie `MODEL_RESULT_INVALID`. Rétablissez `[1, 2]`.
- Changer uniquement le y initial du second segment en 175 crée un saut. À 30 images/s, `check` insère une image de transition. Modifiez les deux valeurs de la jonction ensemble.

[Guide de la CLI](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
