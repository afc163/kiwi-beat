# Edite a animação do presente

Mude só a compressão do presente. O ritmo, o botão e as partículas ficam iguais. Não é preciso ter uma chave de modelo.

Execute o exemplo do presente em [Primeiros passos](../getting-started/). Na raiz do repositório, leia `out/celebration-gift/raw.json` e grave uma cópia.

## Editar o quadro-chave compartilhado

O presente toca o chão em 0,45 s, comprime em 0,53 s e volta a subir em 0,63 s. Em 0,53 s, ajuste `end` e o próximo `start` para `[1.20, 0.80, 1]`. A figura abaixo mostra apenas a escala. O tracejado indica o tamanho original e o losango marca a âncora.

![Compressão de 8% e 20% em 0,53 s com a mesma âncora](./gift-scale.webp)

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

## Validar e exportar

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

Confira se `ok` e `bridge.checked` são `true`. Em caso de erro, compare os tempos e as escalas dos dois lados do quadro-chave. Consulte o [Guia da CLI](../cli/).

## Comparar as prévias

Abra `out/celebration-gift/preview/index.html` e `out/celebration-gift/edited-preview/index.html`. O presente achata mais e volta à mesma escala em 0,63 s. A duração continua em quatro segundos.

[Especificação da DSL de animação](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
