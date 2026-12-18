"""``kiwibeat prepare`` / ``check`` on targeted layer edits (``edit_layers``):
the context (base', resolved targets, locked layers, the editable fields,
the replacement images, the overrides), the prompt files against what
``generate`` sends, and ``check``'s result against ``generate``'s for the same
answer, a code-only edit included.

All inputs are built here (images drawn with Pillow in ``tmp_path``); no
network, no model endpoint, no design-bridge.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from kiwibeat import bridge, cli
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.pipelines import edit_layers
from kiwibeat.pipelines.edit_common import iter_layers

from .test_cmd_prepare import (
    RECT_SVG, STATIC, ScriptedModel, draw_images, generate, image_layer, moving, prepare, write_json,
)


@pytest.fixture(autouse=True)
def no_bridge(monkeypatch):
    """No Node in these tests."""
    monkeypatch.setattr(bridge, "available", lambda: False)


class NoModel(ScriptedModel):
    """generate's model for a code-only edit: must never be asked."""

    def generate_dsl(self, *args, **kwargs):
        raise AssertionError("the model was called for a code-only edit")


def run_check(capsys, ctx: Path, raw, out: Path, *extra):
    argv = ["check", "--context", str(ctx)]
    if raw is not None:
        argv += ["--input", str(raw)]
    code = cli.main(argv + ["--output", str(out), *extra])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return code, json.loads(lines[0])


def draw_moon(folder: Path) -> Path:
    """The replacement image: another size (150 x 120) than the sun it replaces (100 x 100)."""
    moon = Image.new("RGBA", (150, 120), (0, 0, 0, 0))
    ImageDraw.Draw(moon).ellipse([20, 10, 130, 110], fill=(220, 220, 255, 255))
    path = folder / "moon.png"
    moon.save(path)
    return path


def user_image(*args, **kwargs) -> dict:
    """An image layer as generate writes one (a caller image has an empty asset format)."""
    layer = image_layer(*args, **kwargs)
    layer["asset"]["format"] = ""
    return layer


def edit_base(images: dict) -> dict:
    """A base with two images at the root and a group holding an image and a drawn box."""
    url = {name: path_to_file_url(path) for name, path in images.items()}
    title = user_image("title", url["title"], 200, 80, {"a": False, "value": [100, 40, 1]},
                        anchor=(100, 40, 0), parent="pair")
    box = {
        "id": "box", "name": "the box", "type": "layer", "parent": "pair", "width": 40, "height": 40,
        "time_range": [0, 2], "description": {"self": "box", "composite": "box"},
        "asset": {"source": "llm_svg", "format": "svg", "svg": RECT_SVG, "prompt": "box"},
        "position": moving([20, 100, 2], [180, 100, 2], t=(0, 1.0)),
        "anchor": {"a": False, "value": [20, 20, 0]}, **copy.deepcopy(STATIC),
    }
    pair = {
        "id": "pair", "name": "pair", "type": "null", "width": 300, "height": 200, "time_range": [0, 2],
        "description": {"self": "pair", "composite": "pair"},
        "position": {"a": False, "value": [50, 250, 3]}, "anchor": {"a": False, "value": [0, 0, 0]},
        **copy.deepcopy(STATIC), "children": [title, box],
    }
    return {
        "meta": {"name": "base", "duration": 2, "fps": 30, "width": 300, "height": 400, "loop": True},
        "layers": [
            user_image("bg", url["bg"], 300, 400, {"a": False, "value": [0, 0, 0]}),
            user_image("sun", url["sun"], 100, 100, moving([150, 100, 1], [150, 200, 1], t=(0, 1.0)),
                        anchor=(50, 50, 0)),
            pair,
        ],
    }


def edit_request(tmp_path: Path, **fields) -> Path:
    images = draw_images(tmp_path / "art")
    draw_moon(tmp_path / "art")
    request = {"base_dsl": edit_base(images), **fields}
    return write_json(tmp_path / "edit.json", request)


def model_edit_request(tmp_path: Path) -> Path:
    """The full case: an instruction, a target by id and one by name, a
    replacement image of another size, a new duration."""
    return edit_request(
        tmp_path,
        edit_instruction="replace the sun by the moon and let it rise slower; the box moves faster",
        target_layers=["sun", "the box"],
        replacement_assets={"sun": "art/moon.png"},
        meta_overrides={"duration": 4},
    )


def prepared(tmp_path: Path, capsys, request: Path):
    out = tmp_path / "ctx"
    code, result = prepare(capsys, request, out)
    assert code == 0, result
    return out, result, json.loads((out / "context.json").read_text(encoding="utf-8"))


def layers_by_id(dsl: dict) -> dict:
    return {layer["id"]: layer for layer in iter_layers(dsl["layers"])}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def host_answer(base_prime: dict) -> dict:
    """What a host writes from base_dsl.json: the targets changed as asked,
    plus edits the splice must throw away (a locked layer moved, a locked
    child faded, the duration changed, a layer added)."""
    answer = copy.deepcopy(base_prime)
    layers = layers_by_id(answer)
    layers["sun"]["position"] = moving([150, 120, 1], [150, 260, 1], t=(0, 3.0))
    layers["sun"]["description"] = {"self": "the moon rises", "composite": "the moon rises slowly"}
    layers["box"]["position"] = moving([20, 100, 2], [180, 100, 2], t=(0, 1.0))
    layers["bg"]["position"] = {"a": False, "value": [10, 10, 0]}                     # locked
    layers["title"]["opacity"] = {"a": False, "value": 0.2}                           # locked, inside a group
    answer["meta"]["duration"] = 9                                                     # locked
    answer["meta"]["name"] = "moonrise"                                                # meta.name may change
    answer["layers"].append(user_image("extra", layers["bg"]["asset"]["url"], 10, 10,
                                        {"a": False, "value": [0, 0, 9]}))             # added: dropped
    return answer


# --- prepare ------------------------------------------------------------------------------

def test_prepare_targeted_edit_writes_base_prime_targets_and_rules(tmp_path, capsys):
    request = model_edit_request(tmp_path)
    ctx, result, context = prepared(tmp_path, capsys, request)
    assert result["pipeline"] == "edit_layers" and result["code_only"] is False
    assert result["files"]["base_dsl"] == str(ctx.resolve() / "base_dsl.json")
    assert context["pipeline"] == "edit_layers" and context["code_only"] is False
    assert context["canvas"] == {"width": 300, "height": 400}

    # base_dsl.json is base': the overrides applied, every layer retimed (x2); no replacement yet.
    base = read(ctx / "base_dsl.json")
    assert base["meta"]["duration"] == 4.0
    layers = layers_by_id(base)
    assert layers["bg"]["time_range"] == [0, 4] and layers["box"]["position"]["animation"][0]["t"] == [0, 2.0]
    assert layers["sun"]["asset"]["url"] == path_to_file_url(tmp_path / "art" / "sun.png")

    edit = context["edit"]
    assert edit["kind"] == "model" and edit["instruction"].startswith("replace the sun")
    assert edit["target_ids"] == ["box", "sun"]
    assert edit["target_resolution"] == [
        {"requested": "sun", "matched_by": "id", "ids": ["sun"]},
        {"requested": "the box", "matched_by": "name", "ids": ["box"]},
    ]
    assert edit["locked_layer_ids"] == ["bg", "pair", "title"]
    assert edit["ignored_particle_targets"] == [] and edit["particle_base"] is False
    rules = edit["editable"]
    assert rules["target_fields"] == list(edit_layers._EDITABLE_FIELDS)
    assert rules["text_target_fields"] == list(edit_layers._TEXT_FIELDS)
    assert rules["meta_fields"] == ["name"] and rules["locked_fields"] == ["id", "parent", "children", "type"]
    assert rules["time_bounds"] == [0, 4.0]

    [replacement] = edit["replacements"]
    moon_url = path_to_file_url(tmp_path / "art" / "moon.png")
    assert replacement["layer_id"] == "sun" and replacement["url"] == moon_url
    assert replacement["old_size"] == [100, 100] and replacement["new_size"] == [150, 120]
    assert replacement["result"]["width"] == 150 and replacement["result"]["height"] == 120
    assert replacement["result"]["anchor"] == {"a": False, "value": [75.0, 60.0, 0]}
    assert replacement["result"]["asset"]["url"] == moon_url
    assert (ctx / replacement["local_image_path"]).read_bytes() == (tmp_path / "art" / "moon.png").read_bytes()
    overrides = edit["meta_overrides"]
    assert overrides["requested"] == {"duration": 4} and overrides["retime_factor"] == 2.0
    assert overrides["before"]["duration"] == 2 and overrides["after"]["duration"] == 4.0
    assert overrides["canvas_from"] == "base"

    # One row per image (convert --context reads slot_url / local_image_path), the replacement included.
    rows = {row["slot_url"]: row for row in context["layers"]}
    assert set(rows) == {path_to_file_url(tmp_path / "art" / f"{n}.png") for n in ("bg", "sun", "title", "moon")}
    assert rows[moon_url]["replacement_for"] == ["sun"] and rows[moon_url]["target"] is True
    sun_row = rows[path_to_file_url(tmp_path / "art" / "sun.png")]
    assert sun_row["layer_ids"] == ["sun"] and sun_row["target"] is True
    assert rows[path_to_file_url(tmp_path / "art" / "bg.png")]["target"] is False
    for row in rows.values():
        assert (ctx / row["local_image_path"]).is_file() and (ctx / row["preview_image_path"]).is_file()


def test_prompt_files_equal_what_generate_sends(tmp_path, capsys):
    request = model_edit_request(tmp_path)
    ctx, _, _ = prepared(tmp_path, capsys, request)
    model = ScriptedModel(host_answer(read(ctx / "base_dsl.json")))
    generate(request, tmp_path, model)
    assert len(model.calls) == 1
    assert (ctx / "system_prompt.md").read_text(encoding="utf-8") == model.calls[0]["system"]
    assert (ctx / "user_message.md").read_text(encoding="utf-8") == model.calls[0]["user"]
    # The prompt embeds base' (what base_dsl.json holds) and lists the replacement.
    assert json.dumps(read(ctx / "base_dsl.json"), ensure_ascii=False, separators=(",", ":")) in model.calls[0]["user"]
    assert "sun → " + path_to_file_url(tmp_path / "art" / "moon.png") in model.calls[0]["user"]


@pytest.mark.parametrize("fields, pipeline, code_only", [
    ({"edit_instruction": "make the box faster"}, "edit_dsl", None),
    ({"canvas_size": [600, 800]}, "edit_layers", True),
    ({"edit_instruction": "make the box faster", "target_layers": ["box"]}, "edit_layers", False),
    ({"target_layers": ["box"]}, "edit_layers", True),
])
def test_which_edit_a_request_becomes(tmp_path, capsys, fields, pipeline, code_only):
    """Only an instruction (and a base) stays the whole-DSL edit, as before."""
    ctx, result, context = prepared(tmp_path, capsys, edit_request(tmp_path, **fields))
    assert result["pipeline"] == context["pipeline"] == pipeline
    if pipeline == "edit_dsl":
        assert result["code_only"] is False and "edit" not in context
        return
    assert result["code_only"] is code_only and context["edit"]["kind"] == ("code_only" if code_only else "model")
    assert (ctx / "system_prompt.md").exists() is (not code_only)
    assert (context["files"]["system_prompt"] is None) is code_only
    if "canvas_size" in fields:
        assert context["canvas"] == {"width": 600, "height": 800}
        assert context["edit"]["meta_overrides"]["canvas_from"] == "request"


def test_prepare_refuses_what_generate_refuses(tmp_path, capsys):
    for fields, text in (
        ({"edit_instruction": "x", "target_layers": ["ghost"]}, "is not in the base"),
        ({"target_layers": ["sun"], "replacement_assets": {"bg": "art/moon.png"}}, "replacement_assets keys"),
        ({"replacement_assets": {"sun": "art/moon.png"}}, "replacement_assets keys"),
        ({"edit_instruction": "x", "meta_overrides": {"duration": 3}}, "no target layers"),
    ):
        code, result = prepare(capsys, edit_request(tmp_path, **fields), tmp_path / "ctx")
        assert code == 1 and result["error_code"] == "INVALID_REQUEST" and text in result["error_message"], result
        assert not (tmp_path / "ctx" / "context.json").exists()


# --- check = generate ---------------------------------------------------------------------

def test_check_equals_generate_for_a_model_edit(tmp_path, capsys):
    """Replacement image + instruction + duration override; the answer also
    touches locked layers, the duration and adds a layer: all put back."""
    request = model_edit_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    base_prime = read(ctx / "base_dsl.json")
    answer = host_answer(base_prime)
    raw = write_json(tmp_path / "raw.json", answer)
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0 and result["pipeline"] == "edit_layers", result
    final = read(tmp_path / "final.json")

    model = ScriptedModel(answer)
    out = generate(request, tmp_path, model)
    assert len(model.calls) == 1 and out.pipeline.value == "edit_layers"
    assert final == out.dsl
    assert result["warnings"] == out.warnings

    # Every non-target layer is base' (retimed): the locked edits are gone.
    got, want = layers_by_id(final), layers_by_id(base_prime)
    assert set(got) == set(want)                                   # the added layer is dropped
    for layer_id in ("bg", "title"):
        assert got[layer_id] == want[layer_id]
    assert {k: v for k, v in got["pair"].items() if k != "children"} == \
        {k: v for k, v in want["pair"].items() if k != "children"}
    assert final["meta"] == {**base_prime["meta"], "name": "moonrise"}
    # The targets carry the answer; the replaced one follows the new image.
    assert got["box"]["position"] == answer["layers"][2]["children"][1]["position"]
    sun = got["sun"]
    assert sun["position"]["animation"][0]["t"] == [0, 3.0]
    assert sun["asset"]["url"] == path_to_file_url(tmp_path / "art" / "moon.png")
    assert (sun["width"], sun["height"]) == (150, 120) == (sun["asset"]["width"], sun["asset"]["height"])
    assert sun["anchor"]["value"] == [75.0, 60.0, 0]
    assert sun["name"].endswith("·replaced")
    assert context["edit"]["replacements"][0]["result"]["anchor"] == sun["anchor"]


def test_check_puts_back_a_redrawn_svg_target_like_generate(tmp_path, capsys):
    request = edit_request(tmp_path, edit_instruction="recolour the box", target_layers=["box"])
    ctx, _, _ = prepared(tmp_path, capsys, request)
    answer = read(ctx / "base_dsl.json")
    box = layers_by_id(answer)["box"]
    box["asset"]["svg"] = box["asset"]["svg"].replace("#e33", "#00f")
    raw = write_json(tmp_path / "raw.json", answer)
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result
    out = generate(request, tmp_path, ScriptedModel(answer))
    assert read(tmp_path / "final.json") == out.dsl and result["warnings"] == out.warnings
    assert [w["code"] for w in result["warnings"]] == ["svg_assets_restored"]
    svg = layers_by_id(out.dsl)["box"]["asset"]["svg"]
    assert "#e33" in svg and "#00f" not in svg


def test_code_only_edit_is_completed_by_check_without_input(tmp_path, capsys):
    # No instruction: replacement and duration only (a replaced layer is named in target_layers).
    request = edit_request(tmp_path, target_layers=["sun"], replacement_assets={"sun": "art/moon.png"},
                           meta_overrides={"duration": 3})
    ctx, result, context = prepared(tmp_path, capsys, request)
    assert result["code_only"] is True and context["code_only"] is True
    assert result["files"]["system_prompt"] is None and result["files"]["user_message"] is None
    assert not (ctx / "system_prompt.md").exists() and not (ctx / "user_message.md").exists()
    assert context["edit"]["target_ids"] == ["sun"] and context["edit"]["kind"] == "code_only"

    code, result = run_check(capsys, ctx, None, tmp_path / "final.json")
    assert code == 0 and result["pipeline"] == "edit_layers", result
    out = generate(request, tmp_path, NoModel())
    final = read(tmp_path / "final.json")
    assert final == out.dsl and result["warnings"] == out.warnings
    sun = layers_by_id(final)["sun"]
    assert (sun["width"], sun["height"], sun["anchor"]["value"]) == (150, 120, [75.0, 60.0, 0])
    assert final["meta"]["duration"] == 3.0 and layers_by_id(final)["bg"]["time_range"] == [0, 3.0]

    # --final changes nothing; an answer is refused (there is nothing to write).
    code, again = run_check(capsys, ctx, None, tmp_path / "again.json", "--final")
    assert code == 0 and read(tmp_path / "again.json") == final
    raw = write_json(tmp_path / "raw.json", final)
    code, refused = run_check(capsys, ctx, raw, tmp_path / "x.json")
    assert code == 1 and refused["error_code"] == "INVALID_REQUEST" and "without --input" in refused["error_message"]
    assert refused["model_feedback"] is None and not (tmp_path / "x.json").exists()


def test_a_model_edit_context_needs_input(tmp_path, capsys):
    ctx, _, _ = prepared(tmp_path, capsys, model_edit_request(tmp_path))
    code, result = run_check(capsys, ctx, None, tmp_path / "final.json")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"
    assert "--input is required" in result["error_message"] and "edit_layers" in result["error_message"]


def test_check_failures_carry_the_model_feedback_and_never_soften(tmp_path, capsys):
    """An edit retry resends the same prompt: the feedback is the error's
    own diagnostic; the last attempt raises like the others."""
    request = model_edit_request(tmp_path)
    ctx, _, _ = prepared(tmp_path, capsys, request)
    base_prime = read(ctx / "base_dsl.json")

    missing = host_answer(base_prime)
    missing["layers"][2]["children"].pop()                     # the box (a target) is gone
    forged = host_answer(base_prime)
    layers_by_id(forged)["bg"]["asset"]["url"] = "https://assets.example.test/other.png"  # locked: ignored
    late = host_answer(base_prime)
    layers_by_id(late)["box"]["time_range"] = [0, 6]
    cases = (
        (missing, "LLM 输出缺少目标图层 ['box']"),
        (late, "目标图层 box 的 time_range 终点 6 超出 [0,4.0]"),
    )
    for answer, feedback in cases:
        raw = write_json(tmp_path / "raw.json", answer)
        for extra in ((), ("--final",)):
            code, result = run_check(capsys, ctx, raw, tmp_path / "final.json", *extra)
            assert code == 1 and result["soft"] is False, result
            assert result["error_code"] == "MODEL_RESULT_INVALID" and result["model_feedback"] == feedback
            assert not (tmp_path / "final.json").exists()
        with pytest.raises(Exception) as caught:
            generate(request, tmp_path, ScriptedModel(answer), validation_retries=0)
        assert caught.value.model_feedback == feedback

    # A locked layer's image changed by the answer is simply put back (not an error).
    code, result = run_check(capsys, ctx, write_json(tmp_path / "raw.json", forged), tmp_path / "final.json")
    assert code == 0, result
    assert layers_by_id(read(tmp_path / "final.json"))["bg"] == layers_by_id(base_prime)["bg"]


def test_prepare_and_check_never_call_a_model(tmp_path, capsys, monkeypatch):
    from kiwibeat.llm import client

    def forbidden(*args, **kwargs):
        raise AssertionError("model client used")

    for name in ("__init__", "generate_dsl", "generate_text"):
        monkeypatch.setattr(client.LLMClient, name, forbidden)
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "sk-never-used-0123456789")
    monkeypatch.setenv("KIWIBEAT_MODEL", "m")
    ctx, _, _ = prepared(tmp_path, capsys, model_edit_request(tmp_path))
    raw = write_json(tmp_path / "raw.json", host_answer(read(ctx / "base_dsl.json")))
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result


def test_check_never_reads_the_replacement_image_again(tmp_path, capsys, monkeypatch):
    """The sizes measured by prepare are used (the context says them)."""
    ctx, _, _ = prepared(tmp_path, capsys, model_edit_request(tmp_path))

    def no_read(*args, **kwargs):
        raise AssertionError("replacement image read again")

    monkeypatch.setattr("kiwibeat.core.image_meta.fetch_image_size", no_read)
    raw = write_json(tmp_path / "raw.json", host_answer(read(ctx / "base_dsl.json")))
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result
    assert layers_by_id(read(tmp_path / "final.json"))["sun"]["width"] == 150
