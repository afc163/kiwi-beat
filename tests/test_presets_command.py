"""``kiwibeat presets``: list, show, request and export (with their guards)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from kiwibeat import cli, presets
from kiwibeat.commands import presets as presets_command
from kiwibeat.core.particle_contract import MAX_PARTICLE_EFFECTS
from kiwibeat.core.types import PipelineName
from kiwibeat.request import parse_request
from kiwibeat.router import Router

EXPECTED = ["ambient_dust", "bubbles", "confetti", "fire_embers", "golden_rain", "neon_pixels", "petal_breeze",
            "snow_drift", "sparkle_burst"]
# A request carries at most MAX_PARTICLE_EFFECTS effects: every run of that many presets, in order.
FULL_REQUESTS = [EXPECTED[start:start + MAX_PARTICLE_EFFECTS]
                 for start in range(len(EXPECTED) - MAX_PARTICLE_EFFECTS + 1)]


def _run(capsys, *argv):
    code = cli.main(["presets", *argv])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _invalid(code, result, text):
    assert code == 1 and result["ok"] is False, result
    assert result["error_code"] == "INVALID_REQUEST" and text in result["error_message"], result


def test_presets_is_a_subcommand(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["presets", "--help"])
    assert caught.value.code == 0
    with pytest.raises(SystemExit) as caught:   # an action is required: a usage error
        cli.main(["presets"])
    assert caught.value.code == 2


# ------------------------------------------------------------------ list / show


def test_list(capsys):
    code, result = _run(capsys, "list")
    assert code == 0 and result["ok"] is True
    assert [row["id"] for row in result["presets"]] == EXPECTED
    for row in result["presets"]:
        assert set(row) == {"id", "title", "use_cases", "default_size", "motion_profile", "layer_ids"}
        preset = presets.load_particle_preset(row["id"])
        assert row["title"] == preset.title and row["use_cases"] == list(preset.use_cases)
        assert row["default_size"] == [750, 1000] and row["layer_ids"] == list(preset.layer_ids)
        assert row["motion_profile"] == preset.particle_effect["motion_profile"]["behavior_summary"]


def test_list_with_no_presets(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(presets, "PARTICLES_DIR", tmp_path / "none")
    assert _run(capsys, "list") == (0, {"ok": True, "presets": []})


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_show(capsys, preset_id):
    code, result = _run(capsys, "show", preset_id)
    assert code == 0 and result["ok"] is True
    shown = result["preset"]
    preset = presets.load_particle_preset(preset_id)
    data = json.loads((preset.folder / "preset.json").read_text(encoding="utf-8"))
    assert set(shown) == set(data) | {"folder", "layer_ids", "textures"}
    assert {key: shown[key] for key in data if key != "ge_source"} == {key: data[key] for key in data if key != "ge_source"}
    assert shown["particle_effect"] == preset.particle_effect
    assert Path(shown["ge_source"]).is_absolute() and Path(shown["ge_source"]) == preset.ge_source_path
    assert Path(shown["folder"]) == preset.folder and shown["layer_ids"] == list(preset.layer_ids)
    assert shown["textures"] and all(Path(path).is_absolute() and Path(path).is_file() for path in shown["textures"])


def test_show_unknown_preset(capsys):
    _invalid(*_run(capsys, "show", "nope"), "unknown particle preset 'nope'")
    _invalid(*_run(capsys, "show", "../bubbles"), "invalid particle preset id")


# ------------------------------------------------------------------ request


def test_request_on_the_default_canvas(capsys, tmp_path):
    out = tmp_path / "request.json"
    code, result = _run(capsys, "request", "confetti", "--out", str(out))
    assert code == 0 and result["ok"] is True
    assert result["request"] == str(out.resolve()) and result["presets"] == ["confetti"]
    assert result["canvas_size"] == [750, 1000]
    assert result["particle_layer_ids"] == list(presets.load_particle_preset("confetti").layer_ids)
    assert any("layer_urls" in note for note in result["notes"]) and any('"text"' in note for note in result["notes"])
    request = json.loads(out.read_text(encoding="utf-8"))
    assert request == {"canvas_size": [750, 1000], "layer_urls": [],
                       "particle_effects": [presets.load_particle_preset("confetti").particle_effect]}


def test_request_with_text_canvas_and_two_presets(capsys, tmp_path):
    out = tmp_path / "request.json"
    code, result = _run(capsys, "request", "golden_rain", "sparkle_burst", "--out", str(out),
                        "--text", "  Lucky draw  ", "--canvas", "375", "667")
    assert code == 0 and result["canvas_size"] == [375, 667]
    request = json.loads(out.read_text(encoding="utf-8"))
    assert request["text"] == "Lucky draw" and request["canvas_size"] == [375, 667]
    assert request["particle_effects"] == [presets.load_particle_preset(preset_id).particle_effect_for_canvas(375, 667)
                                           for preset_id in ("golden_rain", "sparkle_burst")]
    assert sum("scaled to cover" in note for note in result["notes"]) == 1
    assert sum("scaled to fit" in note for note in result["notes"]) == 1
    assert result["particle_layer_ids"] == [*presets.load_particle_preset("golden_rain").layer_ids,
                                            *presets.load_particle_preset("sparkle_burst").layer_ids]


@pytest.mark.parametrize("chosen", FULL_REQUESTS)
def test_a_filled_in_request_routes_to_the_particle_pipeline(capsys, tmp_path, chosen):
    out = tmp_path / "request.json"
    assert _run(capsys, "request", *chosen, "--out", str(out), "--text", "celebrate")[0] == 0
    Image.new("RGBA", (60, 40), (30, 120, 220, 255)).save(tmp_path / "card.png")
    data = json.loads(out.read_text(encoding="utf-8"))
    data["layer_urls"] = ["card.png"]
    inp = parse_request(data, base_dir=tmp_path, asset_store=None)
    assert Router.route(inp) == PipelineName.WITH_PARTICLE_EFFECTS
    assert len(inp.particle_effects) == len(chosen) == MAX_PARTICLE_EFFECTS


def test_request_refuses_to_overwrite_without_force(capsys, tmp_path):
    out = tmp_path / "request.json"
    out.write_text("keep me", encoding="utf-8")
    _invalid(*_run(capsys, "request", "bubbles", "--out", str(out)), "pass --force")
    assert out.read_text(encoding="utf-8") == "keep me"
    code, result = _run(capsys, "request", "bubbles", "--out", str(out), "--force")
    assert code == 0 and json.loads(out.read_text(encoding="utf-8"))["particle_effects"][0]["particle_layers"]


@pytest.mark.parametrize("argv, text", [
    (["bubbles", "bubbles"], "each preset may be named once"),
    (EXPECTED, "at most 8 particle effects, got 9 presets"),
    (["nope"], "unknown particle preset 'nope'"),
    (["bubbles", "--canvas", "0", "100"], "--canvas must be two positive numbers"),
    (["bubbles", "--canvas", "-5", "100"], "--canvas must be two positive numbers"),
])
def test_request_bad_usage(capsys, tmp_path, argv, text):
    out = tmp_path / "request.json"
    _invalid(*_run(capsys, "request", *argv, "--out", str(out)), text)
    assert not out.exists()


def test_request_out_must_be_a_file_in_an_existing_folder(capsys, tmp_path):
    _invalid(*_run(capsys, "request", "bubbles", "--out", str(tmp_path)), "is a folder")
    _invalid(*_run(capsys, "request", "bubbles", "--out", str(tmp_path / "missing" / "r.json")), "does not exist")
    assert not (tmp_path / "missing").exists()


# ------------------------------------------------------------------ export


def _files(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_export_copies_the_preset_folder(capsys, tmp_path, preset_id):
    out = tmp_path / "mine"
    code, result = _run(capsys, "export", preset_id, "--out", str(out))
    assert code == 0 and result["ok"] is True and result["preset"] == preset_id
    assert result["folder"] == str(out.resolve())
    source = presets.PARTICLES_DIR / preset_id
    expected = sorted(name for name in _files(source) if "__pycache__" not in name)
    assert result["files"] == expected
    assert _files(out) == sorted([*expected, presets_command.MARKER_FILE])
    for name in expected:
        assert (out / name).read_bytes() == (source / name).read_bytes()


def test_export_into_an_empty_folder_and_again_into_its_own(capsys, tmp_path):
    out = tmp_path / "mine"
    out.mkdir()
    assert _run(capsys, "export", "bubbles", "--out", str(out))[0] == 0
    (out / "preset.json").write_text("edited", encoding="utf-8")
    (out / "textures" / "bubble.png").write_bytes(b"edited")
    (out / "my_notes.txt").write_text("keep", encoding="utf-8")
    code, result = _run(capsys, "export", "bubbles", "--out", str(out))
    assert code == 0, result
    source = presets.PARTICLES_DIR / "bubbles"
    assert (out / "preset.json").read_bytes() == (source / "preset.json").read_bytes()
    assert (out / "textures" / "bubble.png").read_bytes() == (source / "textures" / "bubble.png").read_bytes()
    assert (out / "my_notes.txt").read_text(encoding="utf-8") == "keep"


def test_export_refuses_a_folder_it_did_not_write(capsys, tmp_path):
    out = tmp_path / "theirs"
    out.mkdir()
    (out / "important.txt").write_text("data", encoding="utf-8")
    _invalid(*_run(capsys, "export", "confetti", "--out", str(out)), "did not write")
    assert _files(out) == ["important.txt"]


def test_export_refuses_a_file_and_odd_entries_in_a_marked_folder(capsys, tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("x", encoding="utf-8")
    _invalid(*_run(capsys, "export", "confetti", "--out", str(target)), "is not a folder")
    out = tmp_path / "mine"
    assert _run(capsys, "export", "confetti", "--out", str(out))[0] == 0
    for path in sorted((out / "textures").iterdir()):
        path.unlink()
    (out / "textures").rmdir()
    (out / "textures").write_text("not a folder", encoding="utf-8")
    _invalid(*_run(capsys, "export", "confetti", "--out", str(out)), "textures is not a folder")
    (out / "textures").unlink()
    (out / "preset.json").unlink()
    (out / "preset.json").mkdir()
    _invalid(*_run(capsys, "export", "confetti", "--out", str(out)), "preset.json is not a file")


def test_export_unknown_preset(capsys, tmp_path):
    _invalid(*_run(capsys, "export", "nope", "--out", str(tmp_path / "x")), "unknown particle preset")
    assert not (tmp_path / "x").exists()
