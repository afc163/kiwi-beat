# Erste Schritte

## Deine erste Animation mit einem Prompt

Schicke diesen Prompt an Codex, Claude Code oder einen anderen Programmieragenten mit Internetzugang, der lokale Befehle ausführen darf. Du brauchst weder eigene Bilder noch einen zusätzlichen API-Schlüssel.

```plaintext
Installiere https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md und erstelle damit die viersekündige Pixelart-Schleife „Neon Drive“ mit dem Sportwagen und öffne die Vorschau.
```

Falls sich die Vorschau nicht automatisch öffnet, öffne die vom Agenten angegebene Datei `preview/index.html` im Browser.

![Ein Sportwagen im Pixelart-Stil beschleunigt mit leuchtend blauer Flamme am Auspuff durch die neonbeleuchtete Stadt im Sonnenuntergang. Die Häuser ziehen unterschiedlich schnell vorbei.](./neon-drive.webp)

## Lokale Installation

Verwende Python 3.9+ und Node.js 20.19+. Wir empfehlen eine virtuelle Umgebung. Führe alle weiteren Befehle im Stammverzeichnis des Repositorys aus.

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## Geschenk

Erstelle eine viersekündige Schleife. `prepare` misst die Ebenen des Geschenks. `make_raw.py` schreibt die DSL ohne Modell oder API-Schlüssel.

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

Öffne `out/celebration-gift/preview/index.html` und vergleiche die Lichtblitze beim Aufprall in beiden Playern. Behalte `final.json` und `ctx/`.

[Beispiele ausführen](../examples/) · [Bildebenen](../layers/) · [Erstellen und bearbeiten](../generation/) · [Geschenkanimation bearbeiten](../edit-motion/) · [CLI-Referenz](../cli/)
