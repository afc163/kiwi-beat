"""Motion choreography rules of the built-in generation prompts (``kiwibeat generate``)."""

from __future__ import annotations

import warnings
from pathlib import Path

import kiwibeat
from kiwibeat.prompts.no_llm_svg import without_llm_svg

PROMPTS = Path(kiwibeat.__file__).resolve().parent / "prompts"
EASINGS = ("[0.16, 1, 0.3, 1]", "[0.55, 0, 1, 0.45]", "[0.34, 1.56, 0.64, 1]", "[0.45, 0, 0.55, 1]")
SHARED_RULES = (
    "层级分明",
    "冲击-回落-停顿",
    "完全静止 0.45-0.65 秒",
    "错相与跟随",
    "禁止所有图层都从 t=0 开始",
    "入场-展示-复位",
    "0.15-0.22 秒",
    "null 编组透明度不继承",
    "首帧完整展示 + 无缝错相循环",
    "单次播放与非强营销兜底",
    "meta.loop 设为 false",
)


def _read(stem: str) -> str:
    return (PROMPTS / f"{stem}.txt").read_text(encoding="utf-8")


def _section(text: str, title: str) -> str:
    start = text.index(title)
    return text[start:text.index("\n# ", start + len(title))]


def test_both_prompts_carry_the_easing_vocabulary_and_choreography_rules():
    for stem in ("dsl_gen_with_layers", "dsl_gen_text_only"):
        text = _read(stem)
        table = _section(text, "#### 缓动参考")
        for easing in EASINGS:
            assert table.count(easing) == 1, (stem, easing)
        assert "禁止用于持续往返漂浮或左右摆动循环" in table, stem
        rules = _section(text, "# 动效规划原则")
        for rule in SHARED_RULES:
            assert rule in rules, (stem, rule)
        assert "做最小必要补全，不发散创作" not in text, stem
        # Example 0b also demonstrates [0.16, 1, 0.3, 1] and [0.45, 0, 0.55, 1] inline
        ex = text[text.index("## 示例0b"):]
        assert "[0.16, 1, 0.3, 1]" in ex and "[0.45, 0, 0.55, 1]" in ex, stem


def test_badge_pacing_does_not_contradict_choreography_hierarchy():
    for stem in ("dsl_gen_with_layers", "dsl_gen_text_only"):
        pacing = _section(_read(stem), "# 动效节奏默认值")
        assert "按钮、CTA、价格、徽标这类需要吸引点击的元素，默认用上限幅度" not in pacing, stem
        assert "辅助促销徽标/角标/顶部丝带横幅入场后保持静止或极克制微动" in pacing, stem
        assert "0.6-1.4 秒" in pacing, stem


def test_explicit_user_instructions_still_win():
    for stem in ("dsl_gen_with_layers", "dsl_gen_text_only"):
        text = _read(stem)
        rules = _section(text, "# 动效规划原则")
        assert "用户明确指定的动作、节奏、数值和\"静止\"\"不动\"要求优先" in rules, stem
        assert "\"静止\"\"不动\"\"保持原位\"：该图层完全不动，所有变换属性 a=false" in text, stem
    assert "不要为了丰富画面新增用户没要求的 SVG 或文字图层" in _section(_read("dsl_gen_with_layers"), "# 动效规划原则")
    assert "不要发散新增用户没提到的元素或文字" in _section(_read("dsl_gen_text_only"), "# 动效规划原则")


def test_particle_depth_group_z_and_beat_sync_only_where_particles_can_appear():
    with_layers = _section(_read("dsl_gen_with_layers"), "# 动效规划原则")
    assert "2.5D 纵深" in with_layers and "氛围粒子 z≈1.5" in with_layers
    assert "null 编组自身的 position.z" in with_layers
    assert "严禁把编组自身 z 写成 0 或 0.001" in with_layers
    assert "2.5D" not in _read("dsl_gen_text_only")


def test_mode_a_mode_b_and_play_once_fallback():
    for stem in ("dsl_gen_with_layers", "dsl_gen_text_only"):
        rules = _section(_read(stem), "# 动效规划原则")
        for phrase in ("弹窗、开屏、抽奖揭晓、礼盒/新品亮相", "入场-展示-复位", "opacity=0", "0.15-0.22 秒", "null 编组透明度不继承"):
            assert phrase in rules, (stem, phrase)
        for phrase in (
            "信息流广告横幅、常驻投放卡片",
            "首帧完整展示 + 无缝错相循环",
            "t=0 第 0 秒即呈现完整设计稿布局",
            "禁止空屏起步或末尾整屏淡出",
            "所有动画属性首尾数值严格相等",
        ):
            assert phrase in rules, (stem, phrase)
        for phrase in ("只播一次", "meta.loop 设为 false", "高奢美妆、极简品牌展示"):
            assert phrase in rules, (stem, phrase)


def test_svg_free_variant_keeps_the_choreography_and_raises_no_warning():
    text = _read("dsl_gen_with_layers")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        free = without_llm_svg("dsl_gen_with_layers", text)
    rules = _section(free, "# 动效规划原则")
    for rule in SHARED_RULES + ("2.5D 纵深", "null 编组自身的 position.z", "信息流广告横幅、常驻投放卡片"):
        assert rule in rules, rule
    for easing in EASINGS:
        assert easing in _section(free, "#### 缓动参考"), easing
    assert "# 图层拆解原则" not in free and "# 空间规划原则" in free
