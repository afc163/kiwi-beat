"""Prompts of the one-line vision summary of a layer image (model-facing, kept verbatim).

Used by ``pipelines/with_layer_urls.py`` (``_summarize_layer_image``) and
``pipelines/summary_preview.py`` (the note on a transparent image shown on a
solid backdrop). ``tests/test_retry_text_digests.py`` pins the assembled prompts.
"""

# Detailed summary (direct layer_urls requests): also transcribes baked-in text.
DETAILED_SYSTEM = "你是一个视觉素材标注助手。只输出一行中文，不要换行。"
DETAILED_USER = (
    "请用一句中文概括这张透明图层/素材的主体、颜色和外观。"
    "如果图中有可读文字，在句末追加“；含文字：「…」”，逐字照抄图中全部文字（多段用空格分隔）；"
    "没有文字则追加“；无文字”。不要解释，不要编号。"
)

# Short summary (splitter layers that come with their own text layers).
SHORT_SYSTEM = "你是一个视觉素材标注助手。只输出一句中文短句。"
SHORT_USER = "请用一句话概括这张透明图层/素材的主体、颜色和外观。不要解释，不要编号。"

# Name of the preview backdrop, by background kind.
BACKGROUND_LABELS = {
    "dark": "深灰",
    "light": "浅灰",
    "mid": "中灰",
}

# Appended to the user prompt when the image is shown on a backdrop; ``{label}``
# is one of BACKGROUND_LABELS.
PREVIEW_NOTE = "（注：为便于看清透明区域，素材已铺在纯色{label}背景上，该背景色不是素材的一部分，不要描述背景。）"
