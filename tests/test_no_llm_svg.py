"""The model no longer draws SVG outside text_only, except one solid-colour rectangle
(KIWIBEAT_ALLOW_LLM_SVG=1 restores the earlier prompts and behaviour; text_only is exempt either way)."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import re
from pathlib import Path

import pytest

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import ValidationError
from kiwibeat.prompts.no_llm_svg import EDITS, SOLID_RECT_EXAMPLE, SOLID_RECT_RULE, Cut, PromptVariantError, without_llm_svg
from kiwibeat.prompts.registry import PromptRegistry
import kiwibeat
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_dsl import EditDslPipeline
from kiwibeat.core.particle_contract import PARTICLE_SYSTEM_INSTRUCTIONS
from kiwibeat.core.types import AgentInput, LayerSplitResult, PipelineName
from kiwibeat.core.validators.llm_svg_guard import (
    OversizedTextError, canonical_solid_rect, check_text_sizes, clean_model_drawings, drop_glyph_layers,
    drop_svg_layers, is_glyph_text, is_solid_rect_svg, is_svg_layer, normalize_svg_text, svg_layer_ids,
)
from kiwibeat.core.validators.text_layers import parse_text_layers

from . import test_particle_generation as particle_case

# The prompt files of the package under test (a source checkout or an installed copy).
PROMPTS = Path(kiwibeat.__file__).resolve().parent / "prompts"
URLS = [f"https://cdn.example.test/svgfree{i}.png?v=1" for i in range(3)]
BOXES = [[0, 0, 400, 300], [40, 60, 160, 120], [220, 200, 140, 60]]
_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'><circle cx='5' cy='5' r='4' fill='#f00'/></svg>"
_SVG_BLUE = _SVG.replace("#f00", "#00f")
# A drawing that is not the edit base's (an equal one is base content).
_SVG_OTHER = _SVG.replace("r='4'", "r='3'")
_SVG_URI = "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%27http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%27%3E%3C%2Fsvg%3E"


def _static(value):
    return {"a": False, "value": value}


def _metas(boxes=BOXES, urls=URLS):
    metas = []
    for i, (url, box) in enumerate(zip(urls, boxes)):
        meta = LayerSplitResult(url=url, bbox=tuple(box) if box else None,
                                extra={"canvas_size": [400, 300], "source_index": i})
        meta.extra.update(idx=i, image_width=200, image_height=150, aspect_ratio=1.3333, summary=f"图层{i}")
        if box:
            meta.extra["start_bbox"] = list(box)
        metas.append(meta)
    return metas


def _edit_base():
    def layer(lid, asset=None, z=0, **extra):
        out = {"id": lid, "name": lid, "type": "layer" if asset else "null", "width": 100, "height": 80,
               "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None,
               "children": [], "position": _static([100, 100, z]), "anchor": _static([50, 40, 0]),
               "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1)}
        if asset:
            out["asset"] = asset
        out.update(extra)
        return out

    return {
        "meta": {"name": "base", "duration": 2, "fps": 30, "width": 400, "height": 300, "loop": True},
        "layers": [
            layer("photo", {"source": "user", "url": URLS[0], "format": "", "prompt": ""}, 0),
            layer("glow", {"source": "llm_svg", "format": "svg", "url": "", "svg": _SVG, "prompt": "光晕"}, 1),
        ],
    }


def assembled_prompts(cfg) -> dict:
    """``=== SYSTEM ===``/``=== USER ===`` text of every pipeline's first prompt on fixed requests."""
    reg = PromptRegistry(cfg)
    text_specs = parse_text_layers([{"id": "txt_1", "content": "限时优惠", "bbox": [60, 20, 200, 50],
                                     "font_family": "AlibabaPuHuiTi", "font_size": 40, "color": "#E23B2E",
                                     "letter_spacing": 0, "align": "center"}])
    cases = {
        "text_only": reg.build(PipelineName.TEXT_ONLY, "一朵白云从左边飘到右边", canvas_size=(400, 300)),
        "text_only_hints": reg.build(PipelineName.TEXT_ONLY, "红色按钮持续跳动", canvas_size=(750, 1334),
                                     duration_hint=3.0, fps_hint=30),
        "with_layers": reg.build(PipelineName.WITH_LAYER_URLS, "按钮抖动", layer_urls=list(URLS),
                                 canvas_size=(400, 300)),
        "with_layers_order": reg.build(PipelineName.WITH_LAYER_URLS, "按钮抖动", layer_urls=list(URLS),
                                       canvas_size=(400, 300), preserve_layer_order=True),
        "with_layers_bbox": reg.build(PipelineName.WITH_LAYER_URLS, "按钮抖动", layer_urls=list(URLS),
                                      layer_metas=_metas(), canvas_size=(400, 300), preserve_layer_order=True,
                                      text_layers=text_specs),
        "with_layers_free": reg.build(PipelineName.WITH_LAYER_URLS, "按钮抖动", layer_urls=list(URLS),
                                      layer_metas=_metas([None, None, None]), canvas_size=(400, 300),
                                      text_layers=text_specs),
        "ming": reg.build(PipelineName.FROM_REF_IMAGE, "做个动效", layer_urls=list(URLS), layer_metas=_metas(),
                          auto_plan=True, canvas_size=(400, 300), preserve_source_order=True),
        "particle": reg.build(PipelineName.WITH_PARTICLE_EFFECTS, "加金币爆发", layer_urls=URLS[:2],
                              canvas_size=(400, 300), particle_effects=particle_case._particle_effects()),
        "particle_order": reg.build(PipelineName.WITH_PARTICLE_EFFECTS, "加金币爆发", layer_urls=URLS[:2],
                                    canvas_size=(400, 300), particle_effects=particle_case._particle_effects(),
                                    preserve_layer_order=True),
        "edit_dsl": reg.build(PipelineName.EDIT_DSL, base_dsl=_edit_base(), edit_instruction="光晕换成蓝色",
                              canvas_size=(400, 300)),
        "edit_layers": reg.build(PipelineName.EDIT_LAYERS, base_dsl=_edit_base(), edit_instruction="光晕换成蓝色",
                                 target_ids=["glow", "photo"], canvas_size=(400, 300),
                                 replacement_assets={"photo": URLS[1]}),
    }
    return {name: "=== SYSTEM ===\n" + system + "\n\n=== USER ===\n" + user
            for name, (system, user) in cases.items()}


def digests(prompts: dict) -> dict:
    return {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in prompts.items()}


# ------------------------------------------------------------------ prompts

# Digests in this file were re-recorded after two reviewed wording changes of
# dsl_gen_with_layers.txt and dsl_gen_text_only.txt: (1) the text of the
# centred-text example (two lines each), and (2) the motion choreography
# upgrade (easing vocabulary + Example 0b launch/settle curves, pacing badge
# alignment, and motion-planning rules including Mode A / Mode B / play-once
# fallback and null-group z vs top-level particles). The SVG-free edits still
# match every anchor in no_llm_svg.py exactly once.

# sha256 of assembled_prompts(AgentConfig()) recorded with the code before
# the SVG-free prompts existed: KIWIBEAT_ALLOW_LLM_SVG=1 must reproduce them
# byte for byte.
HEAD_DIGESTS = {
    "text_only": "d2eab792f917bb65808e330029dc0996e470b1da2ee4600ac5f970c25a50261f",
    "text_only_hints": "e4ad0f280b7a682d5e92149e2de16f6153961158a3dc3fdea71e1d16146daf9e",
    "with_layers": "d27116d891f27975188305920516ba6b1c3170057f02ffead97eb6940a28628a",
    "with_layers_order": "dff7e0aa7a99116aebc5eaab32e55a7598fd960bb14e793f022c316cd2b4af85",
    "with_layers_bbox": "0d5716dc2e6084b5779622552c86b5bb76021b22bcc733c4a22e9bc3a2c7b2b3",
    "with_layers_free": "4555f6bb117027db74594e59d7f0017a69c4b33cbbefa4bb438c724e047a02b6",
    "ming": "95e1b45c419c6be48e8c3c2dc4283536ab8828a3389654d6b236b224390a8b5c",
    "particle": "d3471356a5071cd228b5d8e1377663f36611e6a3a956e84f5fcd98bcf96deff5",
    "particle_order": "c10ee6512f3dbc609635db9f8f61f0f8b2a5bb16f608f1e10c41718e991a3a6c",
    "edit_dsl": "d109398a3f2c9638ee6425acf49efb9b54b1327ce0a635d1052d85fbc8ea8974",
    "edit_layers": "7c35280c7c3446a0d72aa8fb7227ef123a80e1769220261d5ae86abd90c34c50",
}

# sha256 of the prompt files before the SVG-free prompts: the SVG-free text is
# derived, the files themselves stay as they were.
HEAD_PROMPT_FILES = {
    "dsl_gen_with_layers": "68f1cb15935ad88966f68f124b9d59760d0b17fced9f65498498e84b259f9944",
    "dsl_gen_text_only": "88aa5765b0441826594f31d592317053ea2d9b768a247c1e22cdeeff00c586a2",
    "dsl_edit": "a481d18d0bb11c19017398183a1ecc6b00663b770e465be909d62fbb5008570e",
    "dsl_layer_edit": "0fc20adf19bfd96a231ea710b0833d5b2691c04cf4925eac1a816c50ec0a6b4c",
}

# sha256 of assembled_prompts(AgentConfig()), the reviewed SVG-free prompts
# (text_only exempt, no type whitelist,
# one solid-colour rect, example 2 with user images, added layers never called
# decorations). A change here means a prompt sentence
# changed: review it, then re-record.
SVG_FREE_DIGESTS = {
    "text_only": "d2eab792f917bb65808e330029dc0996e470b1da2ee4600ac5f970c25a50261f",
    "text_only_hints": "e4ad0f280b7a682d5e92149e2de16f6153961158a3dc3fdea71e1d16146daf9e",
    "with_layers": "7dac59e73c0c8177816fefe0eb80b2f51587660cd558b90d814f11c371cb544e",
    "with_layers_order": "9bd36af4a4df0cbb089aebea820f76c40db2b2de1c6535fe1e05b6af7fa99fab",
    "with_layers_bbox": "57c322f0436c440724729f75228d9d06a4aebb78066107cdedf5246b4e8fd220",
    "with_layers_free": "0ad777a8aaef1a826c62475b8a28640912717934ca4d8508ca09e9edea64134c",
    "ming": "2b30c48349a1652e4048b036238b141825d92d58235410a837db9cd4251a8366",
    "particle": "a1860be9685a0055baa428c7657cc494801e2e1c9de7c459fa6e19e2bbf96e04",
    "particle_order": "14d1151d1a36b413193fe4785b0993f0db57013b323540fc4de5d523a858e095",
    "edit_dsl": "0936334f11fc9afa9f64c90b0d1fb07b7f8a2419611a50ec5bc464050629ae6a",
    "edit_layers": "d4822ed79b91c80087516a066b6a6504330a860d7be1fc372821ccf7d80caf61",
}

# Sentences that grant or explain SVG drawing; none may reach the model by default.
PERMISSIONS = (
    "llm_svg=由大模型直接生成 SVG", "自行生成 SVG", "填入完整 SVG", "SVG 资源生成规则", "可以重画",
    "source=llm_svg 时必须输出可渲染 SVG", "必须直接输出可渲染 SVG",
    "分别生成 SVG", "使用相同 SVG 资源", '"source": "llm_svg"', "<circle", "<path", "Gradient",
)

# The user-message wording the ban changes (KIWIBEAT_ALLOW_LLM_SVG=1 text -> ban text).
USER_SWAPS = (
    ("null 控制层与新增装饰层不计入", "null 控制层与其他新增图层不计入"),
    ("新增装饰的层级自行规划", "新增图层的层级自行规划"),
    ("延迟出现的图片/装饰", "延迟出现的图片/文字"),
    ("重复出现的装饰每轮", "重复出现的元素每轮"),
    ("新增装饰的各轮", "新增元素的各轮"),
    ("也不强制新增装饰套用源 bbox", "也不强制新增图层套用源 bbox"),
)


def _split(text):
    system, user = text.split("\n\n=== USER ===\n")
    return system[len("=== SYSTEM ===\n"):], user


def test_rollback_prompts_are_byte_identical_to_head():
    assert digests(assembled_prompts(AgentConfig(allow_llm_svg=True))) == HEAD_DIGESTS


def test_prompt_files_are_untouched():
    for stem, digest in HEAD_PROMPT_FILES.items():
        data = (PROMPTS / f"{stem}.txt").read_bytes()
        assert hashlib.sha256(data).hexdigest() == digest, stem


def test_svg_free_prompts_are_pinned():
    assert digests(assembled_prompts(AgentConfig())) == SVG_FREE_DIGESTS


def test_svg_free_prompts_keep_no_permission_and_state_the_rule():
    free = assembled_prompts(AgentConfig())
    head = assembled_prompts(AgentConfig(allow_llm_svg=True))
    for name, text in free.items():
        if name.startswith("text_only"):
            continue  # exempt
        system, user = _split(text)
        for phrase in PERMISSIONS:
            assert phrase not in system, (name, phrase)
        # User messages differ only by the documented wording: no decorations.
        expected = _split(head[name])[1]
        noun = "新增文字和粒子" if name.startswith("particle") else "新增文字"
        expected = expected.replace("新增装饰和文字", noun)
        for old, new in USER_SWAPS:
            expected = expected.replace(old, new)
        assert user == expected, name
        assert "新增装饰" not in user, name
    rule = "type=layer 图片图层使用用户提供的图片（asset.source=user）"
    rules = {
        "with_layers": [rule, SOLID_RECT_RULE],
        "particle": [rule, SOLID_RECT_RULE],
        "ming": [rule, SOLID_RECT_RULE],
        "edit_dsl": ["**不要重画**", "可以新增一个纯色矩形图层（source=llm_svg，asset.svg 形如 " + SOLID_RECT_EXAMPLE],
        "edit_layers": ["`asset`（包括 `asset.svg`）逐字保留"],
    }
    for name, wanted in rules.items():
        for rule in wanted:
            assert rule in free[name], (name, rule)
    systems = {name: _split(text)[0] for name, text in free.items()}
    for name in ("with_layers", "particle", "ming", "edit_dsl"):
        assert systems[name].count("<svg") == 1 and systems[name].count("<rect") == 1, name
    assert "<svg" not in systems["edit_layers"]


def test_with_layers_keeps_svg_free_examples():
    free = assembled_prompts(AgentConfig())["with_layers"]
    assert "## 示例1" not in free and "## 示例4" not in free
    for title in ("## 示例0", "## 示例0b", "## 示例2：父子层级 + 多动效", "## 示例3", "标准写法见示例0b"):
        assert title in free


def test_car_example_pairs_every_child_with_its_bbox():
    """C: the restored hierarchy example obeys the prompt's own anchor pairing."""
    system = _split(assembled_prompts(AgentConfig())["with_layers"])[0]
    block = system.split("## 示例2：父子层级 + 多动效")[1].split("## 示例3")[0]
    rows = re.findall(r"\[(\d)\] url=(\S+), role_hint=\S+, bbox=\[(\d+), (\d+), (\d+), (\d+)\]", block)
    resources = {url: (int(idx), [int(v) for v in box]) for idx, url, *box in rows}
    example = json.loads(block.split("```output\n")[1].split("\n```")[0])
    [car] = example["layers"]
    assert car["type"] == "null" and "asset" not in car and len(car["children"]) == 3
    first, second = car["position"]["animation"]
    # The rest pose (design layout) is the keyframe between the two drive segments.
    assert first["t"][1] == second["t"][0] and first["end"] == second["start"]
    group_x = first["end"][0] - car["anchor"]["value"][0]
    group_y = first["end"][1] - car["anchor"]["value"][1]
    assert {child["asset"]["url"] for child in car["children"]} == set(resources)
    for child in car["children"]:
        asset = child["asset"]
        assert asset == {"url": asset["url"], "source": "user", "format": "", "prompt": ""}
        assert child["parent"] == "car" and child["children"] == []
        idx, (x, y, w, h) = resources[asset["url"]]
        px, py, pz = child["position"]["value"]
        ax, ay, _ = child["anchor"]["value"]
        assert (group_x + px - ax, group_y + py - ay) == (x, y), child["id"]
        assert (child["width"], child["height"]) == (w, h) and pz == idx
    assert [c["id"] for c in car["children"] if c["rotation"]["a"]] == ["wheel_front", "wheel_back"]


def test_every_edit_matches_its_prompt_exactly_once():
    for stem in EDITS:
        text = (PROMPTS / f"{stem}.txt").read_text(encoding="utf-8").strip()
        assert without_llm_svg(stem, text) != text
    for stem, edits in EDITS.items():
        assert all(isinstance(edit, Cut) or edit.old != edit.new for edit in edits), stem


def test_a_prompt_that_no_longer_matches_fails_loudly():
    with pytest.raises(PromptVariantError, match="KIWIBEAT_ALLOW_LLM_SVG=1") as caught:
        without_llm_svg("dsl_edit", "你是一个专业的动效编辑器。")
    assert caught.value.index == 0 and caught.value.count == 0 and caught.value.anchor
    text = (PROMPTS / "dsl_layer_edit.txt").read_text(encoding="utf-8")
    with pytest.raises(PromptVariantError, match="found 2 times") as caught:
        without_llm_svg("dsl_layer_edit", text + text)
    assert caught.value.count == 2


def test_the_prompt_example_passes_the_guard():
    concrete = SOLID_RECT_EXAMPLE.replace("W", "750").replace("H", "1334")
    assert is_solid_rect_svg(concrete) and not is_solid_rect_svg(SOLID_RECT_EXAMPLE)


def test_text_only_is_exempt_and_byte_identical_to_head():
    for allow in (False, True):
        prompts = digests(assembled_prompts(AgentConfig(allow_llm_svg=allow)))
        assert prompts["text_only"] == HEAD_DIGESTS["text_only"]
        assert prompts["text_only_hints"] == HEAD_DIGESTS["text_only_hints"]
    assert "dsl_gen_text_only" not in EDITS


# Wordings that would read as "only these layer types may be output".
_TYPE_WHITELIST = re.compile(r"只(能|用|使用)[^。\n]{0,40}type=text[^。\n]{0,20}type=null|只能输出[^。\n]{0,6}类图层|新增图层只能是")


def test_no_new_sentence_forbids_particle_layers():
    system, user = _split(assembled_prompts(AgentConfig())["particle_order"])
    assert not _TYPE_WHITELIST.search(system) and not _TYPE_WHITELIST.search(user)
    assert system.endswith("\n\n" + PARTICLE_SYSTEM_INSTRUCTIONS)
    assert "# Particle Layer V1（本节覆盖上文的 Layer.type 枚举）" in system
    assert "新增文字和粒子的层级自行规划" in user and "新增文字和粒子的 Z 层级按视觉角色决定" in user
    for name, text in assembled_prompts(AgentConfig()).items():
        assert not _TYPE_WHITELIST.search(text), name


def test_order_lines_name_text_layers_without_svg():
    free = assembled_prompts(AgentConfig())["with_layers_order"]
    head = assembled_prompts(AgentConfig(allow_llm_svg=True))["with_layers_order"]
    assert "新增文字的层级自行规划" in free and "新增文字的 Z 层级按视觉角色决定" in free
    assert "新增装饰" not in free and head.count("新增装饰和文字") == 2


def test_switch_reads_the_environment(monkeypatch):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    monkeypatch.delenv("KIWIBEAT_ALLOW_LLM_SVG", raising=False)
    assert not load_config().allow_llm_svg and not AgentConfig().allow_llm_svg
    monkeypatch.setenv("KIWIBEAT_ALLOW_LLM_SVG", "1")
    assert load_config().allow_llm_svg


# ------------------------------------------------------------- guard (unit)


def _svg(lid, z=1, **extra):
    layer = {"id": lid, "name": f"{lid}名", "type": "layer", "width": 10, "height": 10,
             "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None, "children": [],
             "position": _static([50, 50, z]), "anchor": _static([5, 5, 0]), "scale": _static([1, 1, 1]),
             "rotation": _static([0, 0, 0]), "opacity": _static(1),
             "asset": {"source": "llm_svg", "format": "svg", "url": "", "svg": _SVG, "prompt": lid}}
    layer.update(extra)
    for child in layer.get("children") or []:
        child["parent"] = lid
    return layer


def _text(lid, z=2, content="限时优惠", size=32):
    return {"id": lid, "name": lid, "type": "text", "width": 160, "height": 40,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None, "children": [],
            "content": content, "size": size, "color": "#FF3300", "align": "center",
            "position": {"a": True, "animation": [{"t": [0, 2], "start": [200, 150, z], "end": [200, 120, z],
                                                   "easing": [0, 0, 1, 1]}]},
            "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]),
            "opacity": _static(1)}


def _null(lid, z, children):
    for child in children:
        child["parent"] = lid
    return {"id": lid, "name": lid, "type": "null", "width": 400, "height": 300,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None,
            "children": children, "position": _static([0, 0, z]), "anchor": _static([0, 0, 0]),
            "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1)}


def _rows(rows):
    return [(row["layer_id"], row["action"]) for row in rows]


@pytest.mark.parametrize("asset, expected", [
    ({"source": "llm_svg", "format": "svg", "svg": _SVG}, True),
    ({"source": "llm_svg"}, True),
    ({"source": "user", "url": "https://x.test/a.png", "svg": _SVG}, True),
    ({"source": "user", "url": _SVG_URI}, True),
    ({"source": "user", "url": "DATA:IMAGE/SVG+XML;base64,PHN2Zz48L3N2Zz4="}, True),
    ({"source": "user", "url": "https://x.test/a.svg"}, False),
    ({"source": "user", "url": "data:image/png;base64,AAAA"}, False),
    ({"source": "retrieved", "url": "https://x.test/r.png"}, False),
    ({"source": "user", "url": "https://x.test/a.png", "svg": "  "}, False),
])
def test_svg_layer_detection(asset, expected):
    assert is_svg_layer({"type": "layer", "asset": asset}) is expected
    assert not is_svg_layer({"type": "null", "asset": asset})


def test_leaves_go_wherever_they_sit_and_emptied_groups_are_pruned():
    halo = _null("halo", 3, [_svg("ring"), _svg("ring2")])
    group = _null("g", 0, [_svg("inner"), _text("t")])
    dsl = {"layers": [_svg("root"), group, halo, _svg("kept_base")]}
    svg_rows, glyph_rows = clean_model_drawings(dsl, keep_ids={"kept_base"})
    assert _rows(svg_rows) == [("root", "removed"), ("inner", "removed"), ("ring", "removed"),
                               ("ring2", "removed"), ("halo", "pruned")]
    assert glyph_rows == [] and _ids(dsl["layers"]) == ["g", "t", "kept_base"]
    assert svg_layer_ids(dsl) == {"kept_base"}


def test_a_caller_image_is_never_removed_even_as_svg():
    caller = _svg("caller")
    caller["asset"] = {"source": "user", "url": _SVG_URI, "format": "", "prompt": ""}
    drawn = copy.deepcopy(caller)
    drawn.update(id="drawn", name="drawn")
    drawn["asset"]["url"] = _SVG_URI + "%20"   # not a URL the caller supplied
    dsl = {"layers": [caller, drawn]}
    assert _rows(drop_svg_layers(dsl, user_urls=[_SVG_URI])) == [("drawn", "removed")]
    assert dsl["layers"] == [caller]


def test_a_drawing_with_a_kept_child_becomes_a_group_and_never_fails():
    """B4: no retry or failure because of the ban."""
    child = _text("label")
    card = _svg("card_bg", 1, children=[child])
    flat = _text("caption")
    flat["parent"] = "frame"            # names it without being nested in it
    frame = _svg("frame", 2)
    sun = _svg("sun", 3, children=[_svg("ray", 0)])
    dsl = {"layers": [card, frame, flat, sun]}
    rows, _ = clean_model_drawings(dsl)
    assert _rows(rows) == [("card_bg", "grouped"), ("frame", "grouped"), ("sun", "removed"), ("ray", "removed")]
    assert card["type"] == "null" and "asset" not in card and card["children"] == [child]
    assert card["position"] == _svg("x", 1)["position"] and card["time_range"] == [0, 2]
    assert frame["type"] == "null" and _ids(dsl["layers"]) == ["card_bg", "label", "frame", "caption"]


def test_removal_is_by_identity():
    first, twin = _svg("same"), _svg("same")
    keep = _text("t")
    dsl = {"layers": [keep, first]}
    assert _rows(drop_svg_layers(dsl)) == [("same", "removed")]
    assert dsl["layers"] == [keep] and twin == first


def test_unhashable_ids_never_crash_the_guard():
    """B5: the normal id validation reports them later, as with the ban off."""
    svg = _svg("x")
    svg["id"] = ["x"]
    text = _text("t", content="█", size=900)
    text["id"] = {"a": 1}
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [svg, text]}
    svg_rows, glyph_rows = clean_model_drawings(dsl, keep_ids={"x"}, text_specs=[{"id": "t", "content": "x"}],
                                                keep_text_ids={"t"}, protect_ids={"g"})
    assert [row["layer_id"] for row in svg_rows + glyph_rows] == [None, None] and dsl["layers"] == []
    check_text_sizes({"meta": {"width": 400, "height": 300}, "layers": [dict(_text("u"), id=[1])]})


def test_base_svg_copies_under_a_new_id_are_kept_verbatim():
    base = {"layers": [_svg("glow")]}
    from kiwibeat.core.validators.llm_svg_guard import base_svg_assets
    renamed = _svg("glow_big")
    renamed["asset"]["svg"] = _SVG.replace("'", '"')     # re-quoted echo of the base drawing
    dsl = {"layers": [renamed]}
    assert clean_model_drawings(dsl, base_svg_assets=base_svg_assets(base)) == ([], [])
    assert renamed["asset"] == base["layers"][0]["asset"]


def test_svg_text_normalisation_ignores_quotes_and_spacing():
    spaced = "<svg  xmlns=\"http://www.w3.org/2000/svg\" viewBox = '0 0 10 10' >\n <circle cx='5' cy='5' r='4' fill='#f00' /></svg>"
    assert normalize_svg_text(spaced) == normalize_svg_text(_SVG.replace(" width='10' height='10'", ""))
    assert normalize_svg_text(_SVG) != normalize_svg_text(_SVG_BLUE) and normalize_svg_text(None) is None


_NS = "xmlns='http://www.w3.org/2000/svg'"
_RECT = f"<svg {_NS} viewBox='0 0 400 300' width='400' height='300'><rect width='400' height='300' fill='#FFFFFF'/></svg>"


def _rect_svg(rect="width='10' height='10' fill='#fff'", svg=f"{_NS} viewBox='0 0 10 10'", inner=""):
    return f"<svg {svg}><rect {rect}/>{inner}</svg>"


_CANON = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10' width='10' height='10'><rect width='10' height='10' fill='#FFFFFF'/></svg>"


@pytest.mark.parametrize("svg", [
    _rect_svg(),
    _rect_svg("width='10' height='10' fill='white'"),
    _rect_svg("width='10' height='10' fill='WHITE'"),
    _rect_svg("width='10' height='10' fill='rgb(255 255 255)'"),
    _rect_svg("width='10' height='10' fill='RGB(255,255,255)'"),
    _rect_svg("width='10' height='10' fill='rgb(100%,100%,100%)'"),
    _rect_svg("width='10' height='10' fill='hsl(0, 0%, 100%)'"),
    _rect_svg("width='100%' height='100%' fill='#ffffff'"),
    _rect_svg("width='10' height='10' style='fill: #fff; stroke: none'"),
    _rect_svg("x='0' y='0' width='10px' height='10px' fill='#fff' stroke='none' id='flash' rx='0'"),
    _rect_svg(svg="viewBox='0 0 10 10'"),                                           # no xmlns
    _rect_svg(svg=f"{_NS} viewBox='0,0,10,10' preserveAspectRatio='none' version='1.1' id='s'"),
    _rect_svg(svg=f"{_NS} width='10' height='10'"),
    _rect_svg(svg=f"{_NS} viewBox='0 0 10 10' fill='#fff'", rect="width='10' height='10'"),  # inherited fill
    "\ufeff<?xml version='1.0' encoding='UTF-8'?>\n" + _rect_svg(),
    f"<svg {_NS} viewBox='0 0 10 10'><title>闪白</title><desc>d</desc><!-- c --><rect width='10' height='10' fill='#fff'/></svg>",
    f"<SVG {_NS} viewBox='0 0 10 10'><RECT width='10' height='10' fill='#fff'></RECT></SVG>",
    "<svg:svg xmlns:svg='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><svg:rect width='10' height='10' fill='#fff'/></svg:svg>",
])
def test_solid_rect_spellings_become_the_canonical_svg(svg):
    assert canonical_solid_rect(svg) == _CANON


@pytest.mark.parametrize("svg, expected", [
    (_rect_svg("width='10' height='10' fill='rgba(0,0,0,0.6)' opacity='50%'"),
     "<rect width='10' height='10' fill='#000000' fill-opacity='0.3'/>"),
    (_rect_svg("width='10' height='10' fill='#00000080'"), "<rect width='10' height='10' fill='#000000' fill-opacity='0.502'/>"),
    (_rect_svg("x='-5' y='2' width='10' height='10' fill='red' fill-opacity='.5'"),
     "<rect x='-5' y='2' width='10' height='10' fill='#FF0000' fill-opacity='0.5'/>"),
    (_rect_svg("x='15' y='25' width='10' height='10' fill='#fff'", svg=f"{_NS} viewBox='10 20 30 40'"),
     "<rect x='5' y='5' width='10' height='10' fill='#FFFFFF'/>"),
])
def test_canonical_rect_folds_opacity_and_moves_the_view_box(svg, expected):
    assert expected in canonical_solid_rect(svg)


def test_canonical_size_falls_back_to_the_layer():
    svg = f"<svg {_NS} width='100%' height='100%'><rect width='100%' height='50%' fill='#000'/></svg>"
    assert canonical_solid_rect(svg, width=400, height=300) == (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 400 300' width='400' height='300'>"
        "<rect width='400' height='150' fill='#000000'/></svg>")
    assert canonical_solid_rect(svg) is None   # nothing to resolve the percentages against


@pytest.mark.parametrize("svg", [
    _rect_svg("width='10' height='10'"),                                          # no fill
    _rect_svg("width='10' height='10' fill='none'"),
    _rect_svg("width='10' height='10' fill='transparent'"),
    _rect_svg("width='10' height='10' fill='url(#g)'"),                           # gradient fill
    f"<svg {_NS}><defs><linearGradient id='g'/></defs><rect width='10' height='10' fill='#fff'/></svg>",
    _rect_svg("width='10' height='10' fill='#fff' filter='url(#blur)'"),          # glow
    _rect_svg("width='10' height='10' fill='#fff' stroke='#000'"),
    _rect_svg("width='10' height='10' style='fill:#fff;stroke:#000'"),
    _rect_svg("width='10' height='10' fill='#fff' transform='rotate(45)'"),
    _rect_svg("width='10' height='10' fill='#fff' clip-path='url(#c)'"),
    _rect_svg("width='10' height='10' fill='#fff' display='none'"),
    _rect_svg("width='10' height='10' fill='#fff' rx='4'"),                       # rounded: a shape
    _rect_svg("width='40' height='40' fill='#fff' rx='50%'"),
    _rect_svg("width='10' height='10' fill='#fff' rx='&amp;'"),
    _rect_svg(inner="<rect width='1' height='1' fill='#000'/>"),                  # two rects
    _rect_svg(inner="<path d='M0 0h1'/>"),
    f"<svg {_NS}><circle r='4' fill='#fff'/></svg>",
    f"<svg {_NS}><g><rect width='10' height='10' fill='#fff'/></g></svg>",
    f"<svg {_NS}><rect width='10' height='10' fill='#fff'><animate attributeName='x'/></rect></svg>",
    f"<svg {_NS}><style>rect{{fill:red}}</style><rect width='10' height='10' fill='#fff'/></svg>",
    "<!DOCTYPE svg [<!ENTITY a 'x'>]>" + _rect_svg(),
    f"<svg {_NS}><rect width='10' height='10' fill='#fff'><![CDATA[x]]></rect></svg>",
    f"<svg {_NS}><rect width='10' height='10' fill='#fff'></svg>",                  # malformed
    _rect_svg("width='10' height='10' fill='rgb(300,0,0)'"),
    _rect_svg("width='10' height='10' fill='notacolour'"),
    _rect_svg("width='0' height='10' fill='#fff'"),
    _rect_svg("width='10' height='-1' fill='#fff'"),
    _rect_svg(svg=f"{_NS} viewBox='0 0 0 10'"),
    _rect_svg(svg=f"{_NS} viewBox='0 0 W H'", rect="width='W' height='H' fill='#fff'"),
    _rect_svg() + " " * 2000,
    None,
])
def test_anything_else_is_rejected(svg):
    assert not is_solid_rect_svg(svg)


def _rect_layer(lid="flash", z=4, svg=_RECT, **asset):
    layer = _svg(lid, z)
    layer.update(width=400, height=300, anchor=_static([0, 0, 0]), position=_static([0, 0, z]),
                 opacity={"a": True, "animation": [{"t": [0, 0.4], "start": [1], "end": [0], "easing": [0, 0, 1, 1]}]})
    layer["asset"] = {"source": "llm_svg", "format": "svg", "url": "", "svg": svg, "prompt": "闪白", **asset}
    return layer


def test_solid_rect_layer_stays_canonical_and_other_forms_go():
    kept = _rect_layer("kept", svg=f"<svg viewBox='0 0 400 300'><rect width='400' height='300' fill='white'/></svg>")
    bare = _rect_layer("bare")
    del bare["asset"]["format"]
    dsl = {"layers": [kept, bare, _rect_layer("as_user", source="user"), _rect_layer("with_url", url="https://x.test/a.svg"),
                      _rect_layer("png", format="png"), _rect_layer("stroked", svg=_rect_svg("width='1' height='1' fill='#fff' stroke='#000'"))]}
    assert _rows(drop_svg_layers(dsl)) == [("as_user", "removed"), ("with_url", "removed"), ("png", "removed"),
                                          ("stroked", "removed")]
    assert _ids(dsl["layers"]) == ["kept", "bare"] and bare["asset"]["format"] == "svg"
    assert kept["asset"]["svg"] == _RECT and bare["asset"]["svg"] == _RECT


@pytest.mark.parametrize("content, expected", [
    ("█", True), (" ■ ■ ", True), ("●▲◆", True), ("━━┃", True), ("▀▄\n▌▐", True), ("⬛", True), ("⬜️", True),
    ("⬤", True), ("⭐", True), ("★☆", True), ("🟥🟦", True),
    ("■ 限时", False), ("•••", False), ("→", False), ("▶ 立即查看", False), ("", False), ("   ", False), (None, False),
])
def test_glyph_text_detection(content, expected):
    assert is_glyph_text(content) is expected


def test_only_oversized_glyph_text_goes():
    """B7: small ▶ ─── ●●● stays; a glyph block at >= 25% of the short side goes."""
    canvas = {"width": 400, "height": 300}                          # limit 75 px
    small = [_text("arrow", content="▶", size=24), _text("rule", content="───", size=40), _text("dots", content="●●●", size=74)]
    block = _text("block", content="█", size=75)
    scaled = _text("scaled", content="⬛", size=40)
    scaled["scale"] = {"a": True, "animation": [{"t": [0, 1], "start": [1, 1, 1], "end": [2, 2, 1], "easing": [0, 0, 1, 1]}]}
    in_big_group = _null("big", 0, [_text("star", content="★", size=40)])
    in_big_group["scale"] = _static([2, 2, 1])
    dsl = {"meta": canvas, "layers": small + [block, scaled, in_big_group]}
    _, rows = clean_model_drawings(dsl)
    assert _rows(rows) == [("block", "removed"), ("scaled", "removed"), ("star", "removed"), ("big", "pruned")]
    assert _ids(dsl["layers"]) == ["arrow", "rule", "dots"]


def test_glyph_layers_go_unless_the_caller_or_the_base_owns_them():
    block = _text("block", content="█", size=4096)
    nested = _text("nested", content="")
    nested.pop("content")
    nested["text"] = {"content": "■■", "size": 900}
    group = _null("g", 0, [nested, _text("label", content="限时 ■", size=900)])
    dsl = {"meta": {"width": 400, "height": 300},
           "layers": [block, group, _text("caller_by_id", content="●", size=900),
                      _text("renamed", content="▲▲", size=900), _text("base_deco", content="◆", size=900)]}
    specs = [{"id": "caller_by_id", "content": "●"}, {"id": "txt_9", "content": "▲▲"}]
    removed = drop_glyph_layers(dsl, text_specs=specs, keep_ids={"base_deco"})
    assert _rows(removed) == [("block", "removed"), ("nested", "removed")]
    assert _ids(dsl["layers"]) == ["g", "label", "caller_by_id", "renamed", "base_deco"]


def test_glyph_layer_with_children_becomes_a_group():
    bar = _text("bar", content="▬▬", size=900, )
    bar["children"] = [_text("label")]
    bar["children"][0]["parent"] = "bar"
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [bar]}
    assert _rows(drop_glyph_layers(dsl)) == [("bar", "grouped")]
    assert bar["type"] == "null" and "content" not in bar and "size" not in bar and _ids(bar["children"]) == ["label"]


def test_text_larger_than_the_canvas_is_a_retryable_error():
    dsl = {"meta": {"width": 400, "height": 300}, "layers": [_text("huge", content="大", size=401)]}
    with pytest.raises(OversizedTextError, match="font size 401, over the canvas's longer side 400") as caught:
        check_text_sizes(dsl)
    assert "字号 401 超过画布长边 400" in caught.value.model_feedback
    caught.value.stage = "validate_particle_dsl"
    assert describe_failure(caught.value)["error_code"] == "MODEL_RESULT_INVALID"
    assert describe_failure(caught.value)["retryable"] is True
    check_text_sizes(dsl, text_specs=[{"id": "huge", "content": "x"}])          # the caller's
    check_text_sizes(dsl, text_specs=[{"id": "t", "content": "大"}])            # matched by content
    check_text_sizes(dsl, keep_text_ids={"huge"})                               # the edit base's
    check_text_sizes({"meta": {"width": 400, "height": 300}, "layers": [_text("ok", size=400)]})


# ---------------------------------------------------------------- pipelines


class _LLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_text(self, *args, **kwargs):
        return "asset"

    def generate_dsl(self, system, user, **kwargs):
        self.calls.append((system, user))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


def _config(tmp_path, retries=1, **overrides):
    overrides.setdefault("motion_check", False)
    return AgentConfig(output_root=tmp_path, validation_retries=retries, lottie_image_mode="url", **overrides)


def _deps(cfg, llm):
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, run_id="svg-test", debug=False)


def _ids(layers):
    out = []
    for layer in layers:
        out.append(layer["id"])
        out.extend(_ids(layer.get("children") or []))
    return out


# --- text_only (exempt)


# --- with_layer_urls


# --- with_particle_effects


# --- edit_dsl


def _edit(tmp_path, responses, *, base=None, retries=1, **overrides):
    cfg = _config(tmp_path, retries, **overrides)
    llm = _LLM(responses)
    out = EditDslPipeline().run(AgentInput(base_dsl=base or _edit_base(), edit_instruction="光晕换成蓝色并放大"),
                                _deps(cfg, llm))
    return out, llm


def _warned(out):
    return [(w["code"], _rows(w["layers"])) for w in out.warnings]


# --- edit_layers


# --------------------------------------------------------------------- docs


def test_rollback_config_is_a_plain_field():
    assert dataclasses.replace(AgentConfig(), allow_llm_svg=True).allow_llm_svg
    assert issubclass(OversizedTextError, ValidationError)
