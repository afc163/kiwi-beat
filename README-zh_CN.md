<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./site/public/brand-mark-dark.svg">
    <img src="./site/public/brand-mark.svg" width="40" height="40" align="top" alt="">
  </picture>
  KiwiBeat
</h1>

[English](./README.md) | 简体中文

KiwiBeat 是一个用于生成、校验和编辑结构化动效数据的 AI 动效 Agent（提供 Python CLI 与 Agent Skill）。它支持结合自然语言、用户提供的独立图层素材或单张静态图片（自动拆层）生成可编辑动效 DSL，内置几何与语法校验纠错、粒子预设绑定及局部定向换图编辑，并通过
[Design Bridge](https://github.com/galacean/design-bridge) 生成 Lottie 与 Galacean Effects JSONScene。

## 一句话安装技能并生成动效

把下面这句话发给 Codex、Claude Code 或其他能联网并执行本地命令的 Agent。无需准备素材或另配模型密钥。

```text
请克隆 https://github.com/galacean/kiwi-beat 并安装 kiwi-beat 技能、CLI 和转换桥，
运行 examples/neon-drive，生成一段 4 秒循环的像素跑车动画，让跑车喷出蓝色尾焰，加速穿过霓虹夜景，
校验后打开预览页并告诉我文件路径。
```

如果预览没有自动打开，用浏览器打开 Agent 返回的 `preview/index.html`。

<p align="center">
  <a href="./examples/neon-drive"><img src="./site/content/manual/zh-CN/getting-started/neon-drive.webp" alt="红色像素跑车喷出蓝色尾焰，沿着落日下的城市高架加速" width="720"></a>
</p>

## 目录

- [安装](#安装)
- [使用](#使用)
- [按素材情况选择用法](#按素材情况选择用法)
- [命令与模块](#命令与模块)
- [兼容性](#兼容性)
- [示例与文档](#示例与文档)
- [相关项目与致谢](#相关项目与致谢)
- [贡献](#贡献)
- [许可证](#许可证)

## 安装

环境要求：Python 3.9+，Node.js 20.19+。

```bash
git clone https://github.com/galacean/kiwi-beat.git
cd kiwi-beat
pip install -e .            # 旧版 pip 若报错请先执行 python -m pip install -U pip
npm --prefix bridge ci      # 安装 Design Bridge 转换器与预览页播放器
```

使用 GNU Make 时，可在仓库根目录执行 `make install` 完成以上两步安装。CLI 和转换桥无需安装 pnpm 或文档站依赖。

若使用非可编辑安装（`pip install .`）且不在仓库根目录运行，请设置 `KIWIBEAT_BRIDGE_DIR=/path/to/kiwi-beat/bridge`。

## 使用

### 1. 作为 Agent Skill 使用（推荐，免配模型密钥）

将 [`skills/kiwi-beat`](./skills/kiwi-beat) 复制或软链到编码 Agent 的技能目录（Claude Code 为 `~/.claude/skills/kiwi-beat`，Codex / Antigravity 为 `.agents/skills/kiwi-beat`），直接用自然语言描述动效需求即可。

### 2. 接入自有模型使用（命令行）

```bash
export KIWIBEAT_LLM_BASE_URL=https://your-endpoint.example/v1  # OpenAI 兼容接口地址
export KIWIBEAT_LLM_API_KEY=...                                # 模型访问密钥
export KIWIBEAT_MODEL=your-model-name                          # 生成动效所用的模型名

kiwibeat generate --request examples/particles/celebration-gift/request.json --out out/gift # 生成并校验 DSL
kiwibeat convert  --input out/gift/dsl.json --out out/gift/preview                          # 导出 Lottie、GE 与预览
```

可选环境变量（`KIWIBEAT_VISION_MODEL`、`KIWIBEAT_FALLBACK_MODELS`、`KIWIBEAT_SPLITTER`、`KIWIBEAT_SPLIT_API_KEY` 等）见 `kiwibeat/config.py`。密钥仅从环境变量读取，日志与输出自动脱敏。

## 按素材情况选择用法

### 已有拆分好的图层素材

直接传入背景与独立前景透明 PNG，可同时挂载内置粒子预设，或对已有动效结果做局部定向换图与精修。

| 横版营销横幅（多向错峰弹入 + 立体心跳震动） | 竖屏福利弹窗（图层 + `sparkle_burst` 粒子） |
| :---: | :---: |
| <img src="./docs/assets/showcase-layers-banner.gif" alt="横版图层营销动效" height="228"> | <img src="./docs/assets/showcase-layers-popup.gif" alt="竖屏签到福利弹窗动效" height="228"> |

```text
用 bg.png、heart.png、play_badge.png、ticket.png、copy_left.png、copy_right.png、cta.png 做一个 4 秒促销横幅：
3D 爱心弹性挤压落地，播放标与 11.11 票券从两侧斜冲卡位；随后爱心做咚-咚立体泵动并将双角标向外震开回弹。
```

```text
用签到弹窗的各个图层做一个 4 秒福利揭晓弹窗动效，礼盒弹入开启时迸发 sparkle_burst 星尘，四枚金币错峰悬浮。
```

### 只有单张图片

无论是海报、活动头图、商品图还是任意单张静态图片，都可先通过 `kiwibeat split` 拆解出干净背景与可独立运动的前景透明图层，再生成动效。支持以下两类拆图模型（完整参数详见 **[拆层调用与配置指南](./skills/kiwi-beat/references/split.md)**，也可直接让你的 AI Agent 阅读该指南代为配置与调用）：

- **Ming（`ming-image-0.1-design-layer`）**
  - 国内在线调用：[Ant Digital MaaS 模型服务](https://maas.antdigital.com/models/modelservice-1788923727244001352)（`https://maas-api.antdigital.com/v1`）
  - 海外在线调用：[Novita AI 接入指南](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/)（`https://api.novita.ai/openai/v1/images/edits`）
  - 开源仓库与私有化部署：[inclusionAI/Ming-Image](https://github.com/inclusionAI/Ming-Image) · [Hugging Face 模型权重](https://huggingface.co/inclusionAI/Ming-Image-0.1-Design-Layer)
- **Nano Banana**
  - 宿主内置免密钥拆层：在内置 Nano Banana 的宿主（如 Antigravity）中分离前景与背景，或从 [Google AI Studio](https://aistudio.google.com/) 导出对齐图层后通过 `kiwibeat split --from-layers` 本地裁剪组装
  - 在线接口调用：支持 Gemini Interactions 图层分解接口（`KIWIBEAT_SPLITTER=gemini`）

<p align="center">
  <img src="./docs/assets/showcase-single-split.gif" alt="单张静态图片拆解为独立透明图层并生成动效全流程" width="860">
</p>

```text
先把 poster.png 拆成干净背景及独立前景图层（3D 红包福袋与黄色闪电拆开分别运动），
首尾无缝循环：红包柔和悬浮，黄色闪电独立高频电击弹跳，并在红包后方点亮 sparkle_burst 星尘闪光。
```

### 没有任何现成图片素材

需要 3D 质感或丰富视觉画面时，推荐前置拼接生图模型或生图 Skill（如 Nano Banana、[`Ming-Image-Design`](https://huggingface.co/inclusionAI/Ming-Image-0.2-Design)、FLUX 等），按 **「前置生图 → 自动拆层 → 挂载粒子生成动效」** 串联执行；轻量徽章或信息卡片也可直接由自然语言生成矢量与文字动效。

| 第 1 步：前置生图模型产出单张原图 | 第 2–3 步：自动拆层 + `golden_rain` / `sparkle_burst` 粒子动效 |
| :---: | :---: |
| <img src="./docs/assets/showcase-gen-mascot.jpg" alt="前置生图产出的游戏奖励海报" height="240"> | <img src="./docs/assets/showcase-gen-mascot.gif" alt="拆层并挂载金币雨与星尘粒子后的游戏动效" height="240"> |

```text
先生成一张云朵上的 3D 星星吉祥物抱钻石游戏签到海报（含顶部 DAILY BONUS 丝带与底部 CLAIM +100 按钮），
再将它拆成独立图层，挂载 golden_rain 金币红包雨与 sparkle_burst 星尘粒子，生成 4 秒奖励揭晓动效。
```

## 命令与模块

| 命令 / 模块 | 用途 | 文档 |
| --- | --- | --- |
| `kiwibeat split` | 将单张平面图像拆解为透明图层并写出 `request.json`（支持在线接口或 `--from-layers`，可交由 AI 按指南自动配置） | [调用指南](./skills/kiwi-beat/references/split.md) · [示例](./examples/split/README.md) |
| `kiwibeat prepare` | 测量图层尺寸坐标、生成看图预览，并写出 DSL 规范与请求上下文 | [request.md](./skills/kiwi-beat/references/request.md) |
| `kiwibeat enrich` | 调用看图模型为各图层补充一句话视觉角色摘要 | [SKILL.md](./skills/kiwi-beat/SKILL.md) |
| `kiwibeat check` | 执行 DSL 语法、几何边界、层序、粒子契约与 Design Bridge 校验及自动修复 | [dsl-checklist.md](./skills/kiwi-beat/references/dsl-checklist.md) |
| `kiwibeat generate` | 连接自有模型执行提示词组装、生成、校验与带诊断重试闭环 | [error-codes.md](./docs/error-codes.md) |
| `kiwibeat convert` | 将通过校验的 DSL 转换为 Lottie、Galacean Effects JSONScene 与独立预览页 | [particles.md](./skills/kiwi-beat/references/particles.md) |
| `kiwibeat presets` | 查看、生成请求模板或导出九套内置 2.5D 粒子预设（`bubbles`、`confetti`、`sparkle_burst`、`golden_rain`、`fire_embers`、`ambient_dust`、`snow_drift`、`petal_breeze`、`neon_pixels`） | [presets/README.md](./kiwibeat/presets/README.md) |
| [`skills/kiwi-beat`](./skills/kiwi-beat/SKILL.md) | 覆盖拆层规划、分镜编排、生成校验与局部编辑的 Agent Skill | [SKILL.md](./skills/kiwi-beat/SKILL.md) |
| [`bridge/`](./bridge/package.json) | 基于 `@galacean/dsl-ir`、`@galacean/lottie-ir` 与 `@galacean/ge-ir` 的 Node 校验与转换桥 | [DSL 校验与导出原理][design-bridge-guide] |

[design-bridge-guide]: https://galacean.github.io/design-bridge/zh-CN/manual/kiwi-beat/

## 兼容性

| 模块 | 运行环境与入口说明 |
| --- | --- |
| `kiwibeat`（Python CLI 与核心） | Python 3.9+；通过 `pip` 安装（`setuptools >= 77`），提供 `kiwibeat` 与 `python -m kiwibeat` 入口 |
| `bridge/`（Design Bridge 转换桥） | Node.js 20.19+；ESM 脚本，调用 `@galacean/dsl-ir`、`@galacean/lottie-ir`、`@galacean/ge-ir` 与 `@galacean/animation-ir` |
| `kiwibeat split`（单图拆层） | 支持 `ming`（[Ant Digital MaaS](https://maas.antdigital.com/models/modelservice-1788923727244001352)、[Novita AI](https://blogs.novita.ai/ming-image-0-1-design-on-novita-ai/)、私有化部署 [`Ming-Image`](https://github.com/inclusionAI/Ming-Image)）、`gemini` 及免密钥 `--from-layers`；详见[调用指南](./skills/kiwi-beat/references/split.md) |
| 粒子预设与浏览器预览 | 粒子图层由 Galacean Effects（WebGL）渲染；Lottie 产物完整包含所有常规图片、矢量与文字图层动画 |

请求字段、粒子参数范围与格式细节请以 [`skills/kiwi-beat/references/`](./skills/kiwi-beat/references) 下各参考文档为准。

## 示例与文档

- [动效 DSL 规范](./site/content/manual/zh-CN/motion-dsl.md) 定义图层、时间轴、素材和粒子的字段与约束。用 [JSON Schema](./site/public/schemas/motion-dsl.schema.json) 检查文件结构，再用 `kiwibeat check` 验证图层关系、时间连续性和素材引用。
- [动效 DSL 示例](./examples/motion-dsl/title.json) 用一个文字图层演示如何用 JSON 描述两秒循环。对照[创作请求](./examples/motion-dsl/request.json)，可以直接修改关键帧，再用 `check` 和 `convert` 校验与导出。
- [示例目录](./examples) 提供单图拆层、3D 海报粒子动效、白名单局部换图编辑及纯文字生成的完整可运行用例。
- [Skill 与参考手册](./skills/kiwi-beat/SKILL.md) 及 [错误码文档](./docs/error-codes.md) 说明拆层配置调用、商业分镜编排与命令行诊断码。
- 在 [GitHub Issues](https://github.com/galacean/kiwi-beat/issues) 报告问题或提出功能请求。

## 相关项目与致谢

KiwiBeat 的完整动效工作流离不开以下兄弟开源项目的协同支持，特此致谢：

- **[Design Bridge](https://github.com/galacean/design-bridge)** — KiwiBeat 底层的跨格式校验与转换基座。感谢 Design Bridge 与 [Galacean Effects](https://github.com/galacean/effects-runtime) 团队提供基于 Animation IR 的统一中间表示、粒子绑定及 Lottie / Galacean Effects 双端编译能力。
- **[Ming-Image](https://github.com/inclusionAI/Ming-Image)** — 感谢 inclusionAI 团队开源 `Ming-Image-Design` 视觉生成与 `Ming-Image-Design-Layer` RGBA 图层分解模型，为 KiwiBeat 的「单图自动拆层 → 动效生成」及「前置生图 → 拆层 → 动效」工作流提供了核心视觉拆解能力。

## 贡献

在仓库根目录激活 Python 虚拟环境后，用 GNU Make 安装开发依赖并运行 Python 和转换桥测试。

```bash
make install-dev
make test
```

欢迎通过 [GitHub Pull Request](https://github.com/galacean/kiwi-beat/pulls) 贡献代码。请说明受影响的模块、验证命令、兼容性影响，以及相关测试夹具或素材资源的授权信息。

## 许可证

[MIT](./LICENSE) © 2026-present Ant Group Co., Ltd. 第三方软件声明见 [NOTICE](./NOTICE)。
