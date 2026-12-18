# 修改禮盒動效

只改禮盒落地時的擠壓程度，保留節奏、按鈕和粒子。全程在本機完成，無需模型金鑰。

先完成[快速開始](../getting-started/)中的禮盒範例。在儲存庫根目錄讀取 `out/celebration-gift/raw.json`，另存草稿以便比較。

## 修改共用的關鍵影格

0.45 秒落地，0.53 秒壓到最低，0.63 秒回彈。將 0.53 秒的縮放改為 `[1.20, 0.80, 1]`，寬度增加 20%，高度減少 20%。兩段共用這個時間點，需同時修改 `end` 和 `start`。下圖中只展示縮放，虛線代表原尺寸，菱形是錨點。

![禮盒在 0.53 秒時從壓縮 8% 改為 20%，底邊中點固定](./gift-scale.webp)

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

## 驗證並匯出新版本

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

確認 `ok` 和 `bridge.checked` 都是 `true`。驗證失敗時，先核對共用關鍵影格兩側的時間與縮放值。排除問題的步驟見[CLI 參考](../cli/)。

## 比較預覽

開啟 `out/celebration-gift/preview/index.html` 和 `out/celebration-gift/edited-preview/index.html`。新版落地時更扁，錨點不動，兩版在 0.63 秒時恢復相同縮放，總長皆為 4 秒。

[動效 DSL 規範](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
