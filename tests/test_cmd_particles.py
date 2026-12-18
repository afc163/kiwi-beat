"""``kiwibeat prepare`` / ``check`` / ``enrich`` on particle requests
(``with_particle_effects``) and the ``{"preset": "<id>"}`` request shortcut:
the context (normalized effects, the particle contract as data, the
particle sources), the prompt files against what ``generate`` sends, and
``check``'s result against ``generate``'s for the same answer (read-only
fields restored, an edit over its bounds: an error with the retry's feedback,
clamped with ``--final``; the layer-order fallback of the last attempt).

All inputs are built here (images drawn with Pillow, a throwaway preset
folder in ``tmp_path``); no network, no model endpoint, no design-bridge.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from kiwibeat import bridge, cli
from kiwibeat import context as ctxfile
from kiwibeat import presets
from kiwibeat.commands.enrich import enrich
from kiwibeat.config import load_config
from kiwibeat.core.errors import ValidationError
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.core.particle_contract import normalize_particle_effects
from kiwibeat.orchestrator import run as orchestrator_run
from kiwibeat.request import particle_effect_presets, particle_effect_sources

from .test_cmd_enrich import SummaryModel
from .test_cmd_prepare import STATIC, ScriptedModel, draw_images, generate, image_layer, moving, prepare, write_json


@pytest.fixture(autouse=True)
def no_bridge(monkeypatch):
    """No Node in these tests."""
    monkeypatch.setattr(bridge, "available", lambda: False)


PARTICLE_ID = "sparks_main"


def particle_layer(layer_id: str = PARTICLE_ID) -> dict:
    return {
        "id": layer_id, "name": "coin burst", "type": "particle", "width": 200, "height": 150,
        "description": {"self": "coins burst upward", "composite": "coins around the product"},
        "position": {"a": False, "value": [200, 200, 0.5]},
        "particle": {
            "shape": {"type": 2, "shape": "Cone", "radius": 0.1},
            "options": {"maxCount": 20, "startLifetime": [0, 2]},
            "emission": {"rateOverTime": [0, 5],
                         "bursts": [{"time": 0, "count": 10, "cycles": 1, "interval": 0}]},
        },
    }


def particle_effect(layer_id: str = PARTICLE_ID) -> dict:
    return {
        "motion_profile": {
            "behavior_summary": "coins burst up and out from a local centre and fade",
            "entry_side": "local_lower_center", "motion_direction": "upward_and_outward",
            "motion_scope": "local_upward_burst", "emission_pattern": "single_burst",
        },
        "particle_layers": [particle_layer(layer_id)],
    }


def draw_product(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle([10, 10, 90, 90], radius=12, fill=(40, 160, 90, 255))
    image.save(folder / "product.png")
    return folder / "product.png"


def particle_request(tmp_path: Path, effects=None, **extra) -> Path:
    draw_product(tmp_path / "art")
    request = {
        "text": "coins burst out around the product",
        "layer_urls": ["art/product.png"],
        "layer_positions": [[150, 150, 100, 100]],
        "canvas_size": [400, 400],
        "particle_effects": effects if effects is not None else [particle_effect()],
    }
    request.update(extra)
    return write_json(tmp_path / "particles.json", request)


def product_layer(url: str) -> dict:
    layer = image_layer("product", url, 100, 100, moving([200, 230, 1], [200, 200, 1], t=(0, 0.6)),
                        anchor=(50, 50, 0))
    layer["asset"]["format"] = ""
    layer["time_range"] = [0, 3]
    return layer


def answer(url: str, **particle_changes) -> dict:
    """A good answer: the product rises in, the burst grows a little."""
    particle = particle_layer()
    particle.update(width=300, height=225, position={"a": False, "value": [220, 180, 2]})
    particle["particle"]["options"] = {"maxCount": 40, "startLifetime": [0, 2]}
    particle["particle"]["emission"] = {"rateOverTime": [0, 8],
                                        "bursts": [{"time": 0.2, "count": 20, "cycles": 1, "interval": 0}]}
    for key, value in particle_changes.items():
        particle[key] = value
    return {
        "meta": {"name": "coins", "duration": 3, "fps": 30, "width": 400, "height": 400, "loop": True},
        "layers": [product_layer(url), particle],
    }


def run_check(capsys, ctx: Path, raw: Path, out: Path, *extra):
    code = cli.main(["check", "--context", str(ctx), "--input", str(raw), "--output", str(out), *extra])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return code, json.loads(lines[0])


def prepared(tmp_path: Path, capsys, request: Path, name: str = "ctx"):
    out = tmp_path / name
    code, result = prepare(capsys, request, out)
    assert code == 0, result
    return out, result, json.loads((out / "context.json").read_text(encoding="utf-8"))


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# --- prepare ------------------------------------------------------------------------------

def test_prepare_particle_request_writes_effects_contract_and_sources(tmp_path, capsys):
    request = particle_request(tmp_path)
    ctx, result, context = prepared(tmp_path, capsys, request)
    assert result["pipeline"] == context["pipeline"] == "with_particle_effects"
    assert result["code_only"] is False and result["layers"] == 1
    assert context["canvas"] == {"width": 400, "height": 400}
    assert context["particle_effects"] == normalize_particle_effects([particle_effect()])
    assert context["request_warnings"] == []
    assert context["layer_order"] == {"preserved": True, "reason": None, "warnings": []}
    [row] = context["layers"]
    assert row["slot_url"] == path_to_file_url(tmp_path / "art" / "product.png")
    assert (ctx / row["local_image_path"]).is_file() and row["start_bbox"] == [150, 150, 100, 100]

    contract = context["particle_contract"]
    assert contract["read_only"] == ["id", "type", "name", "description", "particle.shape"]
    assert contract["edit_factor"] == [0.125, 8] and "particle_edit_factor" in contract["clamped_on_final"]
    [bounds] = contract["layers"]
    assert bounds["id"] == PARTICLE_ID
    assert bounds["width"] == {"source": 200, "max": 1600.0} and bounds["height"] == {"source": 150, "max": 1600.0}
    assert bounds["position"]["x"] == [-1600.0, 3200.0] and bounds["position"]["y"] == [-1600.0, 3200.0]
    assert bounds["particle.options.maxCount"]["range"] == [3, 160]
    assert bounds["particle.options.startLifetime"] == {"source": [0, 2], "tag": 0, "ranges": [[0.25, 16]]}
    assert bounds["particle.emission.rateOverTime"]["ranges"] == [[0.625, 40]]
    assert bounds["particle.emission.bursts"][0]["count"] == [2, 80]

    # An inline effect: no preset, convert needs --particle-source for it.
    assert context["particle_effect_sources"] == [{"preset": None, "layer_ids": [PARTICLE_ID]}]
    assert context["particle_sources"] == []
    assert ctxfile.particle_sources(context, ctx) == []


def test_prompt_files_equal_what_generate_sends(tmp_path, capsys):
    request = particle_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    model = ScriptedModel(answer(context["layers"][0]["slot_url"]))
    generate(request, tmp_path, model)
    assert len(model.calls) == 1
    assert (ctx / "system_prompt.md").read_text(encoding="utf-8") == model.calls[0]["system"]
    assert (ctx / "user_message.md").read_text(encoding="utf-8") == model.calls[0]["user"]
    assert PARTICLE_ID in model.calls[0]["user"]


def test_prepare_refuses_what_generate_refuses(tmp_path, capsys):
    bad = particle_effect()
    bad["particle_layers"][0]["particle"]["emission"]["rateOverTime"] = [5, [1, 2]]   # an unknown GE tag
    for request, code in (
        (particle_request(tmp_path, effects=[bad]), "INVALID_REQUEST"),
        (particle_request(tmp_path, output_formats=["lottie"]), "INVALID_REQUEST"),
    ):
        result_code, result = prepare(capsys, request, tmp_path / "ctx")
        assert result_code == 1 and result["error_code"] in (code, "PARTICLE_SOURCE_UNSUPPORTED"), result
        assert not (tmp_path / "ctx" / "context.json").exists()


# --- check = generate ---------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["edits", "read_only_changed"])
def test_check_equals_generate_for_the_same_answer(tmp_path, capsys, kind):
    request = particle_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    url = context["layers"][0]["slot_url"]
    model_answer = answer(url)
    if kind == "read_only_changed":
        particle = model_answer["layers"][1]
        particle["name"] = "renamed by the model"
        particle["particle"]["shape"] = {"type": 99, "shape": "forged"}
        particle["time_range"] = [0, 3]                     # not a Particle Layer key: dropped
    raw = write_json(tmp_path / "raw.json", model_answer)
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0 and result["pipeline"] == "with_particle_effects", result
    final = read(tmp_path / "final.json")

    out = generate(request, tmp_path, ScriptedModel(model_answer))
    assert final == out.dsl and result["warnings"] == out.warnings
    particle = next(layer for layer in final["layers"] if layer["type"] == "particle")
    source = particle_layer()
    # Read-only fields come back from the request; the writable ones keep the answer's values.
    assert (particle["name"], particle["description"], particle["particle"]["shape"]) == (
        source["name"], source["description"], source["particle"]["shape"])
    assert "time_range" not in particle
    assert particle["particle"]["emission"]["rateOverTime"] == [0, 8] and particle["width"] == 300


def test_an_edit_over_its_bounds_fails_with_the_retry_feedback_and_is_clamped_with_final(tmp_path, capsys):
    request = particle_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    url = context["layers"][0]["slot_url"]
    over = answer(url)
    over["layers"][1]["particle"]["emission"]["rateOverTime"] = [0, 50]   # x10 > x8
    raw = write_json(tmp_path / "raw.json", over)

    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 1 and result["soft"] is True, result
    assert result["error_code"] == "PARTICLE_CONTRACT_VIOLATION"
    assert not (tmp_path / "final.json").exists()
    # model_feedback is exactly what generate's retry appends to the user message.
    retrying = ScriptedModel(over, answer(url))
    generate(request, tmp_path, retrying, validation_retries=1)
    first, second = retrying.calls[0]["user"], retrying.calls[1]["user"]
    assert second.startswith(first) and second[len(first):].strip() == result["model_feedback"]
    assert "particle_edit_factor" in result["model_feedback"] and "上次生成未通过校验" in result["model_feedback"]

    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json", "--final")
    assert code == 0, result
    out = generate(request, tmp_path, ScriptedModel(over), validation_retries=0)
    final = read(tmp_path / "final.json")
    assert final == out.dsl and result["warnings"] == out.warnings
    assert final["layers"][1]["particle"]["emission"]["rateOverTime"] == [0, 40]
    assert "particle_edit_clamped" in [item["code"] for item in result["warnings"]]


def test_a_structural_particle_error_is_never_softened(tmp_path, capsys):
    request = particle_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    zero = answer(context["layers"][0]["slot_url"])
    zero["layers"][1]["particle"]["emission"]["bursts"] = []              # the burst count changed
    raw = write_json(tmp_path / "raw.json", zero)
    for extra in ((), ("--final",)):
        code, result = run_check(capsys, ctx, raw, tmp_path / "final.json", *extra)
        assert code == 1 and result["soft"] is False and result["error_code"] == "PARTICLE_CONTRACT_VIOLATION"
    with pytest.raises(ValidationError) as caught:
        generate(request, tmp_path, ScriptedModel(zero), validation_retries=0)
    assert str(caught.value) == result["error_message"]


def test_the_layer_order_fallback_of_the_last_attempt(tmp_path, capsys):
    """Three images; the answer groups the background with the sun and leaves the
    title (between them in the request order) outside: the order cannot be
    kept. Without --final that is a soft error; with --final the answer is
    returned without the order, as generate's last attempt does."""
    images = draw_images(tmp_path / "art")
    request = write_json(tmp_path / "order.json", {
        "text": "the sun spins while coins burst",
        "layer_urls": ["art/bg.png", "art/title.png", "art/sun.png"],
        "layer_positions": [[0, 0, 300, 400], [50, 40, 200, 80], [100, 150, 100, 100]],
        "canvas_size": [300, 400],
        "particle_effects": [particle_effect()],
    })
    ctx, _, context = prepared(tmp_path, capsys, request)
    bg_url, title_url, sun_url = context["request"]["layer_urls"]
    assert [path_to_file_url(images[n]) for n in ("bg", "title", "sun")] == [bg_url, title_url, sun_url]

    def image(layer_id, url, w, h, x, y, z):
        layer = image_layer(layer_id, url, w, h, {"a": False, "value": [x, y, z]})
        layer["asset"]["format"] = ""
        return layer

    bg = image("bg", bg_url, 300, 400, 0, 0, 0)
    sun = image("sun", sun_url, 100, 100, 100, 150, 2)
    sun["rotation"] = {"a": True, "animation": [{"t": [0, 2], "start": [0, 0, 0], "end": [0, 0, 90],
                                                 "easing": [0, 0, 1, 1]}]}
    group = {
        "id": "pair", "name": "pair", "type": "null", "width": 300, "height": 400, "time_range": [0, 2],
        "description": {"self": "pair", "composite": "pair"},
        "position": {"a": False, "value": [0, 0, 0]}, "anchor": {"a": False, "value": [0, 0, 0]},
        **copy.deepcopy(STATIC),
        "opacity": {"a": True, "animation": [{"t": [0, 0.5], "start": 0, "end": 1, "easing": [0, 0, 1, 1]}]},
        "children": [dict(bg, parent="pair"), dict(sun, parent="pair")],
    }
    particle = particle_layer()
    particle["position"] = {"a": False, "value": [150, 200, 5]}
    broken = {"meta": {"name": "order", "duration": 2, "fps": 30, "width": 300, "height": 400, "loop": True},
              "layers": [group, image("title", title_url, 200, 80, 50, 40, 1), particle]}
    raw = write_json(tmp_path / "raw.json", broken)

    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 1 and result["soft"] is True, result
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json", "--final")
    assert code == 0, result
    assert "layer_order_unresolved" in [item["code"] for item in result["warnings"]]
    out = generate(request, tmp_path, ScriptedModel(broken), validation_retries=0)
    assert read(tmp_path / "final.json") == out.dsl and result["warnings"] == out.warnings


def test_prepare_and_check_never_call_a_model(tmp_path, capsys, monkeypatch):
    from kiwibeat.llm import client

    def forbidden(*args, **kwargs):
        raise AssertionError("model client used")

    for name in ("__init__", "generate_dsl", "generate_text"):
        monkeypatch.setattr(client.LLMClient, name, forbidden)
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "sk-never-used-0123456789")
    monkeypatch.setenv("KIWIBEAT_MODEL", "m")
    ctx, _, context = prepared(tmp_path, capsys, particle_request(tmp_path))
    raw = write_json(tmp_path / "raw.json", answer(context["layers"][0]["slot_url"]))
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result


# --- enrich -------------------------------------------------------------------------------

def test_enrich_on_a_particle_context_gives_generate_s_message(tmp_path, capsys):
    request = particle_request(tmp_path)
    ctx, _, context = prepared(tmp_path, capsys, request)
    before = (ctx / "user_message.md").read_text(encoding="utf-8")
    result = enrich(ctx, llm=SummaryModel(), config=load_config())
    assert result["pipeline"] == "with_particle_effects" and result["summaries"] == 1 and result["failed"] == []
    message = (ctx / "user_message.md").read_text(encoding="utf-8")
    assert message != before and "summary='" in message

    generating = SummaryModel(answer(context["layers"][0]["slot_url"]))
    generate(request, tmp_path, generating)
    assert message == generating.calls[0]["user"]
    assert (ctx / "system_prompt.md").read_text(encoding="utf-8") == generating.calls[0]["system"]
    raw = write_json(tmp_path / "raw.json", answer(context["layers"][0]["slot_url"]))
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result


# --- presets ------------------------------------------------------------------------------

PRESET_LAYER = "kb_sparkles_main"


@pytest.fixture
def preset_folder(tmp_path, monkeypatch):
    """A throwaway built-in preset ``sparkles`` (``kiwibeat.presets.PARTICLES_DIR`` points here)."""
    root = tmp_path / "presets"
    folder = root / "sparkles"
    folder.mkdir(parents=True)
    (folder / "source.ge.json").write_text("{}", encoding="utf-8")
    write_json(folder / "preset.json", {
        "id": "sparkles", "title": "Sparkles", "description": "small sparks", "use_cases": ["test"],
        "default_size": [400, 400], "authoring_bounds": [100, 100, 200, 150], "scaling_note": "",
        "ge_source": "source.ge.json", "ge_version": "3.6",
        "bindings": {PRESET_LAYER: "item_1"},
        "particle_effect": particle_effect(PRESET_LAYER),
    })
    monkeypatch.setattr(presets, "PARTICLES_DIR", root)
    return folder


def test_a_preset_item_expands_to_its_effect_and_is_named_in_the_sources(tmp_path, capsys, preset_folder):
    request = particle_request(tmp_path, effects=[{"preset": "sparkles"}, particle_effect()])
    ctx, _, context = prepared(tmp_path, capsys, request)
    assert context["particle_effects"] == normalize_particle_effects([particle_effect(PRESET_LAYER),
                                                                      particle_effect()])
    assert context["particle_effect_sources"] == [{"preset": "sparkles", "layer_ids": [PRESET_LAYER]},
                                                  {"preset": None, "layer_ids": [PARTICLE_ID]}]
    assert context["particle_sources"] == [{"preset": "sparkles", "layer_ids": [PRESET_LAYER]}]
    # convert's reader takes it (and finds the preset's scene and bindings).
    [source] = ctxfile.particle_sources(context, ctx)
    assert source.bindings == {PRESET_LAYER: "item_1"} and source.ge_source == (preset_folder / "source.ge.json")

    data = json.loads(request.read_text(encoding="utf-8"))
    assert particle_effect_presets(data) == ["sparkles", None]
    assert particle_effect_sources(context["particle_effects"], ["sparkles", None]) == \
        context["particle_effect_sources"]


def test_unknown_or_malformed_preset_items_are_refused(tmp_path, capsys, preset_folder):
    for effects, text in (
        ([{"preset": "nope"}], "unknown particle preset 'nope'; built-in presets: sparkles"),
        ([{"preset": "sparkles", "particle_layers": []}], "takes no other keys"),
        ([{"preset": 3}], "preset must be a non-empty string"),
    ):
        code, result = prepare(capsys, particle_request(tmp_path, effects=effects), tmp_path / "ctx")
        assert code == 1 and result["error_code"] == "INVALID_REQUEST" and text in result["error_message"], result


def test_no_presets_names_none(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(presets, "PARTICLES_DIR", tmp_path / "empty")
    code, result = prepare(capsys, particle_request(tmp_path, effects=[{"preset": "confetti"}]), tmp_path / "ctx")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"
    assert "built-in presets: none" in result["error_message"]


def test_generate_context_names_the_presets_too(tmp_path, capsys, monkeypatch, preset_folder):
    request = particle_request(tmp_path, effects=[{"preset": "sparkles"}])
    url = path_to_file_url(tmp_path / "art" / "product.png")
    model_answer = answer(url)
    model_answer["layers"][1]["id"] = PRESET_LAYER
    model = ScriptedModel(model_answer)
    monkeypatch.setattr(cli, "run", lambda inp, cfg, debug=False: orchestrator_run(inp, cfg, llm=model))
    out = tmp_path / "out"
    code = cli.main(["generate", "--request", str(request), "--out", str(out), "--no-bridge"])
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and result["pipeline"] == "with_particle_effects", result
    context = read(out / "context.json")
    assert context["written_by"] == "generate"
    assert context["particle_sources"] == [{"preset": "sparkles", "layer_ids": [PRESET_LAYER]}]
    assert context["particle_effect_sources"] == [{"preset": "sparkles", "layer_ids": [PRESET_LAYER]}]
    [source] = ctxfile.particle_sources(context, out)
    assert source.bindings == {PRESET_LAYER: "item_1"}
    # Any other request keeps generate's context as it was.
    from types import SimpleNamespace
    from kiwibeat.core.types import PipelineName
    assert cli._particle_context({}, None, SimpleNamespace(pipeline=PipelineName.WITH_LAYER_URLS)) is None


def test_a_real_built_in_preset_through_prepare_and_check(tmp_path, capsys):
    """The first shipped preset: expanded, named in particle_sources (and read
    back by convert's reader), and an answer that keeps its layers checks
    to generate's result."""
    ids = presets.particle_preset_ids()
    if not ids:
        pytest.skip("no built-in particle presets in this checkout")
    preset = presets.load_particle_preset(ids[0])
    request = particle_request(tmp_path, effects=[{"preset": preset.id}])
    ctx, _, context = prepared(tmp_path, capsys, request)
    canvas = (context["canvas"]["width"], context["canvas"]["height"])   # the preset follows the request canvas
    assert context["particle_effects"] == normalize_particle_effects([preset.particle_effect_for_canvas(*canvas)])
    assert context["particle_sources"] == [{"preset": preset.id, "layer_ids": list(preset.layer_ids)}]
    [source] = ctxfile.particle_sources(context, ctx)
    assert source.bindings == preset.bindings

    model_answer = answer(context["layers"][0]["slot_url"])
    model_answer["layers"][1:] = copy.deepcopy(context["particle_effects"][0]["particle_layers"])
    raw = write_json(tmp_path / "raw.json", model_answer)
    code, result = run_check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result
    out = generate(request, tmp_path, ScriptedModel(model_answer))
    assert read(tmp_path / "final.json") == out.dsl and result["warnings"] == out.warnings


def test_a_preset_item_is_scaled_to_the_request_canvas(tmp_path):
    """A built-in preset named in a request follows the request's canvas_size; without one it is unchanged."""
    from kiwibeat.presets import load_particle_preset, particle_preset_ids
    from kiwibeat.request import parse_request

    preset_id = particle_preset_ids()[0]
    preset = load_particle_preset(preset_id)
    width, height = preset.default_size
    base = {"text": "sample", "particle_effects": [{"preset": preset_id}]}
    same = parse_request(dict(base), base_dir=tmp_path, asset_store=None)
    half = parse_request(dict(base, canvas_size=[width // 2, height // 2]), base_dir=tmp_path, asset_store=None)
    sizes = lambda inp: [(layer["width"], layer["height"]) for layer in inp.particle_effects[0]["particle_layers"]]
    assert sizes(same) == [(layer["width"], layer["height"]) for layer in preset.particle_effect["particle_layers"]]
    assert sizes(half) == [(w / 2, h / 2) for w, h in sizes(same)]


def test_an_edit_of_a_result_with_preset_particles_records_their_sources(tmp_path, capsys):
    """Editing a DSL that carries a built-in preset's Particle Layers: the edit context names the
    preset again (convert reads it), and a Particle Layer of no preset is listed separately."""
    import json as _json
    from kiwibeat import cli
    from kiwibeat.presets import load_particle_preset, particle_preset_ids

    preset = load_particle_preset(particle_preset_ids()[0])
    static = {"rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
              "anchor": {"a": False, "value": [0, 0, 0]}, "opacity": {"a": False, "value": 1}}
    own = _json.loads(_json.dumps(preset.particle_effect["particle_layers"][0]))
    own["id"] = "my_own_particles"
    base = {
        "meta": {"name": "base", "duration": 3, "fps": 30, "width": 750, "height": 1000, "loop": True},
        "layers": [
            {"id": "title", "name": "title", "type": "text", "parent": None, "width": 300, "height": 60,
             "description": {"self": "title", "composite": "title"}, "time_range": [0, 3],
             "text": {"content": "Sample", "font": "Arial", "size": 40, "color": "#222222", "align": "center"},
             "position": {"a": True, "animation": [
                 {"t": [0, 1], "start": [375, 300, 1], "end": [375, 260, 1], "easing": [0.42, 0, 0.58, 1]}]},
             **static},
            *preset.particle_effect["particle_layers"], own,
        ],
    }
    (tmp_path / "base.json").write_text(_json.dumps(base), encoding="utf-8")
    for name, request in (
        ("whole", {"edit_instruction": "make the title rise sooner", "base_dsl": "base.json"}),
        ("targeted", {"base_dsl": "base.json", "target_layers": ["title"], "meta_overrides": {"duration": 4}}),
    ):
        (tmp_path / f"{name}.json").write_text(_json.dumps(request), encoding="utf-8")
        code = cli.main(["prepare", "--request", str(tmp_path / f"{name}.json"), "--out", str(tmp_path / name)])
        result = _json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert code == 0, result
        context = _json.loads((tmp_path / name / "context.json").read_text(encoding="utf-8"))
        assert context["particle_sources"] == [{"preset": preset.id, "layer_ids": list(preset.layer_ids)}]
        assert context["particle_layers_without_source"] == ["my_own_particles"]
