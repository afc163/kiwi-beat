"""``kiwibeat prepare``: the context folder for text-only, with-layers and edit
requests, and the prompt files against what the pipelines send.

All inputs are built here (images drawn with Pillow in ``tmp_path``); no
network and no model endpoint.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from kiwibeat import cli
from kiwibeat import context as ctxfile
from kiwibeat.config import load_config
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.orchestrator import run as orchestrator_run
from kiwibeat.request import parse_request

# --- synthetic inputs (shared with test_cmd_check.py) ----------------------------------

TEXT_SPEC = {"id": "headline", "content": "Hello there", "bbox": [40, 300, 220, 40],
             "font_family": "sans-serif", "font_size": 28, "color": "#ffffff", "align": "center"}


def draw_images(folder: Path) -> dict:
    """An opaque background, light artwork on transparency, a coloured disc."""
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (300, 400), (30, 60, 140)).save(folder / "bg.png")
    title = Image.new("RGBA", (200, 80), (0, 0, 0, 0))
    ImageDraw.Draw(title).rectangle([20, 20, 180, 60], fill=(255, 255, 255, 255))
    title.save(folder / "title.png")
    sun = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    ImageDraw.Draw(sun).ellipse([10, 10, 90, 90], fill=(250, 200, 0, 255))
    sun.save(folder / "sun.png")
    return {name: folder / f"{name}.png" for name in ("bg", "title", "sun")}


def write_json(path: Path, value) -> Path:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def layers_request(tmp_path: Path, **extra) -> Path:
    draw_images(tmp_path / "art")
    request = {
        "text": "slide the title in and spin the sun",
        "layer_urls": ["art/bg.png", "art/title.png", "art/sun.png"],
        "layer_positions": [[0, 0, 300, 400], None, None],
        "layer_rotations": [0, 0, 15],
        "text_layers": [TEXT_SPEC],
        "canvas_size": [300, 400],
        "duration_hint": 2,
    }
    request.update(extra)
    return write_json(tmp_path / "layers.json", request)


def text_request(tmp_path: Path) -> Path:
    return write_json(tmp_path / "text.json", {"text": "a red square bounces", "canvas_size": [200, 200]})


STATIC = {"rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
          "opacity": {"a": False, "value": 1}}
RECT_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 40 40'><rect width='40' height='40' fill='#e33'/></svg>"


def image_layer(layer_id: str, url: str, width: int, height: int, position, anchor=(0, 0, 0), **props) -> dict:
    layer = {
        "id": layer_id, "name": layer_id, "type": "layer", "width": width, "height": height,
        "time_range": [0, 2], "description": {"self": layer_id, "composite": layer_id},
        "asset": {"url": url, "source": "user", "format": "png", "prompt": ""},
        "position": position, "anchor": {"a": False, "value": list(anchor)}, **copy.deepcopy(STATIC),
    }
    layer.update(props)
    return layer


def moving(start, end, t=(0, 0.6)) -> dict:
    return {"a": True, "animation": [{"t": list(t), "start": list(start), "end": list(end),
                                      "easing": [0.42, 0, 0.58, 1]}]}


def text_layer(spec: dict, z: float) -> dict:
    from kiwibeat.core.validators.text_layers import parse_text_layers

    [parsed] = parse_text_layers([spec])
    px, py = parsed["position"]
    return {
        "id": parsed["id"], "name": parsed["content"], "type": "text",
        "width": parsed["bbox"][2], "height": parsed["bbox"][3], "time_range": [0, 2],
        "description": {"self": parsed["content"], "composite": parsed["content"]},
        "content": parsed["content"], "font": parsed["font"], "size": parsed["size"],
        "color": parsed["color"], "align": parsed["align"], "letter_spacing": parsed["letter_spacing"],
        "position": {"a": False, "value": [px, py, z]}, "anchor": {"a": False, "value": [0, 0, 0]},
        **copy.deepcopy(STATIC),
    }


def layers_answer(urls) -> dict:
    """A good hand-written answer for ``layers_request``: the title slides in,
    the sun spins, nothing overlaps."""
    bg, title, sun = urls
    return {
        "meta": {"name": "sunrise", "duration": 2, "fps": 30, "width": 300, "height": 400, "loop": True},
        "layers": [
            image_layer("bg", bg, 300, 400, {"a": False, "value": [0, 0, 0]}),
            image_layer("title", title, 200, 80, moving([150, -60, 1], [150, 80, 1]), anchor=(100, 40, 0)),
            image_layer("sun", sun, 100, 100, {"a": False, "value": [150, 200, 2]}, anchor=(50, 50, 0),
                        rotation={"a": True, "animation": [{"t": [0, 2], "start": [0, 0, 0], "end": [0, 0, 360],
                                                            "easing": [0, 0, 1, 1]}]}),
            text_layer(TEXT_SPEC, 3),
        ],
    }


def text_answer() -> dict:
    return {
        "meta": {"name": "bounce", "duration": 1.5, "fps": 30, "width": 200, "height": 200, "loop": True},
        "layers": [{
            "id": "square", "name": "square", "type": "layer", "width": 40, "height": 40, "time_range": [0, 1.5],
            "description": {"self": "red square", "composite": "red square"},
            "asset": {"source": "llm_svg", "format": "svg", "svg": RECT_SVG, "prompt": "red square"},
            "position": moving([100, 40, 0], [100, 160, 0], t=(0, 0.75)),
            "anchor": {"a": False, "value": [20, 20, 0]}, **copy.deepcopy(STATIC),
        }],
    }


def edit_request(tmp_path: Path) -> Path:
    """An edit of a small base (inline) that holds one image and one drawn rect."""
    images = draw_images(tmp_path / "art")
    base = {
        "meta": {"name": "base", "duration": 2, "fps": 30, "width": 300, "height": 400, "loop": True},
        "layers": [
            image_layer("bg", path_to_file_url(images["bg"]), 300, 400, {"a": False, "value": [0, 0, 0]}),
            {
                "id": "box", "name": "box", "type": "layer", "width": 40, "height": 40, "time_range": [0, 2],
                "description": {"self": "box", "composite": "box"},
                "asset": {"source": "llm_svg", "format": "svg", "svg": RECT_SVG, "prompt": "box"},
                "position": moving([150, 100, 1], [150, 300, 1], t=(0, 1.0)),
                "anchor": {"a": False, "value": [20, 20, 0]}, **copy.deepcopy(STATIC),
            },
        ],
    }
    return write_json(tmp_path / "edit.json", {"edit_instruction": "make the box move slower", "base_dsl": base})


def prepare(capsys, request: Path, out: Path):
    code = cli.main(["prepare", "--request", str(request), "--out", str(out)])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return code, json.loads(lines[0])


class ScriptedModel:
    """Model stub for ``generate``: answers ``generate_dsl`` with the given
    DSLs in turn, fails every vision summary (as ``prepare`` has none)."""

    def __init__(self, *answers):
        self.answers = [copy.deepcopy(answer) for answer in answers]
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, **kwargs):
        self.calls.append({"system": system_prompt, "user": user_message, **kwargs})
        return self.answers.pop(0)

    def generate_text(self, *args, **kwargs):
        raise RuntimeError("no vision model in this test")


def generate(request: Path, tmp_path: Path, model: ScriptedModel, **config):
    """``generate`` (orchestrator.run) on a request file, with a scripted model."""
    cfg = load_config({"asset_dir": tmp_path / "generate-assets", "output_root": tmp_path / "generate-out",
                       **config})
    inp = parse_request(json.loads(request.read_text(encoding="utf-8")), base_dir=request.parent,
                        asset_store=None, allow_file_urls=True)
    return orchestrator_run(inp, cfg, llm=model)


# --- prepare: the folder ----------------------------------------------------------------

def test_prepare_with_layers_writes_the_context(tmp_path, capsys):
    out = tmp_path / "ctx"
    code, result = prepare(capsys, layers_request(tmp_path), out)
    assert code == 0, result
    assert set(result) == {"ok", "context", "pipeline", "code_only", "layers", "files"}
    assert result["pipeline"] == "with_layer_urls" and result["layers"] == 3 and result["code_only"] is False
    assert result["context"] == str(out.resolve() / "context.json")
    assert result["files"] == {"system_prompt": str(out.resolve() / "system_prompt.md"),
                               "user_message": str(out.resolve() / "user_message.md"), "base_dsl": None}
    context = json.loads((out / "context.json").read_text(encoding="utf-8"))
    assert context["version"] == 1 and context["pipeline"] == "with_layer_urls"
    assert context["canvas"] == {"width": 300, "height": 400}
    assert context["files"] == {"system_prompt": "system_prompt.md", "user_message": "user_message.md",
                                "base_dsl": None}
    urls = [path_to_file_url(tmp_path / "art" / f"{n}.png") for n in ("bg", "title", "sun")]
    assert context["request"]["layer_urls"] == urls
    assert context["layer_order"] == {"preserved": True, "reason": None, "warnings": []}
    assert [spec["id"] for spec in context["text_layers"]] == ["headline"]

    bg, title, sun = context["layers"]
    assert [row["slot_url"] for row in context["layers"]] == urls
    assert [row["index"] for row in context["layers"]] == [0, 1, 2]
    # Opaque image: the preview is the image itself.
    assert bg["local_image_path"] == bg["preview_image_path"] == "images/00.png" and "preview_note" not in bg
    assert (bg["width"], bg["height"], bg["start_bbox"], bg["source_z"]) == (300, 400, [0, 0, 300, 400], 0)
    # Light artwork on transparency: a dark backdrop, said so.
    assert title["preview_image_path"] == "previews/01.png" and title["preview_background"] == "#303030"
    assert "not part of the asset" in title["preview_note"]
    assert title["opaque_bbox"] == [20, 20, 161, 41] and title["start_bbox"] is None
    assert sun["rotation"] == 15.0 and sun["rotated_size"] == pytest.approx([122.47, 122.47])
    for row in context["layers"]:
        assert Image.open(out / row["local_image_path"]).size == (row["width"], row["height"])
        Image.open(out / row["preview_image_path"]).verify()
    assert (out / "images" / "01.png").read_bytes() == (tmp_path / "art" / "title.png").read_bytes()
    # check rebuilds the layer metas from here.
    assert [meta.url for meta in ctxfile.layer_metas(context)] == urls
    assert ctxfile.input_from_json(context["request"]).layer_positions[0] == (0, 0, 300, 400)


def test_prepare_text_only_and_edit(tmp_path, capsys):
    code, result = prepare(capsys, text_request(tmp_path), tmp_path / "t")
    assert code == 0 and result["pipeline"] == "text_only" and result["layers"] == 0
    context = json.loads((tmp_path / "t" / "context.json").read_text(encoding="utf-8"))
    assert context["layers"] == [] and context["canvas"] == {"width": 200, "height": 200}
    assert not (tmp_path / "t" / "images").exists()

    code, result = prepare(capsys, edit_request(tmp_path), tmp_path / "e")
    assert code == 0 and result["pipeline"] == "edit_dsl", result
    assert result["files"]["base_dsl"] == str((tmp_path / "e").resolve() / "base_dsl.json")
    context = json.loads((tmp_path / "e" / "context.json").read_text(encoding="utf-8"))
    assert context["files"]["base_dsl"] == "base_dsl.json"
    # The canvas is inherited from the base; the inline base lives in base_dsl.json.
    assert context["canvas"] == {"width": 300, "height": 400}
    assert context["request"]["canvas_size"] == [300, 400] and context["request"]["base_dsl"] is None
    base = json.loads((tmp_path / "e" / "base_dsl.json").read_text(encoding="utf-8"))
    assert [layer["id"] for layer in base["layers"]] == ["bg", "box"]
    [row] = context["layers"]   # the base's own image, copied for the preview page
    assert row["layer_ids"] == ["bg"] and row["local_image_path"] == "images/00.png"


def test_prepare_from_a_reference_image_without_the_splitter(tmp_path, capsys):
    draw_images(tmp_path / "art")
    request = write_json(tmp_path / "ref.json", {"text": "animate this", "ref_image_url": "art/title.png"})
    code, result = prepare(capsys, request, tmp_path / "ctx")
    assert code == 0 and result["pipeline"] == "from_ref_image", result
    context = json.loads((tmp_path / "ctx" / "context.json").read_text(encoding="utf-8"))
    ref = context["reference_image"]
    assert ref["local_image_path"] == "images/reference.png" and ref["preview_image_path"] == "previews/reference.png"
    model = ScriptedModel(text_answer())
    out = generate(request, tmp_path, model)
    assert model.calls[0]["image_url"] == ref["slot_url"]
    assert (tmp_path / "ctx" / "user_message.md").read_text(encoding="utf-8") == model.calls[0]["user"]
    # check runs it as text-only, like generate.
    raw = write_json(tmp_path / "raw.json", text_answer())
    code = cli.main(["check", "--context", str(tmp_path / "ctx"), "--input", str(raw),
                     "--output", str(tmp_path / "final.json"), "--no-bridge"])
    result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0 and result["pipeline"] == "from_ref_image", result
    assert json.loads((tmp_path / "final.json").read_text(encoding="utf-8")) == out.dsl


@pytest.mark.parametrize("request_data", [
    {"text": "t", "ref_image_url": "art/title.png", "use_ref_splitter": True},
    # Supported pipelines, refused for what generate refuses them for.
    {"edit_instruction": "x", "base_dsl": {"meta": {}, "layers": []}, "target_layers": ["a"]},
    {"text": "t", "layer_urls": ["art/bg.png"], "particle_effects": [{"id": "p"}]},
])
def test_prepare_refuses_pipelines_it_does_not_support(tmp_path, capsys, request_data):
    draw_images(tmp_path / "art")
    code, result = prepare(capsys, write_json(tmp_path / "r.json", request_data), tmp_path / "ctx")
    assert code == 1 and result["ok"] is False
    assert result["error_code"] in ("INVALID_REQUEST", "PARTICLE_SOURCE_UNSUPPORTED"), result
    if request_data.get("use_ref_splitter"):
        assert "kiwibeat generate" in result["error_message"]
    elif "target_layers" in request_data:
        assert "is not in the base" in result["error_message"]
    assert not (tmp_path / "ctx" / "context.json").exists()


def test_prepare_needs_no_model_configuration_and_never_calls_one(tmp_path, capsys, monkeypatch):
    from kiwibeat.llm import client

    def forbidden(*args, **kwargs):
        raise AssertionError("model client used")

    for name in ("__init__", "generate_dsl", "generate_text"):
        monkeypatch.setattr(client.LLMClient, name, forbidden)
    code, result = prepare(capsys, layers_request(tmp_path), tmp_path / "ctx")
    assert code == 0, result
    with pytest.raises(RuntimeError, match="never uses the model client"):
        ctxfile.NO_MODEL.generate_dsl("s", "u")


def test_prepare_replaces_its_own_output_and_refuses_foreign_folders(tmp_path, capsys):
    out = tmp_path / "ctx"
    assert prepare(capsys, layers_request(tmp_path), out)[0] == 0
    (out / "raw.json").write_text("{}", encoding="utf-8")       # the host agent's own file stays
    (out / "previews" / "stale.png").write_bytes(b"x")
    code, result = prepare(capsys, text_request(tmp_path), out)
    assert code == 0 and result["pipeline"] == "text_only"
    assert not (out / "images").exists() and not (out / "previews").exists()
    assert (out / "raw.json").read_text(encoding="utf-8") == "{}"

    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "notes.txt").write_text("mine", encoding="utf-8")
    code, result = prepare(capsys, text_request(tmp_path), foreign)
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and "did not write" in result["error_message"]
    assert sorted(p.name for p in foreign.iterdir()) == ["notes.txt"]

    # A context.json alone does not make a folder prepare's own: only the marker does.
    lookalike = tmp_path / "lookalike"
    (lookalike / "images").mkdir(parents=True)
    (lookalike / "context.json").write_text("{}", encoding="utf-8")
    (lookalike / "images" / "mine.png").write_bytes(b"x")
    code, result = prepare(capsys, text_request(tmp_path), lookalike)
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and "marker" in result["error_message"]
    assert (lookalike / "context.json").read_text(encoding="utf-8") == "{}"
    assert (lookalike / "images" / "mine.png").read_bytes() == b"x"


def test_prepare_bad_request_file_and_unreadable_layer(tmp_path, capsys):
    code, result = prepare(capsys, tmp_path / "missing.json", tmp_path / "ctx")
    assert code == 1 and result["error_code"] == "INVALID_REQUEST"
    assert set(result) == {"ok", "error_code", "error_stage", "retryable", "error_message"}
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n not really")
    request = write_json(tmp_path / "r.json", {"text": "t", "layer_urls": ["broken.png"]})
    code, result = prepare(capsys, request, tmp_path / "ctx")
    assert code == 1 and result["error_code"] in ("INVALID_REQUEST", "IMAGE_RESOURCE_FAILED"), result
    assert not (tmp_path / "ctx" / "context.json").exists()


# --- prepare: the prompt is the pipeline's ------------------------------------------------

@pytest.mark.parametrize("kind", ["text_only", "with_layer_urls", "edit_dsl"])
def test_prompt_files_equal_what_generate_sends(tmp_path, capsys, kind):
    request, answer = {
        "text_only": lambda: (text_request(tmp_path), text_answer()),
        "with_layer_urls": lambda: (layers_request(tmp_path), None),
        "edit_dsl": lambda: (edit_request(tmp_path), None),
    }[kind]()
    out = tmp_path / "ctx"
    code, result = prepare(capsys, request, out)
    assert code == 0 and result["pipeline"] == kind, result
    if kind == "with_layer_urls":
        answer = layers_answer(json.loads((out / "context.json").read_text(encoding="utf-8"))["request"]["layer_urls"])
    elif kind == "edit_dsl":
        answer = json.loads((out / "base_dsl.json").read_text(encoding="utf-8"))
    model = ScriptedModel(answer)
    generate(request, tmp_path, model)
    sent = model.calls[0]
    assert (out / "system_prompt.md").read_text(encoding="utf-8") == sent["system"]
    assert (out / "user_message.md").read_text(encoding="utf-8") == sent["user"]


def test_prompt_files_equal_the_registry_built_the_pipeline_way(tmp_path, capsys):
    """Against ``PromptRegistry.build`` called as ``WithLayerUrlsPipeline.run`` does
    when ``run()`` routes the request (auto-plan on: orchestrator.WITH_LAYER_URLS_AUTO_PLAN)."""
    from kiwibeat.core.types import PipelineName
    from kiwibeat.prompts.registry import PromptRegistry

    out = tmp_path / "ctx"
    assert prepare(capsys, layers_request(tmp_path), out)[0] == 0
    context = json.loads((out / "context.json").read_text(encoding="utf-8"))
    inp = ctxfile.input_from_json(context["request"])
    system, user = PromptRegistry(load_config()).build(
        PipelineName.WITH_LAYER_URLS, inp.text, layer_urls=list(inp.layer_urls),
        layer_metas=ctxfile.layer_metas(context), auto_plan=True, canvas_size=inp.canvas_size,
        duration_hint=inp.duration_hint, fps_hint=inp.fps_hint, preserve_source_order=False,
        preserve_layer_order=True, text_layers=inp.text_layers,
    )
    assert (out / "system_prompt.md").read_text(encoding="utf-8") == system
    assert (out / "user_message.md").read_text(encoding="utf-8") == user
    assert "rotated_size=[122.47, 122.47]" in user and "source_z=2 (只读)" in user
