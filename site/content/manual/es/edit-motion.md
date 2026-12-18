# Edita la animación del regalo

Modifica solo la compresión del regalo sin alterar los tiempos, el botón ni las partículas. No necesitas una clave de modelo.

Ejecuta el ejemplo del regalo en [Primeros pasos](../getting-started/). Desde la raíz del repositorio, lee `out/celebration-gift/raw.json` y guarda una copia.

## Editar el fotograma clave compartido

El regalo aterriza a los 0,45 s, se comprime a los 0,53 s y rebota a los 0,63 s. Cambia `end` y el siguiente `start` a los 0,53 s a `[1.20, 0.80, 1]`. La imagen siguiente aísla la escala. La línea discontinua indica el tamaño original y el rombo marca el ancla.

![Compresión del 8 % y del 20 % en el segundo 0,53 con el mismo ancla](./gift-scale.webp)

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

## Validar y exportar

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Comprueba que `ok` y `bridge.checked` sean `true`. Si hay errores, compara los tiempos y las escalas a ambos lados del fotograma clave. Consulta la [Guía de la CLI](../cli/).

## Comparar las vistas previas

Abre `out/celebration-gift/preview/index.html` y `out/celebration-gift/edited-preview/index.html`. El regalo se aplana más y recupera la misma escala a los 0,63 s. La duración sigue siendo de cuatro segundos.

[Especificación de la DSL de animación](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
