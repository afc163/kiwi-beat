"""Native text assets (``text_layers``): parsing, prompt, output consistency, rotation."""

import copy
from dataclasses import replace

import pytest

from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import RouterError, ValidationError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.router import Router
from kiwibeat.core.types import AgentInput, OutputFormat, PipelineName
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.text_blocks import TEXT_BLOCK_KEYS, normalize_text_blocks, set_text_field, text_fields
from kiwibeat.core.validators.text_layers import (
    apply_text_rotations,
    parse_text_layers,
    prompt_lines,
    rest_position,
    validate_text_layers,
)

from . import test_particle_generation as particle_case

RAW = {"id": "txt_1", "content": "示例标题", "bbox": [200, 120, 300, 60],
       "font_family": "AlibabaPuHuiTi", "font_size": 40, "color": "#3366cc", "letter_spacing": 0}


def _static(value):
    return {"a": False, "value": value}


def _text_layer(spec, **props):
    px, py = spec["position"]
    layer = {
        "id": spec["id"], "name": spec["content"], "type": "text", "width": spec["bbox"][2], "height": spec["bbox"][3],
        "description": {"self": spec["content"], "composite": spec["content"]}, "parent": None, "time_range": [0, 2],
        "content": spec["content"], "font": spec["font"], "size": spec["size"], "color": spec["color"],
        "align": spec["align"], "letter_spacing": spec["letter_spacing"],
        "position": _static([px, py, 2]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
        "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": [],
    }
    layer.update(props)
    return layer


def _dsl(*layers):
    return {"meta": {"name": "t", "width": 800, "height": 450, "duration": 2, "fps": 30, "loop": True},
            "layers": list(layers)}


def _shaped(spec, shape, **props):
    """``_text_layer`` as the model writes it (flat) or as pipelines see it (nested block)."""
    layer = _text_layer(spec, **props)
    if shape == "nested":
        normalize_text_blocks(_dsl(layer))
    return layer


# --- request field -----------------------------------------------------------

def test_parse_normalizes_fields_and_computes_rest_position():
    [spec] = parse_text_layers([RAW])
    assert spec["font"] == "AlibabaPuHuiTi" and spec["size"] == 40.0 and spec["color"] == "#3366CC"
    assert spec["align"] == "left" and spec["rotation"] == 0.0 and spec["letter_spacing"] == 0.0
    # left align: x at the bbox left edge; baseline = (h - size)/2 + 0.8*size below the top
    assert spec["position"] == [200.0, round(120 + (60 - 40) / 2 + 0.8 * 40, 3)]
    centre = parse_text_layers([{**RAW, "align": "center", "rotation": [0, 0, 12]}])[0]
    assert centre["position"][0] == 200 + 150 and centre["rotation"] == 12.0
    assert parse_text_layers(None) == []
    assert parse_text_layers([{**RAW, "id": None}])[0]["id"] == "txt_1"


@pytest.mark.parametrize("patch, message", [
    ({"content": " "}, "content must not be empty"),
    ({"bbox": [0, 0, 10]}, "bbox"),
    ({"bbox": [0, 0, 0, 10]}, "bbox"),
    ({"font_family": ""}, "font_family"),
    ({"font_size": 0}, "font_size"),
    ({"color": "red"}, "#RRGGBB"),
    ({"align": "justify"}, "align"),
    ({"rotation": [5, 0, 10]}, "Z axis only"),
])
def test_parse_rejects_bad_fields(patch, message):
    with pytest.raises(ValueError, match=message):
        parse_text_layers([{**RAW, **patch}])


def test_parse_rejects_duplicate_ids_and_non_list():
    with pytest.raises(ValueError, match="empty or repeated"):
        parse_text_layers([RAW, RAW])
    with pytest.raises(ValueError, match="must be an array"):
        parse_text_layers({"content": "x"})


# --- prompt & router ---------------------------------------------------------

def test_prompt_lists_text_assets_with_verbatim_fields():
    specs = parse_text_layers([RAW, {**RAW, "id": "txt_2", "content": "示例按钮", "rotation": 8}])
    text = PromptRegistry._build_user_with_layers(
        "标题滑入", ["https://example.invalid/bg.png"], None, False, (800, 450), text_layers=specs)
    assert "文字素材" in text
    assert "[T1] id=txt_1 content='示例标题' font='AlibabaPuHuiTi' size=40 color=#3366CC" in text
    assert "position=[200, 162]" in text  # baseline = (60-40)/2 + 0.8*40 = 42 below the bbox top
    assert "[T2]" in text and "rotation=8" in text and "不要写进 DSL" in text
    assert prompt_lines([]) == []


def test_router_requires_layer_urls_with_text_layers():
    specs = parse_text_layers([RAW])
    with pytest.raises(RouterError, match="layer_urls"):
        Router.route(AgentInput(text="标题滑入", text_layers=specs))
    with pytest.raises(RouterError, match="ref_image_url"):
        Router.route(AgentInput(text="标题滑入", text_layers=specs, ref_image_url="https://x/ref.png"))
    assert Router.route(AgentInput(text="标题滑入", text_layers=specs,
                                   layer_urls=["https://x/bg.png"])).value == "with_layer_urls"


def _particle_effects(particle_id="particle_reward__system_01"):
    raw = particle_case._particle_effects()
    raw[0]["particle_layers"][0]["id"] = particle_id
    return raw


def test_router_sends_text_with_particles_to_the_particle_pipeline():
    specs = parse_text_layers([RAW])
    inp = AgentInput(text="标题弹出，金币爆发", text_layers=specs, layer_urls=["https://x/bg.png"],
                     particle_effects=_particle_effects(), output_format=OutputFormat.IR)
    assert Router.route(inp) == PipelineName.WITH_PARTICLE_EFFECTS
    # Every other rule still holds.
    for patch, message in (
        ({"ref_image_url": "https://x/ref.png"}, "ref_image_url"),
        ({"layer_urls": []}, "needs layer_urls"),
        ({"output_format": OutputFormat.LOTTIE}, "IR/DSL"),
        ({"base_dsl": {"meta": {}, "layers": []}}, "edit fields"),
        ({"edit_instruction": "更快"}, "edit fields"),
    ):
        with pytest.raises(RouterError, match=message):
            Router.route(replace(inp, **patch))


@pytest.mark.parametrize("raw, particle_id", [
    ({**RAW, "id": "coins"}, "coins"),
    ({**RAW, "id": None}, "txt_1"),   # the defaulted id counts too
])
def test_text_id_equal_to_particle_id_is_an_invalid_request(raw, particle_id):
    inp = AgentInput(text="标题弹出，金币爆发", text_layers=parse_text_layers([raw]),
                     layer_urls=["https://x/bg.png"], particle_effects=_particle_effects(particle_id),
                     output_format=OutputFormat.IR)
    with pytest.raises(RouterError, match="ids clash") as caught:
        Router.route(inp)
    assert str(caught.value) == f"text_layers ids clash with particle_layers ids: ['{particle_id}']"
    assert describe_failure(caught.value)["error_code"] == "INVALID_REQUEST"


def test_particle_prompt_lists_text_assets_and_their_occupied_area(tmp_path):
    registry = particle_case._deps(tmp_path, particle_case._StubLLM([])).prompts
    specs = parse_text_layers([RAW, {**RAW, "id": "txt_2", "content": "示例按钮", "rotation": 8}])
    shared = dict(layer_urls=["https://x/bg.png"], canvas_size=(800, 450), particle_effects=_particle_effects())
    _, user = registry.build(PipelineName.WITH_PARTICLE_EFFECTS, "标题弹出", **shared, text_layers=specs)
    assert "[T1] id=txt_1 content='示例标题' font='AlibabaPuHuiTi' size=40 color=#3366CC" in user
    assert "align=left width=300 height=60 position=[200, 162], 固定占用区=[200, 120, 300, 60]" in user
    assert "[T2] id=txt_2" in user and "rotation=8 (顺时针度数，服务端后处理施加，不要写进 DSL)" in user
    assert "- 文字素材的固定占用区（[x,y,w,h]，位置不会变）：[T1]「示例标题」[200, 120, 300, 60]" in user
    assert "已准备的粒子效果" in user and user.index("文字素材") < user.index("已准备的粒子效果")
    _, without = registry.build(PipelineName.WITH_PARTICLE_EFFECTS, "标题弹出", **shared)
    assert "文字素材" not in without
    assert registry.build(PipelineName.WITH_PARTICLE_EFFECTS, "标题弹出", **shared, text_layers=[])[1] == without


# --- output consistency ------------------------------------------------------

def test_faithful_output_passes_and_missing_style_fields_are_repaired():
    [spec] = parse_text_layers([RAW])
    layer = _text_layer(spec)
    del layer["font"], layer["letter_spacing"]
    layer["width"] = 250
    dsl = _dsl(layer)

    repairs = validate_text_layers(dsl, [spec])

    assert {(r["field"], r["to"]) for r in repairs} == {("font", "AlibabaPuHuiTi"), ("letter_spacing", 0.0), ("width", 300.0)}
    assert layer["font"] == "AlibabaPuHuiTi" and layer["width"] == 300.0
    assert validate_text_layers(dsl, [spec]) == []


@pytest.mark.parametrize("shape", ["flat", "nested"])
def test_rounded_size_is_repaired_to_the_spec_value(shape):
    """The prompt prints size with :g, so 18.437219 comes back as 18.4372: accepted (|diff| <= 0.5)
    and written back exactly, in the place that renders (the text block when there is one)."""
    [spec] = parse_text_layers([{**RAW, "font_size": 18.437219}])
    layer = _shaped(spec, shape, size=18.4372)
    dsl = _dsl(layer)

    repairs = validate_text_layers(dsl, [spec])

    assert [(r["field"], r["from"], r["to"]) for r in repairs] == [("size", 18.4372, 18.437219)]
    assert text_fields(layer)["size"] == 18.437219
    if shape == "nested":
        assert "size" not in layer and list(layer["text"]) == list(TEXT_BLOCK_KEYS)
    assert validate_text_layers(dsl, [spec]) == []
    # Tolerance unchanged: 0.5 still passes (and is repaired), more than 0.5 is a retry.
    edge = _dsl(_shaped(spec, shape, size=spec["size"] + 0.5))
    assert [r["field"] for r in validate_text_layers(edge, [spec])] == ["size"]
    with pytest.raises(ValidationError, match="size should be 18.4372") as caught:
        validate_text_layers(_dsl(_shaped(spec, shape, size=spec["size"] + 0.6)), [spec])
    assert "size 应为 18.4372" in caught.value.model_feedback


def test_match_by_content_renames_layer_to_spec_id():
    [spec] = parse_text_layers([RAW])
    dsl = _dsl(_text_layer(spec, id="title_text"))
    repairs = validate_text_layers(dsl, [spec])
    assert dsl["layers"][0]["id"] == "txt_1"
    assert any(r["field"] == "id" and r["from"] == "title_text" for r in repairs)


@pytest.mark.parametrize("shape", ["flat", "nested"])
@pytest.mark.parametrize("patch, message, feedback", [
    ({"content": "示例标题！"}, "content was rewritten", "内容被改写"),
    ({"size": 48}, "size", "size"),
    ({"color": "#FFFFFF"}, "color", "color"),
    # align changed together with a position recomputed for it: no single reading
    ({"align": "center", "position": {"a": False, "value": [350, 162, 2]}}, "align", "align"),
])
def test_changed_content_or_style_is_rejected(shape, patch, message, feedback):
    [spec] = parse_text_layers([RAW])
    dsl = _dsl(_shaped(spec, shape, **patch))
    with pytest.raises(ValidationError, match=message) as caught:
        validate_text_layers(dsl, [spec])
    assert feedback in caught.value.model_feedback


@pytest.mark.parametrize("shape", ["flat", "nested"])
@pytest.mark.parametrize("align", [None, "center"])
def test_lost_align_is_restored_when_the_position_is_ours(shape, align):
    # The model drops or changes align but keeps the position computed for the
    # requested align, so that align is the one that renders there: it is
    # restored instead of failing with "align should be ..., got left".
    [spec] = parse_text_layers([{**RAW, "align": "right"}])
    layer = _shaped(spec, shape, align=align)
    if shape == "flat" and align is None:
        layer.pop("align")
    repairs = validate_text_layers(_dsl(layer), [spec])
    assert text_fields(layer)["align"] == "right"
    assert {"layer_id": "txt_1", "field": "align", "from": align, "to": "right"} in repairs


def test_lost_align_with_entry_motion_ending_at_rest_is_restored():
    [spec] = parse_text_layers([{**RAW, "align": "center"}])
    px, py = spec["position"]
    move = {"a": True, "animation": [{"t": [0, 0.5], "start": [px, py + 200, 2], "end": [px, py, 2],
                                      "easing": [0.2, 0, 0.2, 1]}]}
    layer = _text_layer(spec, align="left", position=move)
    validate_text_layers(_dsl(layer), [spec])
    assert layer["align"] == "center"


@pytest.mark.parametrize("props", [
    {"anchor": {"a": False, "value": [150, 0, 0]}},   # anchor moved the align point
    {"parent": "grp"},                               # relative position: cannot compare
])
def test_lost_align_is_not_guessed(props):
    [spec] = parse_text_layers([{**RAW, "align": "center"}])
    with pytest.raises(ValidationError, match="align should be center") as caught:
        validate_text_layers(_dsl(_text_layer(spec, align="left", **props)), [spec])
    assert "align 应为 center" in caught.value.model_feedback


def test_missing_and_duplicated_text_are_rejected():
    [spec] = parse_text_layers([RAW])
    with pytest.raises(ValidationError, match="is missing from the output") as caught:
        validate_text_layers(_dsl(), [spec])
    assert "缺失" in caught.value.model_feedback
    with pytest.raises(ValidationError, match="appears 2 times") as caught:
        validate_text_layers(_dsl(_text_layer(spec), _text_layer(spec)), [spec])
    assert "出现 2 次" in caught.value.model_feedback


# --- one text shape: the nested block wins, as in the converter ---------------

def test_text_fields_read_the_block_first():
    flat = {"type": "text", "content": "a", "size": 12, "line_height": 1.2}
    assert text_fields(flat) == {"content": "a", "size": 12}
    assert text_fields({**flat, "text": None}) == {"content": "a", "size": 12}
    assert text_fields({**flat, "text": {"content": "b", "color": "#000000"}}) == {"content": "b", "color": "#000000"}
    assert text_fields({**flat, "text": "b"}) == {}
    layer = {**flat, "text": {"size": 12, "content": "b"}}
    set_text_field(layer, "font", "F")
    set_text_field(layer, "width", 10)
    assert list(layer["text"].items()) == [("content", "b"), ("font", "F"), ("size", 12)]
    assert layer["width"] == 10 and "font" not in layer
    set_text_field(flat, "font", "F")
    assert flat["font"] == "F"


def test_flat_and_nested_shapes_repair_to_the_same_output():
    [spec] = parse_text_layers([RAW])
    outputs = []
    for shape in ("flat", "nested"):
        layer = _shaped(spec, shape, id="title_text", width=250)
        if shape == "flat":
            del layer["font"], layer["letter_spacing"]
        else:
            del layer["text"]["font"], layer["text"]["letter_spacing"]
        dsl = _dsl(layer)
        repairs = validate_text_layers(dsl, [spec])     # matched by the block's content in the nested case
        assert {r["field"] for r in repairs} == {"id", "font", "letter_spacing", "width"}
        if shape == "nested":
            assert layer["text"]["font"] == "AlibabaPuHuiTi" and "font" not in layer   # repaired in the block
        normalize_text_blocks(dsl)
        assert validate_text_layers(dsl, [spec]) == []
        outputs.append(dsl)
    assert outputs[0] == outputs[1]
    layer = outputs[0]["layers"][0]
    assert layer["id"] == "txt_1" and layer["width"] == 300.0 and list(layer["text"]) == list(TEXT_BLOCK_KEYS)
    assert layer["text"] == {"content": "示例标题", "font": "AlibabaPuHuiTi", "size": 40.0, "color": "#3366CC",
                             "align": "left", "letter_spacing": 0.0}


def test_conflicting_shapes_are_judged_by_the_block_that_renders():
    [spec] = parse_text_layers([RAW])
    # Flat content right, block wrong: rejected, because the block is what is returned.
    wrong = _text_layer(spec, text={"content": "WRONG", "size": 40, "color": "#3366CC"})
    with pytest.raises(ValidationError, match="content was rewritten as 'WRONG'") as caught:
        validate_text_layers(_dsl(wrong), [spec])
    assert "内容被改写为 'WRONG'" in caught.value.model_feedback
    normalize_text_blocks(_dsl(wrong))
    assert text_fields(wrong)["content"] == "WRONG" and "content" not in wrong
    # Flat style right, block style off: repaired inside the block.
    off = _text_layer(spec, text={"content": spec["content"], "font": "Arial", "size": 40, "color": "#3366cc",
                                  "align": "LEFT", "letter_spacing": 3})
    dsl = _dsl(off)
    repairs = validate_text_layers(dsl, [spec])
    assert {(r["field"], r["from"], r["to"]) for r in repairs} == {("font", "Arial", "AlibabaPuHuiTi"),
                                                                   ("letter_spacing", 3, 0.0)}
    normalize_text_blocks(dsl)
    assert off["text"]["font"] == "AlibabaPuHuiTi" and off["text"]["letter_spacing"] == 0.0
    assert not set(TEXT_BLOCK_KEYS) & set(off)


def test_no_specs_is_a_noop():
    dsl = _dsl(_text_layer(parse_text_layers([RAW])[0], content="随便"))
    before = copy.deepcopy(dsl)
    assert validate_text_layers(dsl, []) == []
    assert dsl == before


# --- rotation ----------------------------------------------------------------

def test_text_rotation_wraps_about_bbox_centre_and_keeps_text_animation():
    [spec] = parse_text_layers([{**RAW, "rotation": 24}])
    breathe = {"a": True, "animation": [{"t": [0, 2], "start": [1, 1, 1], "end": [1.1, 1.1, 1], "easing": [0.4, 0, 0.6, 1]}]}
    layer = _text_layer(spec, scale=breathe)
    dsl = _dsl(layer)

    report = apply_text_rotations(dsl, [spec])

    assert len(report) == 1 and report[0]["wrapped"] and report[0]["wrapper_id"] == "txt_1__rot"
    assert report[0]["unit_kind"] == "layer" and report[0]["has_layout"] is True
    wrapper = dsl["layers"][0]
    # v = bbox centre (350, 150) - align point (200, 162): the wrapper pivots on the bbox centre
    assert wrapper["type"] == "null" and wrapper["rotation"] == _static([0, 0, 24.0])
    assert wrapper["position"] == _static([350.0, 150.0, 2]) and wrapper["anchor"] == _static([150.0, -12.0, 0])
    child = wrapper["children"][0]
    assert child is layer and child["position"] == _static([0, 0, 0]) and child["anchor"] == _static([0, 0, 0])
    assert child["scale"] == breathe and child["rotation"] == _static([0, 0, 0])   # text keeps its own animation
    validate_animation_schema(dsl)
    assert apply_text_rotations(dsl, [spec])[0]["reason"] == "already_wrapped"


