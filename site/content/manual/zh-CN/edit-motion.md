# 修改礼盒动效

这次只改礼盒落地时的挤压程度，保留落地时间、回弹节奏、按钮和粒子。整个练习使用本地脚本，无需模型密钥。

先跑完[快速开始](../getting-started/)的礼盒示例。在仓库根目录执行以下命令。用 `out/celebration-gift/raw.json` 作输入，另存草稿，便于和原版比较。

## 修改同一个关键帧

0.45 秒落地，0.53 秒压到最低，0.63 秒回弹。把 0.53 秒的缩放改为 `[1.20, 0.80, 1]`，宽度增加 20%，高度减少 20%。这是两段共享的边界，所以要同时修改 `end` 和 `start`。下图中虚线表示原尺寸，菱形表示底部锚点。这里只展示缩放。

![礼盒在 0.53 秒时从压缩 8% 改为 20%，底边中点固定](./gift-scale.webp)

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

## 校验并导出新版本

```bash
out=out/celebration-gift
kiwibeat check --context "$out/ctx" --input "$out/squash.json" --output "$out/edited.json"
kiwibeat convert --input "$out/edited.json" --context "$out/ctx" --out "$out/edited-preview"
```

确认 `ok` 和 `bridge.checked` 都是 `true`。校验失败时，先核对共享关键帧两侧的时间和缩放值。排障步骤见[CLI 参考](../cli/)。

## 对比两次预览

分别打开 `out/celebration-gift/preview/index.html` 和 `out/celebration-gift/edited-preview/index.html`。新版落地时更扁，底部位置不变，0.63 秒时两版缩放再次一致。完整动画仍为 4 秒。

[动效 DSL 规范](../motion-dsl/) · [make_raw.py](https://github.com/galacean/kiwi-beat/blob/main/examples/particles/celebration-gift/make_raw.py)
