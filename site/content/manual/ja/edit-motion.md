# ギフトの動きを編集

着地時のつぶれだけを変更し、タイミングやボタン、パーティクルは維持します。モデルのキーは不要です。

[クイックスタート](../getting-started/)のギフト例を実行し、リポジトリのルートで `out/celebration-gift/raw.json` を読み、別名で保存します。

## 共有キーフレームの編集

0.45 秒で着地し、0.53 秒でつぶれ、0.63 秒で跳ね返ります。0.53 秒の `end` と次の `start` を両方 `[1.20, 0.80, 1]` にします。下図は拡縮のみを示し、破線が原寸、ひし形がアンカーです。

![0.53 秒でのつぶれを 8% から 20% に変更](./gift-scale.webp)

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

## 検証と書き出し

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

`ok` と `bridge.checked` がともに `true` か確認します。失敗したら共有キーフレーム前後の時刻と倍率を照合します。詳細は[CLI リファレンス](../cli/)を参照してください。

## プレビューの比較

`out/celebration-gift/preview/index.html` と `out/celebration-gift/edited-preview/index.html` を開きます。新版ではさらに低くなり、0.63 秒で同じ大きさに戻ります。全長は 4 秒です。

[モーション DSL 仕様](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
