# Geschenkanimation bearbeiten

Ändere nur die Stauchung beim Aufprall. Timing, Schaltfläche und Partikel bleiben gleich. Du brauchst keinen Modellschlüssel.

Führe das Geschenkbeispiel aus [Erste Schritte](../getting-started/) aus. Lies `out/celebration-gift/raw.json` im Projektstamm und speichere eine Kopie.

## Den gemeinsamen Keyframe ändern

Aufprall bei 0,45 s, Stauchung bei 0,53 s, Rückfederung bei 0,63 s. Setze `end` und den nächsten `start` bei 0,53 s auf `[1.20, 0.80, 1]`. Die folgende Grafik zeigt nur die Skalierung. Die gestrichelte Linie markiert die Originalgröße, die Raute den Anker.

![Stauchung bei 0,53 s mit 8 und 20 % um denselben Anker](./gift-scale.webp)

```bash
python - <<'PY'
import json
from pathlib import Path

out = Path("out/celebration-gift")
dsl = json.loads((out / "raw.json").read_text(encoding="utf-8"))
gift = next(layer for layer in dsl["layers"] if layer["id"] == "gift")
segments = gift["scale"]["animation"]
landing, rebound = segments[2:4]
assert landing["t"][1] == rebound["t"][0] == 0.53
landing["end"] = rebound["start"] = [1.20, 0.80, 1]
(out / "squash.json").write_text(json.dumps(dsl, indent=2), encoding="utf-8")
PY
```

## Prüfen und exportieren

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

`ok` und `bridge.checked` sollten beide `true` sein. Vergleiche bei Fehlern Zeit und Skalierung auf beiden Seiten des gemeinsamen Keyframes. Hilfe bietet die [CLI-Referenz](../cli/).

## Vorschauen vergleichen

Öffne `out/celebration-gift/preview/index.html` und `out/celebration-gift/edited-preview/index.html`. Das Geschenk wird flacher, erreicht aber bei 0,63 s dieselbe Größe. Die Dauer bleibt vier Sekunden.

[Motion-DSL-Spezifikation](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
