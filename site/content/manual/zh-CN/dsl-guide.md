# 动效 DSL 入门

KiwiBeat 用一套基于 JSON 的动效 DSL（领域专用语言）约定画布、图层和关键帧的写法。AI 和人可以编辑同一份源文件。比如“让礼盒落地时弹一下”，可以拆成下降、挤压、回弹三段，分别修改和校验。

## 从请求到成片

`request.json` 记录创作意图和素材路径。`prepare` 把本次任务的写法和限制写入 `ctx/system_prompt.md`。模型、Agent 或脚本按同一约定写出草稿，`check` 结合素材上下文校验，`convert` 通过 Design Bridge 导出。

```text
request.json → prepare → ctx/
ctx/ + raw.json → check → final.json
ctx/ + final.json → convert → lottie.json + ge.json
```

## 画布与图层

### meta

`name` 是名称。`width`、`height` 是画布像素尺寸，`duration` 以秒计，`fps` 是每秒帧数，`loop` 控制循环。

### layers[]

每层有唯一的 `id`、`name`、`type`、宽高、`description` 和以秒为单位的 `time_range`。图片层 `layer` 引用 `asset`，文字层 `text` 保存文字和样式，`null` 用于编组。

### parent · children

将子层放入组的 `children`，同时把子层的 `parent` 设为组 ID。在 [`celebration-gift`](../getting-started/) 示例中，`cta` 组让按钮底板和标签一起缩放。

### position · anchor

`position` 指定锚点在父坐标系中的位置，初始 z 越大，同级图层越靠前。`anchor` 使用图层局部坐标，保持静态。

### rotation · scale · opacity

`rotation` 的 z 分量以度计。`scale` 的 `[1, 1, 1]` 表示原尺寸。`opacity` 范围为 0 到 1，子层需单独设置透明度。

## 读懂一段缩放

静态属性用 `a: false` 和 `value`。礼盒宽 377、高 392 像素，把锚点放在底边中点，挤压时底部就不会滑动。

```json
{"anchor": {"a": false, "value": [188.5, 392, 0]}}
```

动画属性用 `a: true` 和 `animation` 数组。下面仅摘出礼盒图层 `gift` 的第三段缩放，对应首页展示的 `gift.scale.animation[2]`。

```json
{
  "t": [0.45, 0.53],
  "start": [0.94, 1.07, 1],
  "end": [1.08, 0.92, 1],
  "easing": [0.16, 1, 0.3, 1]
}
```

`t` 是起止秒数。这 80 毫秒内，礼盒从宽 94%、高 107% 变到宽 108%、高 92%。`easing` 是三次贝塞尔曲线的两个控制点 `[x1, y1, x2, y2]`，控制变化的快慢。

## 校验与复用

同一属性的片段按时间衔接，可见时上一段的 `end` 要等于下一段的 `start`。需要停顿时，让一段的起止值相同。图片层沿用 `ctx/context.json` → `layers[].slot_url` 中的地址。粒子层只放在顶层，按 `particle_contract.writable` 修改。

保留校验后的 DSL、`ctx/` 和原始素材，以便后续换图和定向修改。对照下面的检查表和校验器，可将同样的检查接入自己的生成流程。

## 运行一份完整的 DSL

只需完成[快速开始](../getting-started/)中的安装。打开 [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json)，它只有一个文字层。看 `position.animation` 中的 y 坐标，第一秒从 224 减到 176，标题上移 48 像素，第二秒回到原处。

在仓库根目录运行以下命令，不需要图片或模型密钥。

```bash
src=examples/motion-dsl
out=out/title
kiwibeat prepare --request "$src/request.json" --out "$out/ctx"
kiwibeat check --context "$out/ctx" --input "$src/title.json" --output "$out/final.json"
kiwibeat convert --input "$out/final.json" --out "$out/preview"
```

打开 `out/title/preview/index.html` 查看两秒循环。想让标题升得更高，可以复制 `title.json`，把两处 `176` 都改为 `144`。将 `check` 的 `--input` 指向副本，重新校验和导出。

[动效 DSL 规范](../motion-dsl/) · [修改礼盒动效](../edit-motion/) · [dsl-checklist.md](https://github.com/galacean/kiwi-beat/blob/main/skills/kiwi-beat/references/dsl-checklist.md) · [kiwibeat/core/validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators)
