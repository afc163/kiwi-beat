"""Returned text layers carry both the flat fields and the nested ``text`` block."""

from __future__ import annotations

import copy


from kiwibeat.core.validators.text_blocks import TEXT_BLOCK_KEYS, collapse_text_blocks, normalize_text_blocks
from kiwibeat.core.validators.text_layers import parse_text_layers, validate_text_layers

from .test_text_layers import RAW, _dsl, _text_layer


def _static(value):
    return {"a": False, "value": value}


def _flat_text(layer_id="title", **props):
    layer = {
        "id": layer_id, "name": "标题", "type": "text", "width": 300, "height": 80,
        "description": {"self": "标题", "composite": "标题"}, "parent": None, "time_range": [0, 2],
        "content": "限时优惠", "font": "PingFang SC", "size": 48, "color": "#FF0000",
        "align": "center", "letter_spacing": 2,
        "position": _static([200, 100, 1]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
        "rotation": _static([0, 0, 0]), "opacity": _static(1), "children": [],
    }
    layer.update(props)
    return layer


# --- shape -------------------------------------------------------------------

def test_flat_text_moves_into_nested_block():
    layer = _flat_text()
    dsl = _dsl(layer)
    rows = normalize_text_blocks(dsl)
    assert rows == [{"layer_id": "title", "action": "block_added"}]
    assert layer["text"] == {"content": "限时优惠", "font": "PingFang SC", "size": 48, "color": "#FF0000",
                             "align": "center", "letter_spacing": 2}
    assert list(layer["text"]) == list(TEXT_BLOCK_KEYS)
    assert not set(TEXT_BLOCK_KEYS) & set(layer)                    # flat fields moved, not copied
    assert normalize_text_blocks(dsl) == []                         # idempotent


def test_partial_flat_text_fills_lint_required_keys_with_serializer_defaults():
    layer = _flat_text(size="36")
    for key in ("color", "font", "letter_spacing", "align"):
        del layer[key]
    rows = normalize_text_blocks(_dsl(layer))
    assert rows[0]["defaulted"] == ["color"]
    assert layer["text"] == {"content": "限时优惠", "size": 36.0, "color": "#000000"}
    assert not set(TEXT_BLOCK_KEYS) & set(layer)


def test_existing_nested_block_wins_and_flat_fields_are_dropped():
    block = {"content": "立即领取", "font": "x", "size": 30, "color": "#00FF00", "align": "left",
             "letter_spacing": 0}
    layer = _flat_text(text=copy.deepcopy(block))
    for key in TEXT_BLOCK_KEYS:
        layer.pop(key, None)
    layer["content"] = "立即领取"
    rows = normalize_text_blocks(_dsl(layer))
    assert rows[0] == {"layer_id": "title", "action": "flat_dropped", "keys": ["content"]}
    assert layer["text"] == block
    assert not set(TEXT_BLOCK_KEYS) & set(layer)


def test_line_height_is_stripped_from_flat_and_nested_shapes():
    flat = _flat_text("flat", line_height=1.4)
    nested = {**{k: v for k, v in _flat_text("nested").items() if k not in TEXT_BLOCK_KEYS},
              "text": {"content": "嵌套", "size": 20, "color": "#123456", "line_height": 32}}
    both = _flat_text("both", line_height=1.5, text={"content": "两种", "size": 24, "color": "#000000",
                                                     "line_height": 1.1})
    for key in TEXT_BLOCK_KEYS:
        both.pop(key)
    dsl = _dsl(flat)
    dsl["layers"] += [nested, both]
    expected_flat = {key: flat[key] for key in TEXT_BLOCK_KEYS}
    rest = {layer["id"]: {k: copy.deepcopy(v) for k, v in layer.items() if k not in (*TEXT_BLOCK_KEYS, "line_height", "text")}
            for layer in dsl["layers"]}
    rows = normalize_text_blocks(dsl)
    assert rows == [
        {"layer_id": "flat", "action": "block_added", "dropped": ["line_height"]},
        {"layer_id": "nested", "action": "dropped", "dropped": ["line_height"]},
        {"layer_id": "both", "action": "dropped", "dropped": ["line_height"]},
    ]
    assert flat["text"] == expected_flat
    assert nested["text"] == {"content": "嵌套", "size": 20, "color": "#123456"}
    assert both["text"] == {"content": "两种", "size": 24, "color": "#000000"}
    for layer in dsl["layers"]:
        assert "line_height" not in layer and "line_height" not in layer["text"]
        assert {k: v for k, v in layer.items() if k != "text"} == rest[layer["id"]]
    assert normalize_text_blocks(dsl) == []                         # idempotent


def test_edit_base_drops_line_height_before_collapsing():
    layer = _flat_text(line_height=1.4, text={"content": "新文案", "size": 40, "color": "#FFFFFF",
                                              "line_height": 1.6})
    base = _dsl(layer)
    assert collapse_text_blocks(base) == ["title"]
    assert "text" not in layer and "line_height" not in layer and layer["content"] == "新文案"


def test_second_pass_is_a_noop_and_nested_children_are_reached():
    child = _flat_text("child", parent="group")
    group = {**_flat_text("group"), "type": "null", "children": [child]}
    for key in TEXT_BLOCK_KEYS:
        group.pop(key)
    dsl = _dsl(group)
    normalize_text_blocks(dsl)
    assert "text" in child and "text" not in group
    before = copy.deepcopy(dsl)
    assert normalize_text_blocks(dsl) == [] and dsl == before


def test_null_text_block_counts_as_missing():
    layer = _flat_text(text=None)
    normalize_text_blocks(_dsl(layer))
    assert layer["text"]["content"] == "限时优惠"


# --- Lottie output identical --------------------------------------------------


def test_native_text_validates_in_either_shape_and_keeps_content():
    [spec] = parse_text_layers([RAW])
    dsl = _dsl(_text_layer(spec))
    assert validate_text_layers(dsl, [spec]) == []   # the flat model output as written
    normalize_text_blocks(dsl)                       # pipelines nest right after parsing
    assert validate_text_layers(dsl, [spec]) == []
    assert dsl["layers"][0]["text"]["content"] == spec["content"]


# --- downstream lint ----------------------------------------------------------


# --- pipeline -----------------------------------------------------------------

