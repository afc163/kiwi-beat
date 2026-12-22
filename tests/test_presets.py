"""The built-in particle presets (``kiwibeat/presets/particles``) and their loader.

Every preset must load, its request item must pass the particle contract
unchanged, its ids, bindings, GE scene and textures must agree with each
other, and (with Node and the bridge installed) design-bridge must import its
GE scene as a particle scene whose values are the request item's, and a
request naming it must go through ``prepare``, ``check`` and ``convert``.
"""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from kiwibeat import bridge, cli, presets
from kiwibeat.core.bridge_compat import normalize_for_bridge
from kiwibeat.core.particle_contract import (
    MAX_PARTICLE_EFFECTS,
    MAX_RUNTIME_PARTICLES,
    normalize_particle_effects,
    validate_and_restore_particle_dsl,
)
from kiwibeat.core.types import PipelineName
from kiwibeat.request import parse_request
from kiwibeat.router import Router

EXPECTED = ["ambient_dust", "bubbles", "confetti", "fire_embers", "golden_rain", "neon_pixels", "petal_breeze",
            "snow_drift", "sparkle_burst"]
# The canvas edge the particles of a canvas-covering preset enter from (None: they appear over the whole area).
ENTRY_EDGES = {"ambient_dust": None, "bubbles": "bottom", "confetti": "top", "fire_embers": "bottom",
               "golden_rain": "top", "neon_pixels": "bottom", "petal_breeze": None, "snow_drift": "top",
               "sparkle_burst": None}
IDS = presets.particle_preset_ids()
needs_bridge = pytest.mark.skipif(not bridge.available(), reason="Node or the bridge npm packages are not installed")


def _scene(preset):
    return json.loads(preset.ge_source_path.read_text(encoding="utf-8"))


def _version(text):
    major, minor = (int(part) for part in str(text).split(".")[:2])
    return major, minor


def _particle_components(scene):
    return [component for component in scene["components"] if component.get("dataType") == "ParticleSystem"]


def _texture_url(scene, component):
    texture = next(item for item in scene["textures"] if item["id"] == component["renderer"]["texture"]["id"])
    return next(image["url"] for image in scene["images"] if image["id"] == texture["source"]["id"])


def _mean_alpha(path):
    alpha = Image.open(path).convert("RGBA").getchannel("A")
    return sum(i * n for i, n in enumerate(alpha.histogram())) / (255 * alpha.width * alpha.height)


# ------------------------------------------------------------------ the set and the loader


def test_the_nine_presets_are_built_in():
    assert IDS == EXPECTED


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_preset_loads_with_complete_metadata(preset_id):
    preset = presets.load_particle_preset(preset_id)
    assert preset.id == preset_id and preset.folder.name == preset_id
    assert preset.title and preset.description and preset.use_cases and all(preset.use_cases)
    assert preset.default_size == (750, 1000)
    x, y, w, h = preset.authoring_bounds
    assert x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 750 and y + h <= 1000
    assert len(preset.scaling_note) > 80 and "TODO" not in preset.scaling_note
    assert preset.ge_source_path == preset.folder / "source.ge.json" and preset.ge_source_path.is_file()
    assert presets.load_particle_presets()[EXPECTED.index(preset_id)] == preset


def test_unknown_or_malformed_ids_are_preset_errors():
    with pytest.raises(presets.PresetError, match="unknown particle preset 'nope'.*bubbles, confetti"):
        presets.load_particle_preset("nope")
    for bad in ("", "Confetti", "../bubbles", None, 3):
        with pytest.raises(presets.PresetError, match="invalid particle preset id"):
            presets.load_particle_preset(bad)


def test_a_broken_preset_folder_is_a_preset_error(tmp_path, monkeypatch):
    root = tmp_path / "particles"
    shutil.copytree(presets.PARTICLES_DIR / "bubbles", root / "bubbles")
    monkeypatch.setattr(presets, "PARTICLES_DIR", root)
    path = root / "bubbles" / "preset.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value, message in (("texture_fills", {"x": 1.5}, "texture_fills must be in"),
                                ("texture_fills", {"x": "much"}, "cannot be read"),
                                ("bindings", None, "cannot be read"),
                                ("ge_source", "missing.json", "is incomplete")):
        broken = {**data, key: value}
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(presets.PresetError, match=message):
            presets.load_particle_preset("bubbles")
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(presets.PresetError, match="cannot be read"):
        presets.load_particle_preset("bubbles")


def test_particle_effect_is_a_fresh_copy():
    preset = presets.load_particle_preset("confetti")
    effect = preset.particle_effect
    effect["particle_layers"][0]["width"] = 1
    effect["motion_profile"].clear()
    assert preset.particle_effect["particle_layers"][0]["width"] == 750
    assert preset.particle_effect["motion_profile"]["entry_side"]


# ------------------------------------------------------------------ the request item


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_particle_effect_passes_the_contract_unchanged(preset_id):
    effect = presets.load_particle_preset(preset_id).particle_effect
    assert normalize_particle_effects([effect]) == [effect]
    assert normalize_particle_effects(json.loads(json.dumps([effect]))) == [effect]


@pytest.mark.parametrize("preset_id", EXPECTED)
@pytest.mark.parametrize("duration", [2, 4, 8])
def test_a_model_answer_that_keeps_the_layers_is_restored_unchanged(preset_id, duration):
    """Echoing the request item: nothing restored, changed, clamped or warned;
    the design-bridge compat step has nothing to rewrite (numbers are numbers,
    a repeating burst has an interval)."""
    preset = presets.load_particle_preset(preset_id)
    layers = preset.particle_effect["particle_layers"]
    width, height = preset.default_size
    meta = {"name": preset_id, "width": width, "height": height, "duration": duration, "fps": 30, "loop": True}
    trusted, report = validate_and_restore_particle_dsl(
        {"meta": meta, "layers": copy.deepcopy(layers)},
        particle_effects=[preset.particle_effect], canvas_size=preset.default_size)
    assert trusted["layers"] == layers
    assert report["applied_changes"] == [] and report["restored_read_only_fields"] == []
    assert report["warnings"] == []
    assert normalize_for_bridge(copy.deepcopy(trusted)) == []


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_layer_ids_bindings_and_boxes(preset_id):
    preset = presets.load_particle_preset(preset_id)
    layers = preset.particle_effect["particle_layers"]
    ids = [layer["id"] for layer in layers]
    assert ids == list(preset.bindings) == list(preset.layer_ids)
    assert all(re.fullmatch(rf"kb_{preset_id}_[a-z0-9_]+", layer_id) for layer_id in ids)
    assert all(presets.preset_for_layer(layer_id) == preset for layer_id in ids)
    x, y, w, h = preset.authoring_bounds
    for layer in layers:
        assert layer["type"] == "particle" and layer["name"] and layer["description"]["self"]
        assert (layer["width"], layer["height"]) == (w, h)
        assert layer["position"]["a"] is False and layer["position"]["value"][:2] == [x + w / 2, y + h / 2]
        options = layer["particle"]["options"]
        assert 1 <= options["maxCount"] <= MAX_RUNTIME_PARTICLES
    # one placement per preset: every system of a preset shares one box
    assert len({json.dumps([layer["width"], layer["height"], layer["position"]]) for layer in layers}) == 1


def test_layer_ids_are_unique_across_presets():
    ids = [layer_id for preset_id in EXPECTED for layer_id in presets.load_particle_preset(preset_id).layer_ids]
    assert len(ids) == len(set(ids))
    assert presets.preset_for_layer("kb_unknown_layer") is None and presets.preset_for_layer("sparks") is None
    assert presets.preset_for_layer(None) is None


def test_all_presets_in_one_request_pass_the_contract():
    """Every preset, in requests as full as the contract allows: there are more presets than
    one request may carry (MAX_PARTICLE_EFFECTS), so every run of that many is checked."""
    effects = [presets.load_particle_preset(preset_id).particle_effect for preset_id in EXPECTED]
    assert len(effects) > MAX_PARTICLE_EFFECTS
    for start in range(len(effects) - MAX_PARTICLE_EFFECTS + 1):
        together = effects[start:start + MAX_PARTICLE_EFFECTS]
        assert normalize_particle_effects(together) == together


@pytest.mark.parametrize("preset_id", EXPECTED)
@pytest.mark.parametrize("canvas", [(375, 667), (1080, 1920), (1200, 600), (750, 1000)])
def test_particle_effect_for_canvas(preset_id, canvas):
    preset = presets.load_particle_preset(preset_id)
    width, height = canvas
    placed = preset.particle_effect_for_canvas(width, height)
    assert normalize_particle_effects([placed]) == [placed]
    if canvas == preset.default_size:
        assert placed == preset.particle_effect
        return
    for source, layer in zip(preset.particle_effect["particle_layers"], placed["particle_layers"]):
        assert {key: value for key, value in layer.items() if key not in ("width", "height", "position")} == \
            {key: value for key, value in source.items() if key not in ("width", "height", "position")}
        assert abs(layer["width"] / layer["height"] - source["width"] / source["height"]) < 0.01
        x, y, z = layer["position"]["value"]
        assert z == source["position"]["value"][2]
        if preset.covers_canvas:
            assert layer["width"] >= width - 0.01 and layer["height"] >= height - 0.01
            assert x == width / 2
            # The edge the particles enter from stays on the canvas edge (not a centred box,
            # which on another aspect ratio would put the emitter off the canvas).
            top, bottom = y - layer["height"] / 2, y + layer["height"] / 2
            assert preset.entry_edge == ENTRY_EDGES[preset_id]
            if preset.entry_edge == "top":
                assert abs(top) < 0.02 and bottom >= height - 0.02
            elif preset.entry_edge == "bottom":
                assert abs(bottom - height) < 0.02 and top <= 0.02
            else:   # particles that appear over the whole area: the cover box stays centred
                assert abs(y - height / 2) < 0.02 and top <= 0.02 and bottom >= height - 0.02
        else:
            assert layer["width"] <= width and layer["height"] <= height
            assert layer["width"] >= source["width"] * presets.MIN_LOCAL_SCALE - 0.01   # never shrunk to a speck
            assert 0 < x < width and 0 < y < height
    with pytest.raises(presets.PresetError, match="positive"):
        preset.particle_effect_for_canvas(0, 100)


def test_covers_canvas():
    assert {preset.id: preset.covers_canvas for preset in presets.load_particle_presets()} == {
        "ambient_dust": True, "bubbles": True, "confetti": True, "fire_embers": True, "golden_rain": True,
        "neon_pixels": True, "petal_breeze": True, "snow_drift": True, "sparkle_burst": False}


def test_entry_edges():
    assert {preset.id: preset.entry_edge for preset in presets.load_particle_presets()} == ENTRY_EDGES


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_a_request_with_the_preset_routes_to_the_particle_pipeline(tmp_path, preset_id):
    image = tmp_path / "product.png"
    Image.new("RGBA", (40, 40), (200, 30, 30, 255)).save(image)
    preset = presets.load_particle_preset(preset_id)
    data = {"text": "a product with particles", "canvas_size": [375, 667], "layer_urls": ["product.png"],
            "particle_effects": [preset.particle_effect_for_canvas(375, 667)]}
    inp = parse_request(data, base_dir=tmp_path, asset_store=None)
    assert inp.particle_effects == data["particle_effects"]
    assert Router.route(inp) == PipelineName.WITH_PARTICLE_EFFECTS


# ------------------------------------------------------------------ the GE scene and textures


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_ge_source_is_standard_and_matches_the_request_item(preset_id):
    preset = presets.load_particle_preset(preset_id)
    scene = _scene(preset)
    assert scene["type"] == "ge" and _version(scene["version"]) >= (3, 5)
    assert preset.ge_version == scene["version"]
    [composition] = scene["compositions"]
    assert scene["compositionId"] == composition["id"]
    assert list(composition["previewSize"]) == list(preset.default_size)
    items = {item["id"]: item for item in scene["items"]}
    particle_items = [item for item in scene["items"] if item["type"] == "2"]
    assert sorted(item["id"] for item in particle_items) == sorted(preset.bindings.values())
    for item in particle_items:   # design-bridge 1.0 bakes the motion of a tilted emitter wrongly
        euler = item["transform"]["eulerHint"]
        assert euler["x"] == 0 and euler["y"] == 0, item["name"]
        assert "rotation" not in item["transform"]
    components = {component["item"]["id"]: component for component in _particle_components(scene)}
    assert set(components) == set(preset.bindings.values())
    assert all(isinstance(component_id, str) and not re.fullmatch(r"[0-9a-f]{32}", component_id)
               for component_id in [*items, *(c["id"] for c in scene["components"])])  # invented, readable ids
    for layer in preset.particle_effect["particle_layers"]:
        component = components[preset.bindings[layer["id"]]]
        particle = layer["particle"]
        assert particle["options"] == {key: component["options"][key] for key in ("maxCount", "startLifetime")}
        assert particle["emission"]["rateOverTime"] == component["emission"]["rateOverTime"]
        assert particle["emission"].get("bursts", []) == component["emission"].get("bursts", [])
        shape = dict(particle["shape"])
        assert shape.pop("shape")   # parseParticleShape's name for the type tag
        assert shape == {key: component["shape"][key] for key in shape}


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_textures_are_relative_transparent_pngs(preset_id):
    preset = presets.load_particle_preset(preset_id)
    scene = _scene(preset)
    files = preset.texture_files()
    assert len(files) == len(scene["images"]) >= 1
    for image, path in zip(scene["images"], files):
        url = image["url"]
        assert url.startswith("textures/") and ".." not in url and ":" not in url, url
        assert path == preset.folder / url and path.is_file()
        with Image.open(path) as picture:
            assert picture.format == "PNG" and picture.mode == "RGBA"
            assert all(64 <= side <= 128 for side in picture.size)
            alpha = picture.getchannel("A")
            low, high = alpha.getextrema()
            assert low == 0 and high >= 200           # transparent somewhere, clearly visible somewhere
            width, height = picture.size
            border = [alpha.getpixel((x, y)) for x in range(width) for y in (0, height - 1)] + \
                     [alpha.getpixel((x, y)) for y in range(height) for x in (0, width - 1)]
            assert max(border) == 0                      # transparent edges
            assert 0.03 < _mean_alpha(path) < 0.9        # neither empty nor a filled square
    assert sorted(path.name for path in (preset.folder / "textures").iterdir()) == sorted(f.name for f in files)


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_texture_fills_are_the_textures_mean_alpha(preset_id):
    preset = presets.load_particle_preset(preset_id)
    scene = _scene(preset)
    components = _particle_components(scene)
    assert set(preset.texture_fills) == {component["id"] for component in components}
    for component in components:
        path = preset.folder / _texture_url(scene, component)
        assert preset.texture_fills[component["id"]] == pytest.approx(_mean_alpha(path), abs=1e-5)


def test_ambient_dust_orbs_stay_small_and_faint():
    """The orbs are an accent behind the motes: larger or brighter ones read as yellow blotches."""
    preset = presets.load_particle_preset("ambient_dust")
    by_id = {component["id"]: component for component in _particle_components(_scene(preset))}
    motes, orbs = by_id["kb-ambient_dust-particle-motes"], by_id["kb-ambient_dust-particle-orbs"]
    low, high = orbs["options"]["startSize"][1]
    assert 0.25 <= low < high <= 0.75
    assert high < 1.5 * motes["options"]["startSize"][1][1]
    peak = max(key[1][1] for key in orbs["colorOverLifetime"]["opacity"][1])
    assert 0.28 <= peak <= 0.35


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_no_absolute_url_in_a_preset_folder(preset_id):
    folder = presets.PARTICLES_DIR / preset_id
    checked = 0
    for path in folder.rglob("*"):
        if path.suffix in (".json", ".py", ".md", ".txt"):
            text = path.read_text(encoding="utf-8")
            for marker in ("://", "data:", "/Users/", "\\Users\\", "/home/"):
                assert marker not in text, (path, marker)
            checked += 1
    assert checked >= 3


@pytest.mark.parametrize("preset_id", EXPECTED)
def test_draw_textures_redraws_the_shipped_textures(tmp_path, preset_id):
    """The textures are what the script next to them draws (byte for byte)."""
    folder = tmp_path / preset_id
    folder.mkdir()
    shutil.copy(presets.PARTICLES_DIR / preset_id / "draw_textures.py", folder / "draw_textures.py")
    subprocess.run([sys.executable, str(folder / "draw_textures.py")], check=True, timeout=120)
    shipped = presets.load_particle_preset(preset_id).texture_files()
    drawn = sorted((folder / "textures").iterdir())
    assert [path.name for path in drawn] == sorted(path.name for path in shipped)
    for path in shipped:
        with Image.open(path) as want, Image.open(folder / "textures" / path.name) as got:
            assert want.size == got.size and list(want.getdata()) == list(got.getdata())


# ------------------------------------------------------------------ design-bridge (real Node)

_IMPORT_SCRIPT = r"""
import { createRequire } from 'node:module';
import fs from 'node:fs';
import path from 'node:path';
const [bridgeDir, presetFile] = process.argv.slice(2);
const require = createRequire(path.join(bridgeDir, 'package.json'));
const { convertGEToIR, convertIRToGE } = require('@galacean/ge-ir');
const { convertIRToDSL, convertDSLToIR, validateDSL, parseParticleShape } = require('@galacean/dsl-ir');
const preset = JSON.parse(fs.readFileSync(presetFile, 'utf8'));
const ge = JSON.parse(fs.readFileSync(path.join(path.dirname(presetFile), preset.ge_source), 'utf8'));
const bounds = preset.authoring_bounds;
const imp = convertGEToIR(ge, { frameRate: 30,
  particleAuthoringBounds: { [ge.compositionId]: { bounds, source: 'authored' } } });
const src = convertIRToDSL(imp.scene);
const itemToDsl = {};
for (const [dslId, m] of Object.entries(src.preservedData.layerMapping.layers)) {
  const data = imp.preservedData.compositionBindings[m.irCompositionId]?.layerDataById[m.irLayerId];
  for (const itemId of data?.sourceItemIds ?? []) itemToDsl[itemId] = dslId;
}
const sourceLayers = new Map(src.dsl.layers.map((layer) => [layer.id, layer]));
const imported = {};
for (const [layerId, itemId] of Object.entries(preset.bindings)) {
  const layer = sourceLayers.get(itemToDsl[itemId]);
  const component = ge.components.find((c) => c.dataType === 'ParticleSystem' && c.item.id === itemId);
  imported[layerId] = layer && { type: layer.type, particle: layer.particle,
    shape: component ? parseParticleShape(component.shape) ?? null : null };
}
// The preset's layers on its own canvas, merged with the source as a conversion does.
const [width, height] = preset.default_size;
const dsl = { meta: { name: preset.id, duration: 4, fps: 30, width, height, loop: true },
  layers: preset.particle_effect.particle_layers };
const validation = validateDSL(dsl);
const layers = Object.fromEntries(Object.keys(preset.bindings).map((id) => [id, itemToDsl[preset.bindings[id]]]));
const ir = convertDSLToIR(dsl, { particleSources: [{ preservedData: src.preservedData, layers, authoringBounds: bounds }] });
const sources = ir.sourceInstances.map(({ idMap }) => ({ scene: imp.scene, preservedData: imp.preservedData, idMap,
  authoringBounds: bounds, particleTextureFills: preset.texture_fills }));
const out = convertIRToGE(ir.scene, { sources });
const systems = (out.scene.components || []).filter((c) => c.dataType === 'ParticleSystem');
process.stdout.write(JSON.stringify({
  importedParticleLayers: imp.scene.compositions.reduce((n, c) => n + c.layers.filter((l) => l.type === 'particle').length, 0),
  groups: imp.preservedData.particleSourceData.particleEffectGroups,
  imported,
  validation: { result: validation.result, errors: validation.errors.map((e) => `${e.code} ${e.path}`) },
  ge: { version: out.scene.version, systems: systems.length,
        textured: systems.filter((c) => c.renderer?.texture?.id).length,
        images: (out.scene.images || []).map((image) => image.url),
        diagnostics: out.diagnostics.map((d) => d.code) },
}) + '\n');
"""


@needs_bridge
@pytest.mark.parametrize("preset_id", EXPECTED)
def test_real_design_bridge_imports_the_source_as_this_particle_scene(tmp_path, preset_id):
    preset = presets.load_particle_preset(preset_id)
    script = tmp_path / "import_preset.mjs"
    script.write_text(_IMPORT_SCRIPT, encoding="utf-8")
    done = subprocess.run([bridge.node_binary(), str(script), str(bridge.bridge_dir()),
                           str(preset.folder / presets.PRESET_FILE)],
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["importedParticleLayers"] == len(preset.bindings)
    [group] = result["groups"]
    assert group["authoringBounds"] == list(preset.authoring_bounds)
    assert group["sourcePreviewSize"] == list(preset.default_size)
    for layer in preset.particle_effect["particle_layers"]:
        imported = result["imported"][layer["id"]]
        assert imported["type"] == "particle"
        assert imported["particle"]["options"] == layer["particle"]["options"]
        assert imported["particle"]["emission"]["rateOverTime"] == layer["particle"]["emission"]["rateOverTime"]
        assert (imported["particle"]["emission"].get("bursts") or []) == layer["particle"]["emission"].get("bursts", [])
        assert imported["shape"] == layer["particle"]["shape"]
    assert result["validation"] == {"result": "pass", "errors": []}
    ge = result["ge"]
    assert ge["systems"] == ge["textured"] == len(preset.bindings)
    assert sorted(ge["images"]) == sorted(path.relative_to(preset.folder).as_posix()
                                          for path in preset.texture_files())
    assert "GE_PARTICLE_TEXTURE_FILL_MISSING" not in ge["diagnostics"]
    assert "GE_PARTICLE_SIZE_COMPENSATION" in ge["diagnostics"]


# ------------------------------------------------------------------ end to end (real Node)


def _printed(capsys):
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    return json.loads(lines[-1])


@needs_bridge
@pytest.mark.parametrize("preset_id", EXPECTED)
def test_a_request_naming_the_preset_prepares_checks_and_converts(tmp_path, capsys, preset_id):
    """``{"preset": "<id>"}`` on a phone canvas: ``prepare`` places the preset on it, an answer
    that keeps its particle layers passes ``check`` with design-bridge (no error, no warning)
    unchanged, and ``convert`` writes GE with every particle layer bound to the preset's systems
    and Lottie with the backdrop alone (Lottie has no particle system)."""
    width, height = 720, 1280
    preset = presets.load_particle_preset(preset_id)
    Image.new("RGB", (width, height), (24, 28, 44)).save(tmp_path / "backdrop.png")
    request = {"text": f"{preset.title} over a dark backdrop", "layer_urls": ["backdrop.png"],
               "layer_positions": [[0, 0, width, height]], "canvas_size": [width, height],
               "particle_effects": [{"preset": preset_id}]}
    (tmp_path / "request.json").write_text(json.dumps(request), encoding="utf-8")
    ctx = tmp_path / "ctx"
    code = cli.main(["prepare", "--request", str(tmp_path / "request.json"), "--out", str(ctx)])
    prepared = _printed(capsys)
    assert code == 0 and prepared["pipeline"] == "with_particle_effects", prepared
    context = json.loads((ctx / "context.json").read_text(encoding="utf-8"))
    assert context["particle_effects"] == normalize_particle_effects([preset.particle_effect_for_canvas(width, height)])
    assert context["particle_sources"] == [{"preset": preset_id, "layer_ids": list(preset.layer_ids)}]
    particle_layers = context["particle_effects"][0]["particle_layers"]

    static = lambda value: {"a": False, "value": value}  # noqa: E731
    backdrop = {"id": "backdrop", "name": "backdrop", "type": "layer", "parent": None, "width": width,
                "height": height, "description": {"self": "dark backdrop", "composite": "dark backdrop"},
                "asset": {"url": context["layers"][0]["slot_url"], "source": "user", "format": "", "prompt": ""},
                "time_range": [0, 4], "position": static([0, 0, 0]), "rotation": static([0, 0, 0]),
                "scale": static([1, 1, 1]), "anchor": static([0, 0, 0]), "opacity": static(1)}
    answer = {"meta": {"name": preset_id, "duration": 4, "fps": 30, "width": width, "height": height, "loop": True},
              "layers": [backdrop, *copy.deepcopy(particle_layers)]}
    (tmp_path / "raw.json").write_text(json.dumps(answer), encoding="utf-8")
    code = cli.main(["check", "--context", str(ctx), "--input", str(tmp_path / "raw.json"),
                     "--output", str(tmp_path / "final.json")])
    checked = _printed(capsys)
    assert code == 0 and checked["ok"] is True, checked
    assert checked["warnings"] == [] and checked["bridge"] == {"checked": True, "warnings": []}
    final = json.loads((tmp_path / "final.json").read_text(encoding="utf-8"))
    assert [layer for layer in final["layers"] if layer["type"] == "particle"] == particle_layers

    code = cli.main(["convert", "--input", str(tmp_path / "final.json"), "--out", str(tmp_path / "out"),
                     "--context", str(ctx)])
    converted = _printed(capsys)
    assert code == 0 and converted["ok"] is True, converted
    assert converted["skipped"] == {} and converted["warnings"] == []
    particles = converted["particles"]
    assert {row["layer"]: row["ge_item"] for row in particles["bound"]} == preset.bindings
    # found through the context, which names the preset (prepare wrote it from {"preset": ...})
    assert {row["origin"] for row in particles["bound"]} == {"context"} and particles["unbound"] == []
    assert particles["normalized"] == []
    assert not [note for note in particles["notes"] if "MOTION_APPROXIMATED" in note or "FILL_MISSING" in note]
    ge = json.loads(Path(converted["ge"]).read_text(encoding="utf-8"))
    assert sum(item["type"] == "2" for item in ge["items"]) == len(preset.bindings)
    [source] = particles["sources"]
    assert sorted(Path(path).name.split("-", 1)[1] for path in source["textures"]) == \
        sorted(path.name for path in preset.texture_files())
    assert all(Path(path).is_file() for path in source["textures"])
    lottie = json.loads(Path(converted["lottie"]).read_text(encoding="utf-8"))
    assert [layer["nm"] for layer in lottie["layers"]] == ["backdrop"]
