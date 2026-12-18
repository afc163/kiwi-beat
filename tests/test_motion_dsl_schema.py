"""The published authoring schema must work offline on KiwiBeat inputs and outputs."""

import json
import re
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from kiwibeat import presets
from kiwibeat.cli import main
from kiwibeat.core.validators.animation_schema import validate_animation_schema
from kiwibeat.core.validators.text_blocks import normalize_text_blocks

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "site/public/schemas/motion-dsl.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA)


@pytest.fixture
def title():
    return json.loads((ROOT / "examples/motion-dsl/title.json").read_text(encoding="utf-8"))


def test_authoring_and_normalized_text(title):
    Draft202012Validator.check_schema(SCHEMA)
    VALIDATOR.validate(title)
    normalize_text_blocks(title)
    assert title["layers"][0]["text"]["content"] == "KiwiBeat"
    VALIDATOR.validate(title)
    title["layers"][0]["content"] = "Conflicting flat text"
    assert not VALIDATOR.is_valid(title)


def test_manual_examples_match_checked_output(tmp_path):
    src = ROOT / "examples/motion-dsl"
    ctx = str(tmp_path / "ctx")
    output = tmp_path / "checked.json"
    assert main(["prepare", "--request", str(src / "request.json"), "--out", ctx]) == 0
    assert main(["check", "--context", ctx, "--input", str(src / "title.json"), "--output", str(output)]) == 0
    checked = json.loads(output.read_text(encoding="utf-8"))
    VALIDATOR.validate(checked)

    manuals = ROOT / "site/content/manual"
    for directory in (path for path in manuals.iterdir() if path.is_dir()):
        page = directory / "motion-dsl.md"
        blocks = re.findall(r"```json\n(.*?)\n```", page.read_text(encoding="utf-8"), re.S)
        opacity, emission, example = map(json.loads, blocks)
        assert example == checked, page
        example["layers"][0]["opacity"] = opacity
        particle = presets.load_particle_preset("confetti").particle_effect["particle_layers"][0]
        particle["particle"]["emission"] = emission
        example["layers"].append(particle)
        VALIDATOR.validate(example)


def test_documented_repairs_and_time_errors(title, tmp_path, capsys):
    src = ROOT / "examples/motion-dsl"
    ctx = str(tmp_path / "ctx")
    draft = tmp_path / "draft.json"
    output = tmp_path / "checked.json"
    assert main(["prepare", "--request", str(src / "request.json"), "--out", ctx]) == 0

    def check():
        VALIDATOR.validate(title)
        draft.write_text(json.dumps(title), encoding="utf-8")
        return main(["check", "--context", ctx, "--input", str(draft), "--output", str(output)])

    second = title["layers"][0]["position"]["animation"][1]
    second["start"][1] = 175
    assert check() == 0
    checked = json.loads(output.read_text(encoding="utf-8"))
    VALIDATOR.validate(checked)
    transition = checked["layers"][0]["position"]["animation"][1]
    assert (transition["start"][1], transition["end"][1]) == (176, 175)
    assert transition["t"] == pytest.approx([1 - 1 / 30, 1])

    second["start"][1] = 176
    second["t"] = [1, 3]
    capsys.readouterr()
    assert check() == 1
    failure = json.loads(capsys.readouterr().out)
    assert failure["error_code"] == "MODEL_RESULT_INVALID"
    assert "position.animation[1].t" in failure["model_feedback"]


def test_group_images_and_opacity(title):
    group = title["layers"][0]
    normalize_text_blocks(title)
    del group["text"]
    group["type"] = "null"
    image = dict(group, id="photo", type="layer", parent=group["id"],
                 asset={"source": "user", "url": "file:///photo.png", "format": "", "prompt": ""})
    svg = dict(image, id="drawing", asset={"source": "llm_svg", "format": "svg", "prompt": "dot",
                                         "svg": "<svg xmlns='http://www.w3.org/2000/svg'/>"})
    group["children"] = [image, svg]
    image["opacity"] = {"a": True, "animation": [
        {"t": [0, 1], "start": [0], "end": [1], "easing": [0, 0, 1, 1]}
    ]}
    VALIDATOR.validate(title)
    validate_animation_schema(title)
    image["opacity"]["animation"][0]["start"] = 0
    assert not VALIDATOR.is_valid(title)
    image["opacity"]["animation"][0]["start"] = [0]
    image["asset"]["url"] = "photo.png"
    assert not VALIDATOR.is_valid(title)


@pytest.mark.parametrize("preset", presets.particle_preset_ids())
def test_particle_layers(title, preset):
    particles = presets.load_particle_preset(preset).particle_effect["particle_layers"]
    title["layers"].extend(particles)
    VALIDATOR.validate(title)
    del title["layers"][1:]
    title["layers"][0]["children"] = particles
    assert not VALIDATOR.is_valid(title)


@pytest.mark.parametrize("burst,valid", [
    ({"cycles": 1}, True), ({"cycles": 1, "interval": 0}, True),
    ({"interval": 1}, True), ({"cycles": 0, "interval": 0}, False),
    ({"cycles": 2}, False), ({"cycles": 2, "interval": 0.25}, True),
])
def test_burst_repetition(title, burst, valid):
    layer = presets.load_particle_preset("confetti").particle_effect["particle_layers"][0]
    layer["particle"]["emission"]["bursts"] = [dict(burst, time=0, count=2)]
    title["layers"].append(layer)
    assert VALIDATOR.is_valid(title) == valid


@pytest.mark.parametrize("path,value", [
    (("meta", "fps"), 0),
    (("meta", "loop"), 1),
    (("layers", 0, "type"), None),
    (("layers", 0, "position", "value"), [1, 2, 3]),
    (("layers", 0, "position", "animation", 0, "easing"), [-1, 0, 1, 1]),
    (("layers", 0, "scale", "value"), [1, 1]),
    (("layers", 0, "opacity", "value"), 2),
    (("layers", 0, "align"), "middle"),
    (("layers", 0, "asset"), {}),
])
def test_reject_invalid_fields(title, path, value):
    obj = title
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value
    assert not VALIDATOR.is_valid(title)


def test_only_position_has_spatial_tangents(title):
    layer = title["layers"][0]
    layer["position"]["animation"][0]["out"] = [0, 2, 0]
    VALIDATOR.validate(title)
    layer["rotation"] = deepcopy(layer["position"])
    assert not VALIDATOR.is_valid(title)
    del layer["rotation"]["animation"][0]["out"]
    VALIDATOR.validate(title)
    layer["anchor"] = layer["rotation"]
    assert not VALIDATOR.is_valid(title)
