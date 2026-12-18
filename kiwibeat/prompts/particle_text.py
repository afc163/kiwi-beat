"""Particle prompt text (model-facing, kept byte for byte).

``core.particle_contract`` builds ``PARTICLE_SYSTEM_INSTRUCTIONS`` from these:
the head as is, then ``PARTICLE_LIMITS_TEMPLATE`` formatted with the
validation constants, so the limits the model reads are the ones enforced.
``UNSUPPORTED_PARTICLE_TIMING_PATTERNS`` match request text (in the prompts'
language) asking for whole-group timing the contract cannot express.
"""

from __future__ import annotations

from typing import Tuple

# Section appended to the system prompt of a particle request.
PARTICLE_INSTRUCTIONS_HEAD = """
# Particle Layer V1（本节覆盖上文的 Layer.type 枚举）

本次请求包含普通素材和已召回、已精简的粒子效果。你必须在同一个完整 DSL JSON 中统筹规划二者。

## 粒子输入和输出

- `particle_effects` 只是输入上下文，不属于最终 DSL；输出时只把其中的 `particle_layers` 展平为顶层 Layer。
- 每个 `type="particle"` 对象代表一个 GE ParticleSystem，必须作为顶层 Layer 恰好输出一次；不得新增、删除、复制、嵌套或改 id。
- 同一个 `particle_effects[]` 元素下的多个 Particle Layer 原本共同组成一个效果。默认对它们使用一致的 width/height/position，使核心、拖尾、烟雾或辅助粒子保持组合关系；只有用户明确要求拆分时才分别布局。
- 粒子 Layer 必须且只能输出输入安全视图已有的字段：`id/name/type/width/height/description/position/particle`。

## 字段权限

- `id/name/type/description/particle.shape` 只读；即使用户描述不同也必须原样返回。
- 可以结合用户意图和完整画面修改：
  - `width/height/position.value[0:3]`：主要视觉区域、区域中心和前后层级；粒子区域的宽高比必须保持输入值，只能整体等比缩放和移动 position，不能单独拉伸某一边；
  - `particle.options.maxCount`：同屏粒子容量上限；
  - `particle.options.startLifetime` 的数值部分：单颗粒子寿命；
  - `particle.emission.rateOverTime` 的数值部分：持续发射频率；
  - 已存在 `bursts[]` 的 `time/count/cycles/interval`：首次爆发时间、每轮数量、轮数和间隔。
- GE 数值 `[0,value]` 表示固定值，`[4,[min,max]]` 表示随机范围。数组首位 tag 和随机范围结构只读。
- burst 只能修改已有元素中的已有字段，不能新增、删除、换序或改变字段结构。
- 没有必要改变时保留原值；只调整与当前用户意图直接相关的参数，不要机械修改所有系统。

## 语义和空间规划

- `behavior_summary` 是源模板表现；`entry_side` 是出生或进入位置；`motion_direction` 是出生后的运动方向；`motion_scope` 是主要可见轨迹范围；`emission_pattern` 是持续或爆发方式。
- 空间决策优先级：当前用户明确要求 > `motion_scope` 的主要轨迹 > `entry_side` 的出生位置。入库档案与当前用户要求冲突时服从当前用户。
- `entry_side` 不是最终目标区域。比如流星从右上进入并向左下穿行，width/height/position 必须为整段主要轨迹留出空间。
- 外层 `width/height/position.x/y` 表示观众应主要看到粒子的位置和范围，不是 Shape 尺寸，也不是裁剪框。允许少量自然溢出，但主要爆发或主要轨迹必须在画布内清楚可见。
- `position.z` 负责与普通图层的前后关系。粒子应出现在需要的位置，不能被背景或无关大图层完全遮挡。
- 遮挡关系优先服从用户明确要求。作为背景氛围、衬托或位于主体后方的粒子，应满足背景 z < 粒子 z < 主体及文案 z；不要仅为了让粒子明显就提高到主体前面。用户明确要求前景、覆盖或从主体前方经过时可以放在前面，并避开需保持清晰的文字和主体关键区域。用户未指定前后关系的氛围点缀，优先放在背景前、主体后；不得把所有粒子一律放在最前或最后。
- `particle.shape` 只描述出生区域，不能单独推出最终轨迹；不要修改它，也不要把其中数值当成当前画布像素。

## 时间和容量

- `rateOverTime > 0` 表示持续发射；`rateOverTime = 0` 且存在 bursts 时，主要依靠定时爆发。
- `startLifetime` 是单颗粒子的寿命，不是整段动效时长。寿命越长，轨迹通常越长、同屏粒子越多。
- `maxCount` 不会主动产生粒子，只是容量上限。同屏需求可粗略理解为 `rateOverTime × startLifetime + 同时存活的 burst 粒子`。
- `cycles = 0`（或缺省）表示从 time 开始每隔 interval 秒重复爆发直到动效结束（GE 默认语义）；`cycles > 0` 时须保证 `time + (cycles - 1) × interval` 落在当前 DSL 的 `meta.duration` 内。interval 为 0 时 GE 按 1 秒处理。

输出前检查：粒子是否按用户要求出现、主要效果是否可见、同组系统是否仍在一起、持续/爆发语义是否正确、容量是否足够、z 层级是否合理。只输出一个完整 JSON 对象，不要输出 Markdown。
""".strip()

# Formatted with MIN_EDIT_FACTOR, MAX_EDIT_FACTOR, MAX_PARTICLE_COUNT,
# MAX_BURST_CYCLES and MAX_BURST_EVENTS (``str.format``), then appended to the head.
PARTICLE_LIMITS_TEMPLATE = """

## 工程允许范围（输出前必须检查）
- 粒子 id 是关联原 GE 的不透明标识，不是名称；逐字复制输入 id，不要改成 coin_particles 等语义名。
- startLifetime、rateOverTime、burst.count 的非零原值，只能改到原值的 {MIN_EDIT_FACTOR:g}～{MAX_EDIT_FACTOR:g} 倍；仍须满足各自正数/非负数/整数要求。
- 上述数值原值为 0 时必须保持 0；原值大于 0 时不能改为 0。解释 rateOverTime=0 的含义不代表允许关闭源模板的持续发射。
- 以下是工程对修改的预算：maxCount、burst.count 不超过 {MAX_PARTICLE_COUNT}，burst.cycles 不超过 {MAX_BURST_CYCLES}，width/height 不超过画布对应边长的4倍，position.x/y 在画布对应边长的-4～8倍范围内。原值已超出预算时保持原值不变即可；修改时 maxCount、burst.count 须在原值的 {MIN_EDIT_FACTOR:g}～{MAX_EDIT_FACTOR:g} 倍内，且各字段都不得超出预算（原值超出预算时以原值为界）。
- maxCount 必须是正整数；工程会按原值倍数范围及估算同屏容量调整。
- 修改 burst 的 time/interval/cycles 时，按「单个播放周期 [0, meta.duration) 内等效轮数」比较：cycles=0 等效为从 time 起每隔 interval（0 按 1 秒）到结束能触发的轮数，有限 cycles 取声明值与能放下轮数的较小者；改动后的等效轮数须在源等效轮数的 {MIN_EDIT_FACTOR:g}～{MAX_EDIT_FACTOR:g} 倍内，有限轮数不超过 {MAX_BURST_CYCLES}（源声明值更大时以源为界），且每一轮都要落在时长内；源在时长内一轮都不触发时不要改它的时序；原值缺省的字段不要新增；同一粒子系统所有 burst 在时长内展开的爆发总次数不得超过 {MAX_BURST_EVENTS}，超出的改动会被直接拒绝、不会被自动夹紧（burst 时序全部未改动时源值不受此限）。
- 随机范围的 min/max 分别相对原端点检查倍数，保持 min<=max；不要修改 GE tag。
- width/height 必须大于0；粒子区域的宽高比必须保持输入值，只能整体等比缩放和移动 position，不能单独拉伸某一边（单边拉伸会被工程按较小比例改回等比）；position 为静态三维数值。
- 不要为了延迟出现或定时消失而把持续频率清零、伪造 burst 或新增动画字段。无法用开放字段实现的部分应保留源发射机制，不得以破坏协议替代。
"""


# Whole-effect timing the V1 contract cannot express: there is no writable
# field to stop emission or fade the whole group at a given time. Matches are
# reported as warnings so callers know the request was not honoured; they do
# not change generation. Per-particle fade from the source template is fine.
UNSUPPORTED_PARTICLE_TIMING_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("timed_fade_out", r"(收尾|末段|后半段|结尾|最后)[^。；;，,]{0,8}(逐渐|慢慢|整体)?(消退|消失|淡出|停止|渐隐)"),
    ("timed_fade_out", r"(逐渐|慢慢|整体)(消退|淡出)[^。；;，,]{0,6}(收尾|结束)"),
    ("timed_stop", r"(停止|不再)(发射|冒出|出现|生成)"),
    ("timed_stop", r"(到|在|第)\s*\d+(\.\d+)?\s*秒[^。；;，,]{0,8}(停|消失|淡出|消退)"),
    ("timed_stop", r"定时(收尾|停止|消失|淡出)"),
)


# Note added to the edit_dsl user message for a base with Particle Layers
# (``core.validators.particle_edit_guard.prompt_line``): wrapped / bare particles.
PROMPT_LINE_WRAPPED = (
    "type=particle 图层及其外层同名 null 编组只读：原样保留，不要删除、改名、改父子关系或放进新的编组；"
    "需要调整粒子与其他图层的前后关系时，只改外层 null 编组的 position z。"
)
PROMPT_LINE_BARE = "type=particle 图层只读：原样保留，不要删除、改名、改父子关系或放进新的编组。"
