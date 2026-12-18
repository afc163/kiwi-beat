"""SVG-free system prompts: the model may not draw ``source=llm_svg`` layers,
except one solid-colour rectangle (full-screen flash, colour wash, solid mask).

The default (``AgentConfig.allow_llm_svg`` False) for every pipeline except
text_only, which keeps ``dsl_gen_text_only.txt`` as is. The prompt files in
``kiwibeat/prompts/`` stay the ``KIWIBEAT_ALLOW_LLM_SVG=1`` text, byte for
byte; the SVG-free text is derived from them by the edits below, applied in
order to the loaded file text. Every anchor must occur exactly once, so a later
edit of a prompt file that touches one of these sentences fails loudly
(``tests/test_no_llm_svg.py``) instead of silently keeping the SVG
permission.

``Replace(old, new)`` swaps exact text. ``Cut(start, end, new="")`` replaces
the span from ``start`` (inclusive) up to ``end`` (exclusive) with ``new`` and
is used for whole example blocks only. Only system prompts change; user messages are the same in both
modes. What the model still writes is enforced by
``kiwibeat/core/validators/llm_svg_guard.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple, Union


@dataclass(frozen=True)
class Replace:
    old: str
    new: str


@dataclass(frozen=True)
class Cut:
    start: str
    end: str
    new: str = ""   # put in place of the cut span


Edit = Union[Replace, Cut]


class PromptVariantError(ValueError):
    """A prompt file no longer matches the SVG-free edits (anchor missing or repeated)."""

    def __init__(self, message: str, *, index: int = -1, anchor: str = "", count: int = 0) -> None:
        super().__init__(message)
        self.index, self.anchor, self.count = index, anchor, count


# The one drawing still allowed (core/validators/llm_svg_guard.is_solid_rect_svg
# enforces the exact shape; the prompt only names it).
SOLID_RECT_EXAMPLE = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 W H' width='W' height='H'><rect width='W' height='H' fill='#FFFFFF'/></svg>"
SOLID_RECT_RULE = ("- 需要全屏闪白、闪黑或纯色遮罩时，可以用一个纯色矩形图层（source=llm_svg，asset.svg 形如 "
                   + SOLID_RECT_EXAMPLE + "）；其他图形一律不要自绘，也不要用文字字符（如 █ ■ ●）冒充色块。")

# Example 2 of the with-layers prompt, redone with user images: a null group
# carries the drive, the wheels spin in it. Positions pair with the bboxes by the prompt's own rule (group: top-left
# [300, 240] + anchor; child: bbox top-left - [300, 240] + own anchor), which
# tests/test_no_llm_svg.py checks at the rest pose (t=1.5).
CAR_EXAMPLE = """## 示例2：父子层级 + 多动效

用户输入：一辆红色小汽车从画面右边开到左边，两个轮子持续转动。
可用图层资源：
  [0] url=https://cdn.example.com/wheel_front.png, role_hint=前轮, bbox=[340, 310, 40, 40]
  [1] url=https://cdn.example.com/wheel_back.png, role_hint=后轮, bbox=[420, 310, 40, 40]
  [2] url=https://cdn.example.com/car_body.png, role_hint=车身, bbox=[300, 240, 200, 100]

```output
{
  "meta": {
    "name": "红色汽车行驶",
    "duration": 3.0,
    "fps": 30,
    "width": 800,
    "height": 450,
    "loop": true,
    "background_color": "#87CEEB"
  },
  "layers": [
    {
      "id": "car",
      "name": "汽车组",
      "type": "null",
      "width": 200,
      "height": 120,
      "description": {"self": "控制层，驱动整个汽车从右向左移动", "composite": "完整的红色卡通汽车，包含车身和前后车轮，整体从右向左匀速行驶"},
      "time_range": [0.0, 3.0],
      "position": {
        "a": true,
        "animation": [
          {"t": [0.0, 1.5], "start": [900, 300, 2], "end": [400, 300, 2], "easing": [0, 0, 1, 1]},
          {"t": [1.5, 3.0], "start": [400, 300, 2], "end": [-100, 300, 2], "easing": [0, 0, 1, 1]}
        ]
      },
      "rotation": {"a": false, "value": [0, 0, 0]},
      "scale": {"a": false, "value": [1.0, 1.0, 1.0]},
      "anchor": {"a": false, "value": [100, 60, 0]},
      "opacity": {"a": false, "value": 1.0},
      "children": [
        {
          "id": "wheel_front",
          "name": "前轮",
          "type": "layer",
          "width": 40,
          "height": 40,
          "description": {"self": "汽车前轮，持续旋转", "composite": "汽车前轮，持续旋转"},
          "parent": "car",
          "asset": {"url": "https://cdn.example.com/wheel_front.png", "source": "user", "format": "", "prompt": ""},
          "time_range": [0.0, 3.0],
          "position": {"a": false, "value": [60, 90, 0]},
          "rotation": {"a": true, "animation": [{"t": [0.0, 3.0], "start": [0, 0, 0], "end": [0, 0, 1440], "easing": [0, 0, 1, 1]}]},
          "scale": {"a": false, "value": [1.0, 1.0, 1.0]},
          "anchor": {"a": false, "value": [20, 20, 0]},
          "opacity": {"a": false, "value": 1.0},
          "children": []
        },
        {
          "id": "wheel_back",
          "name": "后轮",
          "type": "layer",
          "width": 40,
          "height": 40,
          "description": {"self": "汽车后轮，持续旋转", "composite": "汽车后轮，持续旋转"},
          "parent": "car",
          "asset": {"url": "https://cdn.example.com/wheel_back.png", "source": "user", "format": "", "prompt": ""},
          "time_range": [0.0, 3.0],
          "position": {"a": false, "value": [140, 90, 1]},
          "rotation": {"a": true, "animation": [{"t": [0.0, 3.0], "start": [0, 0, 0], "end": [0, 0, 1440], "easing": [0, 0, 1, 1]}]},
          "scale": {"a": false, "value": [1.0, 1.0, 1.0]},
          "anchor": {"a": false, "value": [20, 20, 0]},
          "opacity": {"a": false, "value": 1.0},
          "children": []
        },
        {
          "id": "car_body",
          "name": "车身",
          "type": "layer",
          "width": 200,
          "height": 100,
          "description": {"self": "红色卡通轿车车身，不含车轮，正侧面视图", "composite": "红色卡通轿车车身，不含车轮，正侧面视图"},
          "parent": "car",
          "asset": {"url": "https://cdn.example.com/car_body.png", "source": "user", "format": "", "prompt": ""},
          "time_range": [0.0, 3.0],
          "position": {"a": false, "value": [100, 50, 2]},
          "rotation": {"a": false, "value": [0, 0, 0]},
          "scale": {"a": false, "value": [1.0, 1.0, 1.0]},
          "anchor": {"a": false, "value": [100, 50, 0]},
          "opacity": {"a": false, "value": 1.0},
          "children": []
        }
      ]
    }
  ]
}
```

要点：组 position = 组左上角 [300, 240] + 组 anchor [100, 60] = [400, 300]，整车在 1.5 秒经过设计位置；子图层 position = 自身 bbox 左上角 − [300, 240] + 自身 anchor，例如前轮 [340, 310] − [300, 240] + [20, 20] = [60, 90]。

"""

# Keys: stem of the default prompt file the edits apply to.
EDITS: Dict[str, Tuple[Edit, ...]] = {
    "dsl_gen_with_layers": (
        # Workflow step 3: no self-drawn supplements.
        Replace(
            "3. 补充图层：如果场景需要装饰元素（背景、辅助形状）但用户没有提供 URL，再用 source=llm_svg 自行生成\n",
            "3. 不补画素材：用户没有提供 URL 的装饰元素（背景、辅助形状等）不要自行绘制，除下方允许的纯色矩形外不要输出 "
            "source=llm_svg 图层；需要补充内容时改用 type=text 文字图层和 type=null 编组\n",
        ),
        # asset table: llm_svg only for the solid rect (format/svg rows stay).
        Replace(
            "| source | enum | user=用户提供（必须使用用户给的 url），llm_svg=由大模型直接生成 SVG |\n",
            "| source | enum | user=用户提供（必须使用用户给的 url），llm_svg 只用于下方的纯色矩形 |\n",
        ),
        # The llm_svg permission and the SVG authoring rules become the rule.
        Replace(
            "- 装饰元素（用户没提供 URL 但场景需要）才使用 `source=\"llm_svg\"` 自行生成 SVG，遵循下方 SVG 规则。\n"
            "\n"
            "#### SVG 资源生成规则（仅适用于补充的 source=llm_svg 图层）\n"
            "\n"
            "- 仅新增的补充装饰层使用 source=\"llm_svg\"、format=\"svg\"，并直接在 asset.svg 中填入完整 SVG；"
            "用户已提供的图层一律 source=\"user\"，禁止用 SVG 重画。\n"
            "- 禁止只输出 prompt 而不输出 svg；prompt 仅作为人类可读描述和后续兜底生成依据。\n"
            "- SVG 必须是单个完整 `<svg>` 元素，包含 `xmlns=\"http://www.w3.org/2000/svg\"`、`viewBox`、`width`、`height`。\n"
            "- SVG 的 viewBox 必须从 `0 0` 开始，viewBox 宽高应与该图层 width/height 一致。\n"
            "- SVG 必须透明背景，不要绘制覆盖整个画布的背景矩形。\n"
            "- 只允许使用以下 SVG 元素：`svg`、`g`、`path`、`rect`、`circle`、`ellipse`、`line`、`polyline`、`polygon`、"
            "`defs`、`linearGradient`、`radialGradient`、`stop`。\n"
            "- 禁止使用 `script`、`foreignObject`、`image`、外链资源、外链字体、CSS animation、SMIL 动画、交互事件属性。\n"
            "- SVG 内部只负责静态视觉内容，不得在 SVG 内写动画；所有运动必须通过 DSL 的 "
            "position/rotation/scale/anchor/opacity 表达。\n"
            "- SVG 属性建议使用单引号，方便作为 JSON 双引号字符串输出；若使用双引号，必须正确 JSON 转义。\n"
            "- 所有形状应完整落在 viewBox 内，四周保留 1-3px 安全边距，避免旋转或缩放时被裁切。\n"
            "- 复杂角色或物体应简化为清晰、可识别的卡通/图标风格 SVG，不追求写实细节。\n",
            "\n"
            "#### 不自绘素材\n"
            "\n"
            "- type=layer 图片图层使用用户提供的图片（asset.source=user）；用户没提供 URL 的装饰元素（背景、辅助形状、光晕、光圈等）"
            "不要自行绘制，需要时改用已有图层的动效、type=text 文字图层或 type=null 编组表达。\n"
            + SOLID_RECT_RULE + "\n",
        ),
        # The layer-breakdown section only covered self-generated material: it goes whole.
        Cut("# 图层拆解原则\n", "# 空间规划原则\n"),
        # Output requirements: llm_svg only for the solid rect.
        Replace(
            "；source=llm_svg 时必须输出可渲染 SVG，禁止只输出 prompt\n",
            "；source=llm_svg 只用于纯色矩形\n",
        ),
        # Examples 1 (cloud) and 4 (heart) are self-drawn SVG and go; 2 (car,
        # the only parent-child example) is redone with user images.
        Cut("## 示例1：简单线性运动\n", "## 示例2：父子层级 + 多动效\n"),
        Cut("## 示例2：父子层级 + 多动效\n", "## 示例3：透明度 + 位移 + 文字\n", CAR_EXAMPLE),
        Cut("## 示例4：组合场景 + 多动效\n", "现在请根据以下用户输入生成 DSL JSON："),
    ),
    "dsl_edit": (
        Replace(
            "- **LLM 自绘 SVG**（`source` 是 `llm_svg`）：当指令明确涉及该层的**外观/造型/颜色/形态**"
            "（如\"车身换成货车\"、\"把太阳换成月亮\"、\"花瓣多几片\"），**可以重画 `asset.svg`**，但必须保持 "
            "`source=llm_svg`、`format=svg`，`viewBox/width/height` 保持原值，画风跟原 base 协调。\n"
            "\n"
            "仍然要遵守\"最小改动\"：\n"
            "\n"
            "- 指令只动动效（速度/幅度/时序/位置/旋转）→ `asset.svg` 保持原样，**不要顺手\"美化\"或\"重画\"**。\n"
            "- 指令明显涉及内容/造型 → 重画对应 `llm_svg` 的 svg；未提及的层，svg 仍保持逐字不变。\n",
            "- **已有的自绘 SVG**（`source` 是 `llm_svg`）：**不要重画**，`asset`（包括 `asset.svg`）逐字保留；"
            "可以像其他图层一样调整它的动效（位置、缩放、旋转、透明度、时序）。指令涉及它的外观/造型/颜色时，也只在动效层面尽力调整。\n"
            "\n"
            "需要全屏闪白、闪黑或纯色遮罩时，可以新增一个纯色矩形图层（source=llm_svg，asset.svg 形如 "
            + SOLID_RECT_EXAMPLE + "）；其他图形一律不要自绘，也不要用文字字符（如 █ ■ ●）冒充色块，"
            "需要新增内容时改用 type=text 文字图层或 type=null 编组。\n",
        ),
    ),
    "dsl_layer_edit": (
        Replace(
            "- 素材（asset）分两种：\n"
            "  - 该层是 `llm_svg`：可以重画 `asset.svg`（换色/换造型），但保持 `source=llm_svg`、`format=svg`。\n",
            "- 素材（asset）一律不改：\n"
            "  - 该层是 `llm_svg`：**不要重画**，`asset`（包括 `asset.svg`）逐字保留；换色/换造型类指令只在上面列出的字段上尽力调整。\n",
        ),
    ),
}


def without_llm_svg(kind: str, text: str) -> str:
    """The SVG-free version of the ``kind`` system prompt ``text`` (see ``EDITS``)."""
    for index, edit in enumerate(EDITS[kind]):
        if isinstance(edit, Replace):
            count = text.count(edit.old)
            if count != 1:
                raise PromptVariantError(_mismatch(kind, index, edit.old, count), index=index,
                                         anchor=edit.old, count=count)
            text = text.replace(edit.old, edit.new, 1)
            continue
        for anchor in (edit.start, edit.end):
            count = text.count(anchor)
            if count != 1:
                raise PromptVariantError(_mismatch(kind, index, anchor, count), index=index,
                                         anchor=anchor, count=count)
        start, end = text.index(edit.start), text.index(edit.end)
        if end <= start:
            raise PromptVariantError(f"prompt {kind}, cut {index}: the end anchor comes before the start anchor",
                                     index=index, anchor=edit.end, count=1)
        text = text[:start] + edit.new + text[end:]
    return text


def _mismatch(kind: str, index: int, anchor: str, count: int) -> str:
    return (f"prompt {kind} does not match SVG-free edit {index} (anchor found {count} times, "
            f"expected once): {anchor[:60]!r}; update kiwibeat/prompts/no_llm_svg.py, or set "
            f"KIWIBEAT_ALLOW_LLM_SVG=1")
