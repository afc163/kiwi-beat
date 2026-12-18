# Grundlagen der Motion-DSL

KiwiBeat nutzt eine domänenspezifische Sprache (DSL) als gemeinsame Quelle für Mensch und KI. JSON beschreibt Bühne, Ebenen und zeitliche Änderungen. So lassen sich Fall, Stauchung und Rückfederung einzeln bearbeiten.

## Von der Anfrage zur Wiedergabe

`prepare` liest `request.json` und schreibt Regeln nach `ctx/system_prompt.md`. `check` prüft den Entwurf eines Modells oder Skripts im Kontext. `convert` exportiert über Design Bridge.

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## Bühne und Ebenen

### meta

Name, Breite und Höhe in Pixeln, `duration` in Sekunden, `fps` in Bildern pro Sekunde und `loop` für Wiederholungen.

### layers[]

Eindeutige `id`, Name, Größe, Beschreibung und `time_range` in Sekunden. `layer` steht für ein Bild, `text` für Text, `null` für eine Gruppe.

### parent · children

Kind in `children` einfügen und `parent` auf die Gruppen-ID setzen. In [`celebration-gift`](../getting-started/) skaliert die Gruppe `cta` die Schaltfläche samt Beschriftung.

### position · anchor

Position des Ankers im Elternsystem. Höheres Anfangs-z liegt unter Geschwistern weiter vorn. Den Anker lokal fixieren.

### rotation · scale · opacity

Drehung in Grad, `[1, 1, 1]` für Originalgröße und Deckkraft von 0 bis 1 je Kind.

## Ein Skalierungssegment lesen

Feste Werte nutzen `a: false` und `value`. Der Anker der 377 × 392 px großen Schachtel liegt unten mittig.

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

Animationen nutzen `a: true` und `animation`. Hier ist `gift.scale.animation[2]` von `gift` auf der Startseite.

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` gibt Sekunden an. In 80 ms wächst die Breite von 94 auf 108 %, die Höhe sinkt von 107 auf 92 %. `easing` enthält die Kontrollpunkte einer kubischen Bézierkurve.

## Prüfen und wiederverwenden

Segmente zeitlich anschließen. Bei sichtbaren Ebenen muss `end` dem folgenden `start` entsprechen. Bild-URLs aus `ctx/context.json` → `layers[].slot_url` übernehmen. Partikel nur auf oberster Ebene gemäß `particle_contract.writable` bearbeiten.

DSL, `ctx/` und Originale für spätere Änderungen aufheben. Die folgenden Prüfwerkzeuge lassen sich integrieren.

## Eine vollständige DSL-Datei ausführen

Öffne nach der Installation unter [Erste Schritte](../getting-started/) die Textebene in [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json). In `position.animation` wechselt y in einer Sekunde von 224 auf 176. Der Titel steigt um 48 Pixel und kehrt in der nächsten Sekunde zurück.

Führe die Befehle im Projektstamm ohne Bilder oder Modellschlüssel aus. Öffne `out/title/preview/index.html`. Ersetze in einer Kopie beide `176` durch `144` und prüfe und exportiere erneut, damit der Titel höher steigt.

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

[Motion-DSL-Spezifikation](../motion-dsl/) · [Geschenkanimation bearbeiten](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
