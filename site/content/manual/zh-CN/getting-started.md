# 快速开始

## 一句话安装技能并生成动效

把下面这句话发给 Codex、Claude Code 或其他能联网并执行本地命令的 Agent。无需准备素材或另配模型密钥。

```plaintext
请克隆 https://github.com/galacean/kiwi-beat 并安装 kiwi-beat 技能、CLI 和转换桥，运行 examples/neon-drive，生成一段 4 秒循环的像素跑车动画，让跑车喷出蓝色尾焰，加速穿过霓虹夜景，校验后打开预览页并告诉我文件路径。
```

如果预览没有自动打开，用浏览器打开 Agent 返回的 `preview/index.html`。

![红色像素跑车喷出蓝色尾焰，沿着落日下的城市高架加速](./neon-drive.webp)

## 本地安装

准备 Python 3.9+ 和 Node.js 20.19+。建议在 Python 虚拟环境里操作。最后一条命令会列出可用的子命令，后续示例均在仓库根目录执行。

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
python -m pip install -e .
npm --prefix bridge ci
kiwibeat --help
```

## 礼盒庆典

用仓库里的礼盒素材制作一段 4 秒循环动画。`prepare` 测量图层并准备上下文，示例脚本 `make_raw.py` 代替模型写出 DSL 草稿。这个流程不需要模型密钥。

```bash
example=celebration-gift
src=examples/particles/$example
out=out/$example

kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
python "$src/make_raw.py" "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

打开 `out/celebration-gift/preview/index.html`。礼盒落地时会弹出星光，彩纸从背后飘落。切换预览页里的两个播放器，比较 `ge.json` 和 `lottie.json`。再次编辑时请保留 `final.json` 和 `ctx/`。

[运行示例](../examples/) · [图片拆层](../layers/) · [动效生成与编辑](../generation/) · [修改礼盒动效](../edit-motion/) · [CLI 参考](../cli/)
