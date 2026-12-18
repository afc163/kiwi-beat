## KiwiBeat

用 AI 把文字、图片或分层素材做成可编辑的动画。想让按钮晚半秒出现？只要移动按钮图层的关键帧，其他图层的节奏不变。

> **让礼盒落地回弹**
>
> 示例脚本 `make_raw.py` 在本地生成 4 秒循环动画。打开预览，查看礼盒回弹、星光迸发和彩纸飘落的效果。
>
> Python 3.9+ · Node.js 20.19+ · 无需模型密钥
>
> [快速开始](./getting-started/) [查看全部示例](./examples/)

## 从手头的素材开始

- [用文字生成动效](./generation/) 告诉 Agent 你想要的动作，例如“让标题缓慢上移，再弹回原位”。
- [拆分一张海报](./layers/#ming-gemini) 用 Ming 或 Gemini 把背景、商品和按钮拆成独立图层。
- [导入已有图层](./layers/) 从底到顶列出图片，指定每层在画布上的位置和尺寸。
- [只改一个关键帧](./edit-motion/) 把礼盒落地时的压缩量从 8% 调到 20%，保持回弹时间不变。

## 选择工作流

| 谁来写 DSL？ | 步骤 |
| --- | --- |
| 自己、Agent 或本地脚本（如 `make_raw.py`）编写。CLI 无需模型密钥。 | `prepare` → 编写草稿 → `check` → `convert` |
| CLI 调用模型编写。需配置接口地址、密钥和模型名。 | `generate` → `convert` |

## 保留源文件，继续编辑

礼盒示例的输出在 `out/celebration-gift/`。其中，`final.json` 是可编辑的动效源文件（DSL），`ctx/` 保存校验和绑定粒子所需的上下文。请把两者和原始素材一起保留。

- [动效 DSL 入门](./dsl-guide/) 从 `title.json` 入手，改两个数值，让标题升得更高。
- [动效 DSL 规范](./motion-dsl/) 查图层和关键帧的字段定义，下载 JSON Schema。
- [CLI 参考](./cli/) 查校验与导出命令，定位报错的图层和字段。

## 预览与导出

打开输出目录里的 `preview/index.html`，切换播放器，对比同一段动画。

- **Lottie** 播放普通图层，可以看到礼盒回弹和按钮出现。
- **Galacean Effects** 还会播放粒子，能看到彩纸和星光。

[Design Bridge](https://galacean.github.io/design-bridge/zh-CN/manual/kiwi-beat/) · [GitHub](https://github.com/galacean/kiwi-beat)
