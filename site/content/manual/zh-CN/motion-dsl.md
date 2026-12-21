# 动效 DSL 规范

KiwiBeat 动效 DSL 用 JSON 描述一段动画的画布、图层和变化过程。生成器按这份协议写出 `raw.json`，编辑器可以继续修改 `kiwibeat check` 输出的 `final.json`。两份文件共用下列字段定义。

`request.json` 记录创作要求，`ctx/` 保存素材和约束。导出时，`convert` 将动效源文件转换为 Lottie 和 Galacean Effects 各自的播放格式。

[JSON Schema · Draft 2020-12](https://galacean.github.io/kiwi-beat/schemas/motion-dsl.schema.json) · [动效 DSL 入门](../dsl-guide/) · [修改礼盒动效](../edit-motion/)

本文以 KiwiBeat 0.1.0、`@galacean/dsl-ir` 1.0.0 为基准。字段后的 `?` 表示可选，其余必填。`[1..]` 表示非空数组。数字必须有限，单位为像素、秒和度。Schema 面向新写入的文件，拒绝未声明字段。兼容旧文件时，CLI 还可能补齐或修正部分数据。不要给动效对象额外添加 `version` 或 `$schema`。

## 合成与画布 · meta

```text
Composition
  meta            Meta
  layers          (Layer | ParticleLayer)[1..]

Meta
  name            string
  width, height   number > 0  (px)
  duration        number > 0  (s)
  fps             number > 0  (frames/s)
  loop            boolean
  background_color?  Hex | null
```

根对象只含 `meta` 与 `layers`。`width`、`height` 要与请求画布一致，`fps` 可为正小数。`loop` 控制循环。`background_color` 可省略或写 `null`，表示未指定背景色。`Hex` 接受 `#RGB`、`#RRGGBB`、`#RRGGBBAA`。时间始终用秒，转换器再按 `fps` 换算帧。

## 普通图层 · Layer

```text
id                string
name              string
type              "layer" | "text" | "null"
width, height     number >= 0  (px)
description
  self            string
  composite       string
parent?           string | null
children?         Layer[]
time_range?       [start, end]  (s)
position          Property<Vec3>
anchor            Static<Vec3>
rotation          Property<Vec3>
scale             Property<Vec3>
opacity           Property<Unit>

"layer"           + asset: Asset
"text"            + text: TextFields
"null"            —
```

每层用全树唯一、非空白的 `id` 供引用和定向编辑，`name` 仅供显示。`description` 是必填对象，`self` 描述自身，`composite` 描述包含子层的整体。`time_range` 表示显示区间，满足 `0 ≤ start ≤ end ≤ duration`，省略时覆盖全片。零时长没有可见区间。

按 `type` 选择内容。图片层 `"layer"` 必须有 `asset`，宽高都大于零。文字层 `"text"` 有 `text` 块。组 `"null"` 是字符串，不是 JSON 空值，组本身不绘制内容。三者均可嵌套普通图层。粒子层的字段单独定义。

根层的 `parent` 可省略或为 `null`。新建编组时将子层放入 `children`，同时让子层的 `parent` 指向组 ID。若两者都存在，必须一致。引用不能悬空或成环。空子层数组可以省略。

## 坐标、变换与透明度

画布原点在左上，x 向右、y 向下。`position` 是锚点在父坐标系内的位置，根层使用画布坐标。同级初始 z 越大越靠前，组的 z 决定整个子树与其他组的前后关系。排序时给不同层设置不同的 z，不要靠数组顺序或动画改变层序。

`anchor` 是图层局部的固定支点。对于未旋转、原尺寸的图片，左上角等于 `position.xy − anchor.xy`。例如宽 100、高 80 的图片，以 `[50, 40, 0]` 为锚点，放到 `[320, 180, 1]` 时左上角是 `(270, 140)`。

`rotation` 是三轴角度，平面旋转用 `[0, 0, angle]`。`scale` 是三轴倍率，`[1, 1, 1]` 表示原尺寸。`opacity` 为 0 时透明，为 1 时不透明。子层继承父层的位移、缩放和旋转。需要整组淡出时，为每个可见子层设置透明度。

## 属性与关键帧 · Segment

```text
Unit             number in [0, 1]
Vec3             [number, number, number]
Static<T>        { a: false, value: T }
Property<T>      Static<T> | { a: true, animation: Segment[1..] }

Segment
  t              [startTime, endTime]  (s)
  start, end     Vec3 | [Unit]
  easing         [x1, y1, x2, y2]
  out?, in?      Vec3  (position)
```

`a` 是布尔开关。为 `false` 时只给 `value`，为 `true` 时只给非空的 `animation`。同一属性各段的 `t` 使用合成时间轴，满足 `0 ≤ t0 < t1 ≤ duration`。后一段的起始时刻和值要等于前一段的结束时刻和值。保持不动也写一段，让 `start` 与 `end` 相同。

`easing` 是时间三次贝塞尔曲线，两个 x 均在 [0, 1]，y 可超出此范围。`[0, 0, 1, 1]` 表示线性。只有 `position` 允许空间切向量，`out` 相对起点、`in` 相对终点，二者与 `easing` 作用不同。

```json
{
  "a": true,
  "animation": [
    { "t": [0, 0.25], "start": [0], "end": [1], "easing": [0.16, 1, 0.3, 1] },
    { "t": [0.25, 2], "start": [1], "end": [1], "easing": [0, 0, 1, 1] }
  ]
}
```

上例是透明度轨道。0.25 秒从透明变为不透明，保持到第 2 秒。注意静态透明度的 `value` 是数字，动画端点必须是单元素数组。位移、缩放、旋转的端点都要写三个数字，`anchor` 只能是静态值。

## 图片素材 · Asset

```text
source = "user"
  url             string
  prompt          ""
  format?         ""

source = "llm_svg"
  format          "svg"
  svg             string
  prompt          string
  url?            "" | URL
```

`user` 引用用户图片。将 `ctx/context.json` 中的 `layers[].slot_url` 原样写入 `url`，每次输入都对应一层。使用绝对 URL、`file:///` 或 Data URL。`prompt` 为空字符串，`format` 省略或为空。保留源图比例与请求指定的层序。

`llm_svg` 存放内联静态图形。`prompt` 说明画面内容，`svg` 提供单个完整 SVG，写明命名空间、宽高和从 `0 0` 开始的 `viewBox`。建议 `url` 留空，避免转换器优先采用外部资源。禁止脚本、事件、外链和 SVG 动画。用 DSL 变换表达运动。

## 文字样式 · TextFields

```text
content           string
size              number > 0  (px)
color             Hex
font?             string
align?            "left" | "center" | "right"
letter_spacing?   number  (px)
```

`content` 是文字，`font` 是播放设备上的字体名，`size` 是字号，`letter_spacing` 是额外字距，可为负。`align` 决定第一行基线上哪个点与 `position` 对齐。居中时 x 表示文字中心。

推荐写入 `layer.text`。CLI 也接受将这组字段直接写在图层上的草稿，`check` 会将其收进 `text`。不要混用两种写法。CLI 以已有的嵌套对象为准，移除 `line_height`，Schema 直接拒绝混写和此字段。

## 粒子图层 · ParticleLayer

```text
id, name          string
type              "particle"
width, height     number > 0  (px)
description       { self: string, composite: string }
position          Static<Vec3>
particle.shape    object
particle.options
  maxCount        integer in [1, 16384]
  startLifetime   Expression  (s, > 0)
particle.emission
  rateOverTime    Expression  (/s, >= 0)
  bursts?         Burst[]

Expression        [0, n] | [4, [min, max]]
Burst
  time            number >= 0  (s)
  count           integer >= 0
  cycles?         integer >= 0
  interval?       number >= 0  (s)
```

新建粒子层时，从 `ctx/context.json` 的 `particle_effects[].particle_layers` 整层复制到顶层。`position` 表示粒子框中心与层序。保留宽高比。不要补普通层的 `asset`、`children`、`time_range` 或动画变换。

`particle.shape` 是由源场景提供的只读对象，内部结构由发射器决定。Schema 只检查它是对象。`id`、`name`、`type`、`description` 和 `shape` 保持原值。以本次 `particle_contract.writable` 及其上下界为准。

`maxCount` 是同时存活的粒子上限，实际预算可能低于播放器上限。`startLifetime` 是生命周期，`rateOverTime` 是每秒发射量。`[0, n]` 表示常量，`[4, [min, max]]` 表示随机范围，要求 `min ≤ max`。寿命必须为正，发射率允许为零。

`time` 从粒子层激活起算，`count` 是每轮数量。`cycles` 为 1 时只发射一次，省略或为 0 时重复至图层结束。重复时必须给出正的 `interval`。有限轮次的最后一次发射需满足 `time + (cycles − 1) × interval < 图层时长`。

```json
{
  "rateOverTime": [0, 0],
  "bursts": [{ "time": 0.45, "count": 20, "cycles": 3, "interval": 0.5 }]
}
```

上例只展示 `emission`。在 0.45、0.95 和 1.45 秒各发射 20 个粒子。

## 完整示例

下面是仓库中 [title.json](https://github.com/galacean/kiwi-beat/blob/main/examples/motion-dsl/title.json) 经 `check` 规范化后的完整文件。一秒上移 48 像素，一秒返回。可以直接保存为 JSON。

```json
{
  "meta": {
    "name": "Floating title", "width": 640, "height": 360,
    "duration": 2, "fps": 30, "loop": true
  },
  "layers": [{
    "id": "title", "name": "KiwiBeat", "type": "text",
    "parent": null, "children": [],
    "width": 320, "height": 80, "time_range": [0, 2],
    "description": {
      "self": "Green KiwiBeat title",
      "composite": "Green KiwiBeat title"
    },
    "text": {
      "content": "KiwiBeat", "font": "AlibabaPuHuiTi", "size": 64,
      "color": "#609321", "align": "center"
    },
    "anchor": { "a": false, "value": [0, 0, 0] },
    "position": {
      "a": true,
      "animation": [
        {
          "t": [0, 1], "start": [320, 224, 0], "end": [320, 176, 0],
          "easing": [0.45, 0, 0.55, 1]
        },
        {
          "t": [1, 2], "start": [320, 176, 0], "end": [320, 224, 0],
          "easing": [0.45, 0, 0.55, 1]
        }
      ]
    },
    "rotation": { "a": false, "value": [0, 0, 0] },
    "scale": { "a": false, "value": [1, 1, 1] },
    "opacity": { "a": false, "value": 1 }
  }]
}
```

## 验证文件与定位错误

安装项目后，在仓库根目录运行以下命令。第一步只验证文件结构，可离线使用本地 Schema。成功时没有输出。若看到 `ValidationError`，根据报错路径检查字段类型、数组长度及分支。

```bash
python -m pip install "jsonschema>=4.18"
python - <<'PY'
import json
from pathlib import Path
from jsonschema import Draft202012Validator

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = read("site/public/schemas/motion-dsl.schema.json")
Draft202012Validator(schema).validate(read("examples/motion-dsl/title.json"))
PY
```

第二步运行 KiwiBeat。`check` 负责跨字段和上下文约束，例如 ID 唯一性、时间连续性、资源对应、图层关系、画布尺寸以及粒子预算。生成流程还要求至少有一条动画轨道或一个粒子层。编辑已有文件时，`target_layers` 和可编辑范围由请求及上下文限定。

按[动效 DSL 入门](../dsl-guide/)中的命令运行 `title.json`，将 `out/title/final.json` 与输入对比，打开 `out/title/preview/index.html` 查看效果。

- 将 `position.animation[1].t` 改为 `[1, 3]` 能通过结构校验，但超出了 2 秒总时长。`check` 会返回 `MODEL_RESULT_INVALID`。将时间改回 `[1, 2]`。
- 只把第二段起点的 y 改为 175 会造成跳变。此例为 30 fps，`check` 会插入一帧过渡。要保持连贯，请同时修改前一段的终点和后一段的起点。

[CLI 参考](../cli/) · [validators](https://github.com/galacean/kiwi-beat/tree/main/kiwibeat/core/validators) · [particle_contract.py](https://github.com/galacean/kiwi-beat/blob/main/kiwibeat/core/particle_contract.py) · [validate.mjs](https://github.com/galacean/kiwi-beat/blob/main/bridge/validate.mjs)
