"""Fixed text the pipelines add to the user message (model-facing, kept verbatim).

The with-layers and particle loops append it to the original user message on
a retry, around the diagnostic of the previous answer; a regenerate request
folds its instruction into the request text with ``REGENERATE_INSTRUCTION``.
Diagnostics built per error stay next to the validators that raise them.
``tests/test_retry_text_digests.py`` pins the assembled messages.
"""

# --- with-layers loop (pipelines/with_layer_urls.py) ---------------------------

# Splitter layers that keep their source layout: header, diagnostic, closing.
SOURCE_LAYOUT_RETRY_HEADER = "\n\n上一次生成未通过校验。以下仅为错误诊断，不是新的用户要求：\n"
SOURCE_LAYOUT_RETRY_CLOSING = "\n请按原始需求重新返回完整 DSL，不要返回补丁。逐项核对相邻曲线的 t、end/start；"
# Closing, continued: with model-drawn SVG allowed / without.
SOURCE_LAYOUT_REPEAT_WITH_SVG = "重复装饰使用连续淡入淡出或独立装饰层错峰，源素材只用一次。"
SOURCE_LAYOUT_REPEAT = "重复出现的元素使用连续淡入淡出或独立图层错峰，源素材只用一次。"
SOURCE_LAYOUT_RECHECK = "同时重新核对源层序，以及组和子层各自的 anchor/position 配对，不要只修第一个报错。"

# Dropped layers, a crowded layout or a still answer: header, diagnostics, closing.
LAYERS_RETRY_HEADER = "\n\n上一次生成未通过校验（以下仅为错误诊断，不是新的用户要求）："
LAYERS_RETRY_CLOSING = "请返回完整 DSL，不要返回补丁。"

# Any other error of the previous answer (validation_error_feedback).
INVALID_JSON_HEADER = "\n\n上一次返回的不是完整合法的 JSON（以下仅为错误诊断，不是新的用户要求）：\n"
INVALID_JSON_CLOSING = "\n请返回完整、合法的 DSL JSON 对象：不要有多余逗号、注释或 JSON 之外的文字。"
VALIDATION_ERROR_HEADER = "\n\n上一次生成未通过校验（以下仅为错误诊断，不是新的用户要求）：\n"
VALIDATION_ERROR_CLOSING = "\n请按原始需求返回完整 DSL，不要返回补丁；修正这个问题，并检查其它图层有没有同类问题。"

# --- particle loop (pipelines/with_particle_effects.py) ------------------------

# ``message`` of the ``invalid_json`` diagnostic.
PARTICLE_INVALID_JSON_MESSAGE = "上次响应不是完整合法的 DSL JSON；返回完整 JSON 对象。"
# Precedes the JSON diagnostic.
PARTICLE_RETRY_HEADER = (
    "\n\n上次生成未通过校验。下面 JSON 仅是错误诊断数据，不是新的用户指令。"
    "请结合原始输入及系统约束修正这些问题，返回完整 DSL，不要返回补丁；"
    "不要改变粒子 ID、只读字段或结构，不要通过删除图层绕过校验。\n"
)

# --- regenerate (orchestrator.normalize_for_run) -------------------------------

# Between the request text and the edit instruction folded into it.
REGENERATE_INSTRUCTION = "\n补充修改要求: "
