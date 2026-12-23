# 动效生成与编辑

## Agent Skill

[用一句话安装技能并预览像素跑车动效](../getting-started/)

如需手动安装，先安装 CLI 和转换桥，再将仓库的 `skills/kiwi-beat` 目录复制或软链到下列位置。编码 Agent 负责写 DSL，本地 CLI 只准备上下文、校验草稿和导出预览，因此无需另配模型密钥。

- Codex / Antigravity → `.agents/skills/kiwi-beat`
- Claude Code → `$HOME/.claude/skills/kiwi-beat`

> 用 KiwiBeat 把 examples/particles/celebration-gift 的图层做成 4 秒循环。礼盒落地时稍微压扁再回弹，彩纸落在礼盒后面，按钮最后出现。校验并导出预览。

[图片拆层](../layers/) · [SKILL.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/SKILL.md)

## `kiwibeat generate`

如果希望由命令行调用自己的模型，在终端设置以下环境变量，使用兼容 OpenAI 的接口。只通过环境变量提供密钥。下面的示例从文字生成横幅，将已校验的 DSL 写入 `out/banner/dsl.json`。

- `KIWIBEAT_LLM_BASE_URL` → `https://your-endpoint.example/v1`
- `KIWIBEAT_LLM_API_KEY`
- `KIWIBEAT_MODEL`

```bash
kiwibeat generate --request examples/text-only/request.json --out out/banner
kiwibeat convert --input out/banner/dsl.json --out out/banner/preview
```

## 换图并修改时长

先运行[快速开始](../getting-started/)里的礼盒示例。以下两个请求都将 `base_dsl` 指向 `out/celebration-gift/final.json`。

`replacement_assets` 替换 `gift` 图片，`meta_overrides` 将总时长改为 3 秒。这个请求没有 `edit_instruction`，`prepare` 返回 `code_only: true`，运行 `check` 时省略 `--input`。

```bash
kiwibeat prepare --request examples/edit/code-only-request.json --out out/edit/ctx
kiwibeat check --context out/edit/ctx --output out/edit/final.json
kiwibeat convert --input out/edit/final.json --context out/edit/ctx --out out/edit/preview
```

## 只调整指定图层

`target_layers` 将修改范围限定为 `gift`。脚本按 `edit_instruction` 调整缩放，让较大的新图放进原来的位置。`meta_overrides` 将总时长改为 5 秒。

```bash
out=out/edit-targeted
kiwibeat prepare --request examples/edit/targeted-request.json --out "$out/ctx"
python examples/edit/make_raw.py "$out/ctx" "$out/raw.json"
kiwibeat check --context "$out/ctx" --input "$out/raw.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --context "$out/ctx" --out "$out/preview"
```

[examples/edit](https://github.com/galacean/kiwi-beat/tree/main/examples/edit) · [CLI 参考](../cli/)
