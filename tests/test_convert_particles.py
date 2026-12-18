"""``kiwibeat convert`` with Particle Layers: where each layer's GE particle
source comes from (``--particle-source``, the context's ``particle_sources``,
the built-in presets), the ``particles`` result, and the real bridge.

The first half replaces the Node call; the ``needs_bridge`` tests run
``bridge/`` and are skipped without Node or its npm packages. The GE scene is
written here by hand (invented ids and numbers), the texture drawn with Pillow.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from kiwibeat import bridge, cli, presets
from kiwibeat import context as ctxfile
from kiwibeat.commands import check as check_command
from kiwibeat.core.local_files import path_to_file_url

needs_bridge = pytest.mark.skipif(not bridge.available(), reason="Node or the bridge npm packages are not installed")

STATIC = {
    "rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
    "anchor": {"a": False, "value": [0, 0, 0]}, "opacity": {"a": False, "value": 1},
}


def _particle(layer_id: str, x: float = 200) -> dict:
    """A Particle Layer as the particle contract writes it (the GE source's shape form)."""
    return {
        "id": layer_id, "name": layer_id, "type": "particle", "width": 200, "height": 150,
        "description": {"self": layer_id, "composite": layer_id},
        "position": {"a": False, "value": [x, 150, 1]},
        "particle": {
            "shape": {"type": 2, "angle": 25, "radius": 0.4, "arc": 360, "arcMode": 0},
            "options": {"maxCount": 30, "startLifetime": [4, [1, 1.5]]},
            "emission": {"rateOverTime": [0, 0], "bursts": [{"time": 0, "count": 20, "cycles": 1, "interval": 0}]},
        },
    }


def _dsl(image_url: str, *particle_ids: str) -> dict:
    return {
        "meta": {"name": "Particles", "duration": 3, "fps": 30, "width": 400, "height": 300, "loop": True,
                 "background_color": "#102030"},
        "layers": [{
            "id": "picture", "name": "picture", "type": "layer", "width": 20, "height": 20, "time_range": [0, 3],
            "description": {"self": "picture", "composite": "picture"},
            "asset": {"url": image_url, "source": "user", "format": "png", "prompt": ""},
            "position": {"a": False, "value": [60, 60, 0]}, **STATIC,
        }] + [_particle(layer_id, 100 + 50 * index) for index, layer_id in enumerate(particle_ids)],
    }


def _ref(item_id: str) -> dict:
    return {"id": item_id}


def _ge_scene() -> dict:
    """A GE 3.6 scene with one particle system (item ``spark-item``) using textures/dot.png."""
    return {
        "version": "3.6", "playerVersion": {"web": "2.11.0", "native": ""}, "type": "ge", "compositionId": "spark-comp",
        "compositions": [{
            "id": "spark-comp", "name": "sparks", "duration": 2, "startTime": 0, "endBehavior": 5, "previewSize": [400, 300],
            "camera": {"fov": 60, "far": 40, "near": 0.1, "clipMode": 1, "position": [0, 0, 8], "rotation": [0, 0, 0]},
            "items": [_ref("spark-item")], "components": [_ref("spark-comp-component")],
        }],
        "images": [{"id": "spark-image", "url": "textures/dot.png"}],
        "textures": [{"id": "spark-texture", "dataType": "Texture", "source": _ref("spark-image"), "flipY": True}],
        "items": [{
            "id": "spark-item", "name": "sparks", "duration": 2, "type": "2", "visible": True, "endBehavior": 0,
            "delay": 0, "transform": {"position": {"x": 0, "y": 0, "z": 0}, "eulerHint": {"x": 0, "y": 0, "z": 0},
                                      "scale": {"x": 1, "y": 1, "z": 1}},
            "components": [_ref("spark-system")], "dataType": "VFXItemData",
        }],
        "components": [
            {
                "id": "spark-system", "dataType": "ParticleSystem", "item": _ref("spark-item"),
                "shape": {"type": 2, "angle": 25, "radius": 0.4, "arc": 360, "arcMode": 0},
                "options": {"maxCount": 30, "startLifetime": [4, [1, 1.5]], "startSize": [4, [0.1, 0.2]],
                            "sizeAspect": [0, 1], "startColor": [8, [1, 0.9, 0.4, 1]]},
                "renderer": {"renderMode": 1, "texture": _ref("spark-texture")},
                "emission": {"rateOverTime": [0, 0], "bursts": [{"time": 0, "count": 20, "cycles": 1, "interval": 0}]},
                "positionOverLifetime": {"startSpeed": [4, [1, 2]], "gravity": [0, -1, 0], "gravityOverLifetime": [0, 1]},
            },
            {
                "id": "spark-comp-component", "dataType": "CompositionComponent", "item": _ref("spark-comp"),
                "items": [_ref("spark-item")], "timelineAsset": _ref("spark-timeline"),
                "sceneBindings": [{"key": _ref("spark-binding-track"), "value": _ref("spark-item")}],
            },
        ],
        "materials": [], "shaders": [], "geometries": [], "animations": [], "plugins": [],
        "miscs": [
            {"id": "spark-timeline", "dataType": "TimelineAsset", "tracks": [_ref("spark-binding-track")]},
            {"id": "spark-binding-track", "dataType": "ObjectBindingTrack",
             "children": [_ref("spark-activation-track")], "clips": []},
            {"id": "spark-activation-track", "dataType": "ActivationTrack", "children": [],
             "clips": [_ref("spark-activation")]},
            {"id": "spark-activation", "dataType": "ActivationPlayableAsset", "start": 0, "duration": 2, "endBehavior": 0},
        ],
    }


def _write(path: Path, value) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _scene_folder(folder: Path) -> Path:
    """``folder/sparks.ge.json`` and its texture; returns the scene path."""
    (folder / "textures").mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse((2, 2, 13, 13), fill=(255, 230, 120, 255))
    image.save(folder / "textures" / "dot.png")
    return _write(folder / "sparks.ge.json", _ge_scene())


def _picture(path: Path) -> Path:
    Image.new("RGBA", (20, 20), (200, 40, 40, 255)).save(path)
    return path


def _run(capsys, *argv):
    code = cli.main(["convert", *argv])
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _fake_preset(tmp_path: Path, preset_id: str, layer_ids) -> presets.ParticlePreset:
    folder = tmp_path / "presets" / preset_id
    ge = _scene_folder(folder)
    return presets.ParticlePreset(
        id=preset_id, title=preset_id, description="", use_cases=(), default_size=(400, 300),
        authoring_bounds=(0.0, 0.0, 400.0, 300.0), scaling_note="", ge_version="3.6", folder=folder,
        ge_source_path=ge, bindings={layer_id: "spark-item" for layer_id in layer_ids},
    )


class _Recorder:
    """Stands in for bridge.convert: records the particle sources, answers as Node would."""

    def __init__(self, node_particles=None, skipped=None):
        self.calls = []
        self.node_particles = node_particles
        self.skipped = skipped

    def __call__(self, dsl_path, out_dir, **kwargs):
        self.calls.append(kwargs)
        sources = kwargs.get("particle_sources") or []
        layers = bridge.particle_layer_ids(json.loads(Path(dsl_path).read_text(encoding="utf-8")))
        bound = [{"layer": layer, "source": source["label"], "source_index": index, "ge_item": item}
                 for index, source in enumerate(sources) for layer, item in source["bindings"].items()]
        unbound = [{"layer": layer, "reason": "no_source", "message": f"no particle source binds particle layer {layer}"}
                   for layer in layers if layer not in {row["layer"] for row in bound}]
        particles = self.node_particles or {
            "count": len(layers), "layers": layers, "bound": bound, "unbound": unbound,
            "sources": [{"label": s["label"], "version": "3.6", "upgraded_from": None, "particle_systems": 1,
                         "textures": ["assets/01-dot.png"], "diagnostics": []} for s in sources],
            "lottie": "not_rendered", "normalized": [], "diagnostics": [{"code": "GE_PARTICLE_SIZE_COMPENSATION",
                                                                          "message": "factor 1"}],
        }
        skipped = self.skipped if self.skipped is not None else (
            {"ge": "no particle source for particle layer " + ", ".join(r["layer"] for r in unbound)} if unbound else {})
        files = {"lottie": str(out_dir / "lottie.json")}
        if not skipped.get("ge"):
            files["ge"] = str(out_dir / "ge.json")
        return {"ok": True, "files": files, "validation": {"warnings": []}, "skipped": skipped,
                "particles": particles if layers else None}


# ------------------------------------------------------------- without Node


def test_sources_are_resolved_in_order_flag_then_context_then_preset(tmp_path, capsys, monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(bridge, "convert", recorder)
    preset = _fake_preset(tmp_path, "sparkle", ["kb_sparkle_d", "kb_sparkle_b"])
    monkeypatch.setattr(presets, "preset_for_layer", lambda layer_id: preset if layer_id in preset.bindings else None)

    flag = _write(tmp_path / "flag" / "source.json", {"ge_source": str(_scene_folder(tmp_path / "flag")),
                                                      "bindings": {"a": "spark-item", "c": "spark-item"}})
    ctx = tmp_path / "ctx"
    _scene_folder(ctx / "scenes")
    _write(ctx / "context.json", {"version": 1, "particle_sources": [
        {"ge_source": "scenes/sparks.ge.json", "bindings": {"a": "spark-item", "kb_sparkle_b": "spark-item"},
         "authoring_bounds": [0, 0, 400, 300]},
    ]})
    dsl = _write(tmp_path / "dsl.json", _dsl("https://example.com/p.png", "a", "kb_sparkle_b", "c", "kb_sparkle_d", "e"))
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--context", str(ctx),
                        "--particle-source", str(flag))
    assert code == 0 and result["ok"] is True, result

    sent = recorder.calls[-1]["particle_sources"]
    assert [(row["label"], row["bindings"]) for row in sent] == [
        ("source.json", {"a": "spark-item", "c": "spark-item"}),          # --particle-source first
        ("sparks.ge.json", {"kb_sparkle_b": "spark-item"}),              # then the context (a is taken)
        ("preset sparkle", {"kb_sparkle_d": "spark-item"}),              # then the built-in preset
    ]
    assert sent[1]["ge_source"] == str((ctx / "scenes" / "sparks.ge.json").resolve())
    assert sent[1]["authoring_bounds"] == [0, 0, 400, 300] and sent[2]["authoring_bounds"] == [0, 0, 400, 300]

    particles = result["particles"]
    assert [(row["layer"], row["origin"]) for row in particles["bound"]] == [
        ("a", "particle-source"), ("c", "particle-source"), ("kb_sparkle_b", "context"), ("kb_sparkle_d", "preset")]
    assert particles["unbound"] == [{"layer": "e", "reason": "no_source", "message": "no particle source binds this layer"}]
    assert [row["origin"] for row in particles["sources"]] == ["particle-source", "context", "preset"]
    assert particles["sources"][0]["textures"] == [str((tmp_path / "out" / "assets" / "01-dot.png").resolve())]
    assert particles["lottie"] == "not_rendered"
    assert particles["notes"] == ["GE_PARTICLE_SIZE_COMPENSATION: factor 1"]
    # GE is skipped, naming the layer and the three ways to give it a source.
    reason = result["skipped"]["ge"]
    assert "particle layer e:" in reason
    for way in ("--particle-source", "particle_sources", "kiwibeat presets"):
        assert way in reason, reason
    assert "ge" not in result and result["lottie"]


def test_a_preset_folder_and_context_items_of_every_form(tmp_path, capsys, monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(bridge, "convert", recorder)
    preset = _fake_preset(tmp_path, "glow", ["kb_glow_main"])
    monkeypatch.setattr(presets, "load_particle_preset",
                        lambda preset_id: preset if preset_id == "glow" else pytest.fail(preset_id))
    monkeypatch.setattr(presets, "preset_for_layer", lambda layer_id: None)
    folder = tmp_path / "mine"
    _scene_folder(folder)
    _write(folder / "preset.json", {"id": "mine", "ge_source": "sparks.ge.json", "bindings": {"x": "spark-item"},
                                    "authoring_bounds": [10, 10, 300, 200], "texture_fills": {"spark-system": 0.3}})
    ctx = tmp_path / "ctx"
    _write(ctx / "context.json", {"version": 1, "particle_sources": [{"preset": "glow"}, "../mine"]})
    dsl = _write(tmp_path / "dsl.json", _dsl("https://example.com/p.png", "kb_glow_main", "x"))
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--context", str(ctx))
    assert code == 0, result
    sent = recorder.calls[-1]["particle_sources"]
    assert [row["label"] for row in sent] == ["preset glow", "preset mine"]
    assert sent[1]["texture_fills"] == {"spark-system": 0.3} and sent[1]["authoring_bounds"] == [10, 10, 300, 200]
    assert [row["origin"] for row in result["particles"]["bound"]] == ["context", "context"]
    assert result["skipped"] == {} and result["particles"]["unbound"] == []
    # The same folder given with --particle-source wins over the context.
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--context", str(ctx),
                        "--particle-source", str(folder))
    assert [row["origin"] for row in result["particles"]["bound"]] == ["context", "particle-source"]


def test_context_reader_shapes_and_errors(tmp_path, monkeypatch):
    assert ctxfile.particle_sources({"version": 1}, tmp_path) == []
    scene = _scene_folder(tmp_path / "scene")
    [source] = ctxfile.particle_sources({"particle_sources": [
        {"ge_source": str(scene), "bindings": {"p": "spark-item"}}]}, tmp_path)
    assert source.ge_source == scene.resolve() and source.origin == "context" and source.authoring_bounds is None
    for items, message in [
        ({"preset": "a"}, "must be a list"),
        ([42], "must be a path"),
        (["missing.json"], "particle_sources[0]: particle source not found"),
        ([{"ge_source": "nope.ge.json", "bindings": {"p": "i"}}], "GE scene not found"),
        ([{"ge_source": str(scene), "bindings": {}}], "bindings must map"),
        ([{"ge_source": str(scene), "bindings": {"p": "i"}, "authoring_bounds": [0, 0, -1, 2]}], "authoring_bounds"),
        ([{"preset": "no_such_preset"}], "unknown particle preset"),
    ]:
        with pytest.raises(ValueError) as caught:
            ctxfile.particle_sources({"particle_sources": items}, tmp_path)
        assert message in str(caught.value), (items, str(caught.value))


def test_bad_particle_sources_are_invalid_requests(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bridge, "convert", lambda *a, **kw: pytest.fail("the bridge must not run"))
    dsl = _write(tmp_path / "dsl.json", _dsl("https://example.com/p.png", "p"))
    scene = _scene_folder(tmp_path / "scene")
    (tmp_path / "empty").mkdir()
    for given, message in [
        (tmp_path / "nope.json", "particle source not found"),
        (tmp_path / "empty", "without preset.json"),
        (scene, "it looks like a GE scene"),
    ]:
        code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--particle-source", str(given))
        assert code == 1 and result["error_code"] == "INVALID_REQUEST" and message in result["error_message"], result
    # A context named with --context whose particle_sources is broken: an error too.
    ctx = _write(tmp_path / "ctx" / "context.json", {"version": 1, "particle_sources": [7]})
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--context", str(ctx))
    assert code == 1 and result["error_code"] == "INVALID_REQUEST" and "particle_sources[0]" in result["error_message"]


def test_a_broken_context_next_to_the_input_is_a_note(tmp_path, capsys, monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(bridge, "convert", recorder)
    monkeypatch.setattr(presets, "preset_for_layer", lambda layer_id: None)
    run_dir = tmp_path / "run"
    dsl = _write(run_dir / "dsl.json", _dsl("https://example.com/p.png", "p"))
    _write(run_dir / "context.json", {"version": 1, "particle_sources": "not a list",
                                      "layers": [{"slot_url": "https://example.com/p.png", "local_image_path": "x.png"}]})
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"))
    assert code == 0, result
    assert any("particle_sources" in note and "not used" in note for note in result["notes"]), result["notes"]
    assert recorder.calls[-1]["asset_map"] == {"https://example.com/p.png": str((run_dir / "x.png").resolve())}
    assert result["particles"]["unbound"][0]["layer"] == "p"


def test_no_particle_layers_no_particles_field(tmp_path, capsys, monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(bridge, "convert", recorder)
    flag = _write(tmp_path / "source.json", {"ge_source": str(_scene_folder(tmp_path / "s")),
                                             "bindings": {"p": "spark-item"}})
    dsl = _write(tmp_path / "dsl.json", _dsl("https://example.com/p.png"))
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"), "--particle-source", str(flag))
    assert code == 0 and "particles" not in result
    assert recorder.calls[-1]["particle_sources"] == []
    assert any("--particle-source ignored" in note for note in result["notes"])


def test_bridge_passes_particle_sources_as_a_json_file(tmp_path, monkeypatch):
    seen = {}

    def fake_run(script, args, *, timeout):
        at = args.index("--particle-sources")
        seen[script] = json.loads(Path(args[at + 1]).read_text(encoding="utf-8"))
        return {"ok": True}

    monkeypatch.setattr(bridge, "_run", fake_run)
    source = bridge.ParticleSource(ge_source=tmp_path / "a.ge.json", bindings={"p": "i", "q": "j"},
                                   authoring_bounds=(0, 0, 10, 10), label="mine")
    bridge.convert(tmp_path / "d.json", tmp_path / "out", particle_sources=[source.to_json(["p"])])
    bridge.validate_dsl({"meta": {}, "layers": []}, particle_sources=[source])
    assert seen["convert.mjs"] == [{"ge_source": str(tmp_path / "a.ge.json"), "bindings": {"p": "i"}, "label": "mine",
                                    "authoring_bounds": [0, 0, 10, 10]}]
    assert seen["validate.mjs"][0]["bindings"] == {"p": "i", "q": "j"}


# ---------------------------------------------------------------- real Node


@needs_bridge
def test_real_convert_with_a_particle_source_file(tmp_path, capsys):
    scene = _scene_folder(tmp_path / "scene")
    source = _write(tmp_path / "scene" / "source.json", {"ge_source": "sparks.ge.json", "bindings": {"sparks": "spark-item"},
                                                         "authoring_bounds": [100, 75, 200, 150]})
    dsl = _write(tmp_path / "dsl.json", _dsl(path_to_file_url(_picture(tmp_path / "p.png")), "sparks"))
    out = tmp_path / "out"
    code, result = _run(capsys, "--input", str(dsl), "--out", str(out), "--particle-source", str(source))
    assert code == 0 and result["ok"] is True, result
    assert result["skipped"] == {} and result["ge"] and result["lottie"] and result["preview"]
    particles = result["particles"]
    assert particles["bound"] == [{"layer": "sparks", "source": "source.json", "origin": "particle-source",
                                   "ge_item": "spark-item"}]
    assert particles["sources"][0]["ge_source"] == str(scene.resolve())
    [texture] = particles["sources"][0]["textures"]
    assert Path(texture).read_bytes() == (tmp_path / "scene" / "textures" / "dot.png").read_bytes()
    ge = json.loads(Path(result["ge"]).read_text(encoding="utf-8"))
    assert any(item["type"] == "2" for item in ge["items"])
    assert "assets/" + Path(texture).name in [image["url"] for image in ge["images"]]
    assert any(note.startswith("GE_PARTICLE_SIZE_COMPENSATION") for note in particles["notes"])


@needs_bridge
def test_real_convert_without_a_source_explains_and_writes_lottie(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(presets, "preset_for_layer", lambda layer_id: None)
    dsl = _write(tmp_path / "dsl.json", _dsl("https://example.com/p.png", "sparks"))
    code, result = _run(capsys, "--input", str(dsl), "--out", str(tmp_path / "out"))
    assert code == 0 and result["ok"] is True, result
    assert result["lottie"] and "ge" not in result
    assert result["skipped"]["ge"].startswith("Galacean Effects not produced: no particle source for particle layer sparks")
    assert result["particles"]["unbound"] == [
        {"layer": "sparks", "reason": "no_source", "message": "no particle source binds this layer"}]


@needs_bridge
def test_real_validation_agrees_with_convert_on_particle_layers(tmp_path, capsys, monkeypatch):
    """check / generate (bridge_validation) accept the particle contract's shape
    form, as convert does; what they reject, convert rejects too."""
    monkeypatch.setattr(presets, "preset_for_layer", lambda layer_id: None)
    dsl = _dsl("https://example.com/p.png", "sparks")
    particle = dsl["layers"][1]["particle"]
    shape = dict(particle["shape"])
    info, error = check_command.bridge_validation(dsl)
    assert error is None and info["checked"] is True, info
    result = bridge.validate_dsl(dsl)
    assert result["normalized"] == [{"layer": "sparks", "path": "particle.shape", "rule": "shape_parsed"}]
    assert particle["shape"] == shape            # the DSL itself is never changed
    del particle["shape"]["angle"]               # unreadable: left out of the validated copy
    result = bridge.validate_dsl(dsl)
    assert result["ok"] is True and result["normalized"][0]["rule"] == "shape_dropped"
    particle["emission"]["bursts"][0]["count"] = -1  # a real mistake fails both
    info, error = check_command.bridge_validation(dsl)
    assert error is not None and any(issue["code"] == "PT004" for issue in info["errors"])
    code, converted = _run(capsys, "--input", str(_write(tmp_path / "bad.json", dsl)), "--out", str(tmp_path / "out"))
    assert code == 1 and converted["error_code"] == "CONVERSION_FAILED"
    assert converted["errors"] == info["errors"]


@needs_bridge
@pytest.mark.skipif(not presets.particle_preset_ids(), reason="no built-in particle preset yet")
@pytest.mark.parametrize("preset_id", presets.particle_preset_ids() or ["none"])
def test_real_every_built_in_preset_converts_to_ge(tmp_path, capsys, preset_id):
    preset = presets.load_particle_preset(preset_id)
    width, height = preset.default_size
    dsl = {
        "meta": {"name": preset_id, "duration": 3, "fps": 30, "width": width, "height": height, "loop": True},
        "layers": preset.particle_effect["particle_layers"],
    }
    code, result = _run(capsys, "--input", str(_write(tmp_path / "dsl.json", dsl)), "--out", str(tmp_path / "out"))
    assert code == 0 and result["ok"] is True, result
    assert result["skipped"] == {}, result["skipped"]
    particles = result["particles"]
    assert sorted(row["layer"] for row in particles["bound"]) == sorted(preset.bindings)
    assert {row["origin"] for row in particles["bound"]} == {"preset"} and particles["unbound"] == []
    ge = json.loads(Path(result["ge"]).read_text(encoding="utf-8"))
    assert sum(item["type"] == "2" for item in ge["items"]) == len(preset.bindings)
    textures = particles["sources"][0]["textures"]
    assert textures and all(Path(path).is_file() for path in textures)
    assert all(not image["url"].startswith(("file:", "/")) for image in ge["images"])
    html = Path(result["preview"]).read_text(encoding="utf-8")
    assert html.count("data:image/png;base64,") >= len(textures)
