"""Text-layer prompt text (model-facing, kept byte for byte).

``core.validators.text_layers`` builds the text-asset block of the user
message (``prompt_lines``) and the occupied-area layout rule
(``occupied_area_rule``) from these. Templates are filled with ``str.format``.
"""

from __future__ import annotations

# Header line of the text-asset block.
TEXT_LAYERS_HEADER = "文字素材(每条生成一个 type=text 图层，内容和样式原样复制):"
# Appended to a spec line: its rotation; its fixed box; its rotated footprint.
TEXT_ROTATION_NOTE = ", rotation={rotation:g} (顺时针度数，服务端后处理施加，不要写进 DSL)"
TEXT_OCCUPIED_NOTE = ", 固定占用区={box}"
TEXT_TILTED_OCCUPIED_NOTE = ", 斜放后占用区={box}"
# Rules after the spec lines.
TEXT_LAYERS_RULES_HEADER = "文字素材要求:"
TEXT_COPY_RULE = "- 每条文字素材输出且只输出一个 type=text 图层：id、content、font、size、color、letter_spacing、align、width、height 与上面完全一致，不要改字、漏字、多字，不要用 SVG 画这些文字，也不要新增未列出的文字图层。"
TEXT_ANCHOR_RULE = "- anchor 默认 [0,0,0]，表示对齐点×基线原点；此时原位展示的 position 的 x、y 直接使用给出的 position（已按 align 和基线换算好，不要再按左上角或中心重新推算），z 自行安排。入场/离场可以从画外开始或结束，稳定阶段回到该位置。"
# Same rule as the text section of dsl_gen_with_layers.txt / dsl_gen_text_only.txt;
# ``text_pivot.convert_text_anchors`` does the conversion it promises.
TEXT_PIVOT_RULE = ("- 需要绕文字中心旋转/缩放时，anchor 一律按「文字框左上角为原点」填写（和图片一样，例如中心 = "
                   "[width/2, height/2, 0]），position 同步加上同一向量使第 0 秒布局不变（原位展示时 = 给出的 "
                   "position + anchor）；工程会自动换算到基线原点，不要自己换算。")
TEXT_GROUP_RULE = "- 文字图层可以和图片一起放进 null 编组，此时 position 改为相对父层的坐标，但原位展示的绝对位置保持不变。"

# Layout rule naming every text box (``areas``: items joined by the separator).
OCCUPIED_AREA_RULE = ("- 文字素材的固定占用区（[x,y,w,h]，位置不会变）：{areas}"
                      "。没有 start_bbox 的图片不能盖住这些区域：轻微贴边可以，不能压住文字。")
OCCUPIED_AREA_ITEM = "[T{index}]「{content}」{tilted}{box}"
OCCUPIED_AREA_TILTED = "斜放后 "
OCCUPIED_AREA_SEPARATOR = "；"
