## KiwiBeat

Erstelle mit KI aus Text, Bildern oder Ebenen eine bearbeitbare Animation. Soll eine Schaltfläche eine halbe Sekunde später erscheinen, verschiebst du nur ihre Keyframes. Alle anderen Ebenen behalten ihr Timing.

> **Ein Geschenk hüpft ins Bild**
>
> Das mitgelieferte Skript `make_raw.py` erstellt die Animation lokal. In der viersekündigen Schleife springt das Paket auf, Sterne blitzen auf und Konfetti fällt.
>
> Python 3.9+ · Node.js 20.19+ · Kein API-Schlüssel nötig
>
> [Erste Schritte](./getting-started/) [Alle Beispiele](./examples/)

## Mit eigenem Material starten

- [Bewegung beschreiben](./generation/) Bitte deinen Agenten, den Titel langsam anzuheben und zurückfedern zu lassen.
- [Poster zerlegen](./layers/#ming-gemini) Trenne mit Ming oder Gemini Hintergrund, Produkt und Schaltfläche in eigene Ebenen.
- [Ebenen importieren](./layers/) Liste die Bilder von hinten nach vorn auf. Lege für jedes Bild Position und Größe fest.
- [Einen Keyframe ändern](./edit-motion/) Stauche das Paket beim Aufprall um 20 % statt 8 %. Der Zeitpunkt des Rücksprungs bleibt gleich.

## Ablauf wählen

| Wer schreibt die DSL? | Schritte |
| --- | --- |
| Du selbst, ein Agent oder ein lokales Skript wie `make_raw.py`. Die CLI braucht keinen Modellschlüssel. | `prepare` → Entwurf schreiben → `check` → `convert` |
| Das in der CLI konfigurierte Modell. Gib Endpunkt, API-Schlüssel und Modellnamen an. | `generate` → `convert` |

## Dateien für die Bearbeitung

Das Beispiel schreibt seine Dateien nach `out/celebration-gift/`. Bewahre die bearbeitbare Quelldatei `final.json` (DSL) und den Kontext für die Prüfung und Partikelzuordnung in `ctx/` zusammen mit den Originalgrafiken auf.

- [Grundlagen der Motion-DSL](./dsl-guide/) Ändere zwei Werte in `title.json`, damit der Titel höher steigt.
- [Motion-DSL-Spezifikation](./motion-dsl/) Schlage Felder für Ebenen und Keyframes nach oder lade das JSON Schema herunter.
- [CLI-Referenz](./cli/) Finde Befehle für Prüfung und Export und grenze Fehler auf eine Ebene oder ein Feld ein.

## Vorschau und Export

Öffne `preview/index.html` im Ausgabeordner und vergleiche dieselbe Animation in beiden Playern.

- **Lottie** zeigt die normalen Ebenen mit dem hüpfenden Paket und der Schaltfläche.
- **Galacean Effects** zeigt zusätzlich Partikel wie Konfetti und Sterne.

[Design Bridge](https://galacean.github.io/design-bridge/de/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
