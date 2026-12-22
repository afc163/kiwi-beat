# Motion-DSL-Spezifikation

Die DSL beschreibt die Quelldatei einer Animation. Auftrag, Kontext und Wiedergabeformate werden getrennt gespeichert.

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [Grundlagen der Motion-DSL](../dsl-guide/) · [Geschenkanimation bearbeiten](../edit-motion/)

KiwiBeat 0.1.0 mit `@galacean/dsl-ir` 1.0.0. Nur Felder mit `?` sind optional. `[1..]` steht für ein nicht leeres Array. Nur endliche Zahlen und deklarierte Felder verwenden.

## Komposition · meta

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

Die Leinwand entspricht dem Auftrag. Zeiten in Sekunden, auch gebrochene Bildraten sind möglich. Hintergrund optional oder null. Farben als #RGB, #RRGGBB oder #RRGGBBAA.

## Ebenen · Layer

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

Eindeutige ID und Beschreibungen für Ebene und Teilbaum. Ohne Zeitbereich gilt die ganze Dauer. Bildmaße sind positiv. Eine Gruppe hat den Typ `"null"`.

Kinder unter `children` einfügen. `parent` muss auf den passenden Elternknoten zeigen. Keine Zyklen oder fehlenden IDs.

## Transformation und Deckkraft

Vom linken oberen Rand nach rechts und unten messen. Die Position verortet den festen Anker im Elternsystem. Größeres Anfangs-z liegt vorn.

Drehung in Grad, Originalgröße [1,1,1]. Deckkraft je Kind setzen.

## Eigenschaften und Segmente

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

Wert oder Animation angeben. `0 ≤ t0 < t1 ≤ duration`. Zeit und Wert müssen an jedem Übergang übereinstimmen.

Beide Bézier-x-Werte liegen zwischen 0 und 1. Nur Positionen erlauben räumliche Offsets vom Start (`out`) und Ende (`in`).

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

Statische Deckkraft ist eine Zahl, animierte Endpunkte sind Arrays mit je einem Wert.

## Bildquellen · Asset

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

Je Eingabe die `ctx/context.json` → `layers[].slot_url` exakt übernehmen und das Seitenverhältnis erhalten.

Ein statisches SVG mit Namensraum, Maßen und viewBox verwenden. Keine Skripte, externen Links oder Animationen einbetten.

## Textstile · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

Am Ausrichtungspunkt der ersten Grundlinie platzieren. `check` bündelt flache Felder unter `text` und entfernt `line_height`. Beide Formen getrennt halten.

## Partikel · ParticleLayer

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

Aus `ctx/context.json` auf die oberste Ebene kopieren. Die Position bezeichnet die Mitte. `shape` ist schreibgeschützt. Nur `particle_contract.writable` ändern.

0 für Konstanten, 4 für Zufallsbereiche mit min ≤ max. Positive Lebensdauer, Rate ab null.

Zeit relativ zur Aktivierung. Ein Zyklus feuert einmal. Null oder fehlende Zyklen wiederholen bis zum Ende. Positives Intervall für Wiederholungen, letzter Ausstoß vor dem Ende.

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

Dreimal je 20 Partikel.

## Vollständiges Beispiel

Geprüfte Fassung von `title.json`. Der Titel steigt um 48 Pixel und kehrt zurück.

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

## Prüfung und Diagnose

Im Projektstamm nach der Installation die Struktur lokal prüfen.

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

Mit `check` IDs, Hierarchie, Zeitanschlüsse, Quellen und Partikelgrenzen prüfen.

Führe die Befehle für `title.json` aus [Grundlagen der Motion-DSL](../dsl-guide/) aus. Vergleiche `out/title/final.json` mit der Eingabe und öffne `out/title/preview/index.html`.

- `[1, 3]` für `position.animation[1].t` erfüllt das Schema, überschreitet aber die Dauer von 2 s. `check` meldet `MODEL_RESULT_INVALID`. Stelle `[1, 2]` wieder her.
- Änderst du nur den Startwert von y im zweiten Abschnitt auf 175, entsteht ein Sprung. Bei 30 fps fügt `check` ein Übergangsbild ein. Ändere beide Grenzwerte gemeinsam.

[CLI-Referenz](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
