# Hediye animasyonunu düzenleyin

Sadece inişteki sıkışmayı değiştirin. Zamanlama, düğme ve parçacıklar aynı kalsın. Model anahtarı gerekmez.

[Başlarken](../getting-started/) bölümündeki hediye örneğini çalıştırın. Depo kökünde `out/celebration-gift/raw.json` dosyasını okuyup bir kopyasını kaydedin.

## Ortak anahtar kareyi düzenleme

Kutu 0,45 saniyede iner, 0,53’te sıkışır ve 0,63’te seker. 0,53 anında `end` ve sonraki `start` için `[1.20, 0.80, 1]` kullanın. Aşağıdaki şekil yalnızca ölçeği gösterir. Kesikli çizgi özgün boyutu, eşkenar dörtgen çıpayı belirtir.

![0,53 saniyede aynı çıpa etrafında %8 ve %20 sıkışma](./gift-scale.webp)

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

## Doğrulama ve dışa aktarma

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

`ok` ve `bridge.checked` değerlerinin `true` olduğunu doğrulayın. Hata durumunda ortak anahtar karenin iki tarafındaki zaman ve ölçek değerlerini karşılaştırın. Ayrıntılar için [CLI kılavuzu](../cli/) bölümüne bakın.

## Önizlemeleri karşılaştırma

`out/celebration-gift/preview/index.html` ile `out/celebration-gift/edited-preview/index.html` dosyalarını açın. Kutu daha fazla sıkışır ancak 0,63 saniyede ölçekler eşitlenir. Süre yine dört saniyedir.

[Hareket DSL belirtimi](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
