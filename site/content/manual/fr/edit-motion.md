# Modifier l’animation du cadeau

Modifiez seulement la compression du cadeau en conservant le rythme, le bouton et les particules. Aucune clé de modèle requise.

Exécutez l’exemple du cadeau dans [Démarrer](../getting-started/). À la racine du dépôt, lisez `out/celebration-gift/raw.json` et créez une copie.

## Modifier l’image clé commune

Le cadeau atterrit à 0,45 s, se comprime à 0,53 s et rebondit à 0,63 s. Réglez `end` et le `start` suivant à 0,53 s sur `[1.20, 0.80, 1]`. Le schéma ci-dessous isole l’échelle. Les pointillés indiquent la taille initiale et le losange marque l’ancrage.

![Compression de 8 % et 20 % à 0,53 s autour du même point](./gift-scale.webp)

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

## Valider et exporter

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Vérifiez que `ok` et `bridge.checked` valent `true`. En cas d’échec, comparez les temps et les échelles des deux côtés de l’image clé. Consultez le [Guide de la CLI](../cli/).

## Comparer les aperçus

Ouvrez `out/celebration-gift/preview/index.html` et `out/celebration-gift/edited-preview/index.html`. Le cadeau s’aplatit davantage puis retrouve la même taille à 0,63 s. La durée reste de quatre secondes.

[Spécification du DSL d’animation](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
