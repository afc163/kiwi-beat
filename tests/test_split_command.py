"""``kiwibeat split``: the layer folder, request.json (relative paths,
positions, canvas), ``prepare`` accepting the written request, the failure
JSON and its error codes, and the API key never reaching stdout, stderr or
disk. The provider answers are the hand-built documented shapes of
``test_split_adapters``; no network.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests
from PIL import Image

from kiwibeat import cli

from .test_split_adapters import (
    KEY,
    NOVITA_LAYOUT,
    SOURCE,
    FakeResponse,
    block,
    gemini_answer,
    gemini_layers_2x,
    image_edits_answer,
    opaque,
    reference,
)
from .test_split_adapters import http  # noqa: F401  (fixture)

ORDER_NOTE = ("the layers are numbered bottom to top in the provider's order, a hint only: request.json "
              "sets preserve_layer_order to false, so the animation model chooses the z order")


def split(capsys, *args):
    code = cli.main(["split", *[str(arg) for arg in args]])
    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return code, json.loads(lines[0]), captured


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("KIWIBEAT_SPLIT_API_KEY", KEY)


def no_key_anywhere(folder: Path) -> None:
    for path in folder.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path


# --- success ----------------------------------------------------------------------------

def test_split_writes_layers_and_a_request_prepare_accepts(tmp_path, capsys, http, key):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    ref = reference(tmp_path / "in" / "ref.png")
    out = tmp_path / "split"
    code, result, captured = split(capsys, "--image", ref, "--out", out, "--provider", "gemini",
                                   "--text", "slide the blocks in", "--layers-description", "two blocks")
    assert code == 0, result
    folder = out.resolve()
    names = ["00-background.png", "01-foreground.png", "02-foreground.png"]
    assert result == {
        "ok": True,
        "request": str(folder / "request.json"),
        "layers": [
            {"file": str(folder / "layers" / names[0]), "position": [0, 0, 120, 80], "role": "background"},
            {"file": str(folder / "layers" / names[1]), "position": [10, 20, 30, 30], "role": "foreground"},
            {"file": str(folder / "layers" / names[2]), "position": [70, 10, 40, 40], "role": "foreground"},
        ],
        "canvas_size": [120, 80],
        "provider": "gemini",
        "model": "gemini-nano-banana-3",
        "layer_order": "bottom_to_top_documented",
        "notes": ["layer 3 is empty and was dropped", "layer 4 is empty and was dropped", ORDER_NOTE],
    }
    request = json.loads((out / "request.json").read_text(encoding="utf-8"))
    # The documented order is kept as the file order, but only as a hint:
    # the same policy as ming and as preserves_source_order = False.
    assert request == {
        "text": "slide the blocks in",
        "layer_urls": [f"layers/{name}" for name in names],
        "layer_positions": [[0, 0, 120, 80], [10, 20, 30, 30], [70, 10, 40, 40]],
        "canvas_size": [120, 80],
        "preserve_layer_order": False,
    }
    assert (out / ".kiwibeat-split").is_file()
    for name, (x, y, w, h) in zip(names, request["layer_positions"]):
        with Image.open(out / "layers" / name) as image:
            assert image.format == "PNG" and image.mode == "RGBA" and image.size == (w, h)
    assert "Layer plan: two blocks" in http.calls[0]["json"]["input"][1]["text"]
    no_key_anywhere(tmp_path)
    assert KEY not in captured.out + captured.err

    # prepare takes the request as written (paths relative to the request file).
    code = cli.main(["prepare", "--request", str(out / "request.json"), "--out", str(tmp_path / "ctx")])
    prepared = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0, prepared
    assert prepared["pipeline"] == "with_layer_urls" and prepared["layers"] == 3
    context = json.loads((tmp_path / "ctx" / "context.json").read_text(encoding="utf-8"))
    assert context["canvas"] == {"width": 120, "height": 80}
    assert [row["start_bbox"] for row in context["layers"]] == request["layer_positions"]
    assert [(row["width"], row["height"]) for row in context["layers"]] == [(120, 80), (30, 30), (40, 40)]
    assert context["layer_order"]["preserved"] is False
    assert context["request"]["layer_urls"][1].endswith("/layers/01-foreground.png")


def test_ming_split_leaves_the_order_to_the_model(tmp_path, capsys, http, key, monkeypatch):
    monkeypatch.setenv("KIWIBEAT_SPLITTER", "ming")
    monkeypatch.setenv("KIWIBEAT_SPLIT_BASE_URL", "https://maas-api.antdigital.com/v1")
    http.answers.append(FakeResponse(200, image_edits_answer(
        opaque(SOURCE), block(SOURCE, (10, 20, 40, 50)), opaque(SOURCE), layout=NOVITA_LAYOUT)))
    ref = reference(tmp_path / "ref.png")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "out")
    assert code == 0, result
    assert result["provider"] == "ming" and result["layer_order"] == "not_guaranteed"
    assert http.calls[0]["url"] == "https://maas-api.antdigital.com/v1/images/edits"
    request = json.loads((tmp_path / "out" / "request.json").read_text(encoding="utf-8"))
    assert request == {
        "layer_urls": ["layers/00-background.png", "layers/01-foreground.png"],
        "layer_positions": [[0, 0, 120, 80], [10, 20, 30, 30]],
        "canvas_size": [120, 80],
        "preserve_layer_order": False,
    }
    assert any('no "text"' in note for note in result["notes"])
    assert ORDER_NOTE in result["notes"]


def test_a_new_split_replaces_its_own_output_only(tmp_path, capsys, http, key):
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    assert split(capsys, "--image", ref, "--out", out, "--provider", "gemini")[0] == 0
    (out / "notes.txt").write_text("mine", encoding="utf-8")
    (out / "layers" / "sun-retouched.png").write_bytes(b"mine")
    (out / "layers" / "drafts").mkdir()
    (out / "layers" / "drafts" / "01-foreground.png").write_bytes(b"mine")
    http.answers.append(FakeResponse(200, gemini_answer(opaque((240, 160)))))
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini")
    assert code == 0 and len(result["layers"]) == 1
    # The stale 01-/02- layers are gone; files the command did not write stay.
    assert sorted(path.name for path in (out / "layers").iterdir()) == [
        "00-background.png", "drafts", "sun-retouched.png"]
    assert (out / "layers" / "drafts" / "01-foreground.png").read_bytes() == b"mine"
    assert (out / "notes.txt").read_text(encoding="utf-8") == "mine"

    # A failed run keeps the earlier output.
    http.answers.append(FakeResponse(400, {"error": {"message": "bad image"}}))
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini")
    assert code == 1 and result["error_code"] == "SPLITTER_FAILED"
    assert (out / "request.json").is_file() and (out / "layers" / "00-background.png").is_file()


def test_a_folder_with_a_request_but_no_marker_is_refused(tmp_path, capsys, http, key):
    # A request folder the user wrote by hand (its own request.json and images)
    # is not an earlier split output: it is refused before the provider call
    # and nothing in it changes.
    ref = reference(tmp_path / "ref.png")
    job = tmp_path / "job"
    (job / "layers").mkdir(parents=True)
    (job / "request.json").write_text('{"text": "mine"}', encoding="utf-8")
    (job / "layers" / "00-background.png").write_bytes(b"mine")
    code, result, _ = split(capsys, "--image", ref, "--out", job, "--provider", "gemini")
    assert (code, result["error_code"], result["error_stage"]) == (1, "INVALID_REQUEST", "request")
    assert ".kiwibeat-split" in result["error_message"] and "did not write" in result["error_message"]
    assert (job / "request.json").read_text(encoding="utf-8") == '{"text": "mine"}'
    assert (job / "layers" / "00-background.png").read_bytes() == b"mine"
    assert sorted(path.name for path in job.iterdir()) == ["layers", "request.json"]
    assert http.calls == []


def test_a_partly_written_run_leaves_the_marker_and_the_next_run_cleans_it(tmp_path, capsys, http, key,
                                                                          monkeypatch):
    from kiwibeat.splitter.layers import PlacedLayer

    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    real = PlacedLayer.png_bytes
    written = []

    def fail_on_the_second_layer(layer):
        if written:
            raise OSError("disk full")
        written.append(layer)
        return real(layer)

    monkeypatch.setattr(PlacedLayer, "png_bytes", fail_on_the_second_layer)
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini")
    assert code == 1 and not result["ok"]
    assert (out / ".kiwibeat-split").is_file() and not (out / "request.json").exists()
    assert sorted(path.name for path in (out / "layers").iterdir()) == ["00-background.png"]

    monkeypatch.setattr(PlacedLayer, "png_bytes", real)
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini")
    assert code == 0 and len(result["layers"]) == 3 and (out / "request.json").is_file()


@pytest.mark.parametrize("name, make", [
    ("layers", lambda path: path.write_text("mine", encoding="utf-8")),
    ("request.json", lambda path: path.mkdir()),
])
def test_an_own_path_of_another_kind_is_refused_before_the_call(tmp_path, capsys, http, key, name, make):
    # A marked folder whose layers/ is a file or whose request.json is a
    # folder: the command never wrote these, so it does not remove them.
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    out.mkdir()
    (out / ".kiwibeat-split").write_text("marker", encoding="utf-8")
    make(out / name)
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini")
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")
    assert name in result["error_message"]
    assert (out / name).exists() and http.calls == []


# --- failures -----------------------------------------------------------------------------------

FAILURE_KEYS = {"ok", "error_code", "error_stage", "retryable", "error_message"}


def test_no_provider_or_no_key_is_splitter_not_configured(tmp_path, capsys, monkeypatch):
    ref = reference(tmp_path / "ref.png")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a")
    assert code == 1 and set(result) == FAILURE_KEYS
    assert (result["error_code"], result["error_stage"], result["retryable"]) == (
        "SPLITTER_NOT_CONFIGURED", "splitter", False)
    assert "--provider gemini|ming" in result["error_message"]

    monkeypatch.setenv("KIWIBEAT_SPLITTER", "mock")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a")
    assert result["error_code"] == "SPLITTER_NOT_CONFIGURED" and "mock" in result["error_message"]

    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "ming")
    assert result["error_code"] == "SPLITTER_NOT_CONFIGURED"
    assert "KIWIBEAT_SPLIT_API_KEY" in result["error_message"]
    assert not (tmp_path / "a").exists()


def test_invalid_configuration_is_config_invalid(tmp_path, capsys, monkeypatch, key):
    ref = reference(tmp_path / "ref.png")
    monkeypatch.setenv("KIWIBEAT_SPLITTER", "auto")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a")
    assert (code, result["error_code"]) == (1, "CONFIG_INVALID")
    monkeypatch.delenv("KIWIBEAT_SPLITTER")
    monkeypatch.setenv("KIWIBEAT_SPLIT_BASE_URL", "file:///etc")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "gemini")
    assert (code, result["error_code"]) == (1, "CONFIG_INVALID")


def test_bad_image_or_folder_is_invalid_request(tmp_path, capsys, http, key):
    code, result, _ = split(capsys, "--image", tmp_path / "missing.png", "--out", tmp_path / "a",
                            "--provider", "gemini")
    assert (code, result["error_code"], result["error_stage"]) == (1, "INVALID_REQUEST", "request")
    (tmp_path / "notes.txt").write_text("not an image", encoding="utf-8")
    code, result, _ = split(capsys, "--image", tmp_path / "notes.txt", "--out", tmp_path / "a",
                            "--provider", "gemini")
    assert result["error_code"] == "INVALID_REQUEST" and "not a PNG" in result["error_message"]

    ref = reference(tmp_path / "ref.png")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("x", encoding="utf-8")
    code, result, _ = split(capsys, "--image", ref, "--out", foreign, "--provider", "gemini")
    assert result["error_code"] == "INVALID_REQUEST" and "did not write" in result["error_message"]
    assert sorted(path.name for path in foreign.iterdir()) == ["keep.txt"]
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "notes.txt", "--provider", "gemini")
    assert result["error_code"] == "INVALID_REQUEST"
    assert http.calls == []


def test_an_image_url_that_cannot_be_downloaded_is_image_resource_failed(tmp_path, capsys, http, key):
    code, result, _ = split(capsys, "--image", "https://images.example.test/ref.png", "--out", tmp_path / "a",
                            "--provider", "gemini")
    assert (code, result["error_code"]) == (1, "IMAGE_RESOURCE_FAILED")
    assert http.calls == []


def test_provider_failures_and_timeouts(tmp_path, capsys, http, key):
    ref = reference(tmp_path / "ref.png")
    http.answers.extend([FakeResponse(500, text="boom"), FakeResponse(500, text="boom again")])
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "gemini")
    assert (code, result["error_code"], result["error_stage"], result["retryable"]) == (
        1, "SPLITTER_FAILED", "splitter", True)
    assert "HTTP 500: boom again" in result["error_message"]

    http.answers.append(requests.ReadTimeout("read timed out"))
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "gemini")
    assert (code, result["error_code"], result["retryable"]) == (1, "SPLITTER_TIMEOUT", True)

    http.answers.append(FakeResponse(200, gemini_answer(Image.new("RGBA", (240, 160)))))
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "gemini")
    assert (code, result["error_code"]) == (1, "SPLITTER_FAILED")
    assert "no usable layer" in result["error_message"]
    assert not (tmp_path / "a" / "request.json").exists()


def test_the_key_is_redacted_from_stdout_and_logs(tmp_path, capsys, http, key, monkeypatch):
    monkeypatch.setenv("KIWIBEAT_SPLIT_BASE_URL", f"https://proxy.example.test/v1?api_key={KEY}")
    ref = reference(tmp_path / "ref.png")
    http.answers.extend([
        FakeResponse(503, {"error": {"message": f"upstream rejected key {KEY}"}}),
        FakeResponse(403, {"error": {"message": f"key {KEY} has no access to this model"}}),
    ])
    code, result, captured = split(capsys, "--image", ref, "--out", tmp_path / "a", "--provider", "ming", "-v")
    assert code == 1 and result["error_code"] == "SPLITTER_FAILED"
    assert "[REDACTED]" in result["error_message"] and "has no access" in result["error_message"]
    assert KEY not in captured.out and KEY not in captured.err
    assert "splitter_call_retry" in captured.err  # the retry was logged, redacted
    no_key_anywhere(tmp_path)


# --- --from-layers (zero-key local full-canvas layers) ----------------------------------

CALLER_ORDER_NOTE = ("the layers are numbered bottom to top in the caller's order, a hint only: request.json "
                     "sets preserve_layer_order to false, so the animation model chooses the z order")


def test_split_from_layers_places_files_without_key_or_network_and_prepare_accepts(tmp_path, capsys, http):
    ref = reference(tmp_path / "in" / "ref.png")
    raw_dir = tmp_path / "banana"
    raw_dir.mkdir()
    raw_paths = []
    for index, image in enumerate(gemini_layers_2x()):
        if index == 0:
            path = raw_dir / f"layer_{index}.jpg"
            image.convert("RGB").save(path, format="JPEG", quality=95)
        else:
            path = raw_dir / f"layer_{index}.png"
            image.save(path, format="PNG")
        raw_paths.append(path)

    out = tmp_path / "split_local"
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--text", "pop the blocks",
                            "--from-layers", *raw_paths)
    assert code == 0, result
    assert http.calls == []
    folder = out.resolve()
    names = ["00-background.png", "01-foreground.png", "02-foreground.png"]
    assert result == {
        "ok": True,
        "request": str(folder / "request.json"),
        "layers": [
            {"file": str(folder / "layers" / names[0]), "position": [0, 0, 120, 80], "role": "background"},
            {"file": str(folder / "layers" / names[1]), "position": [10, 20, 30, 30], "role": "foreground"},
            {"file": str(folder / "layers" / names[2]), "position": [70, 10, 40, 40], "role": "foreground"},
        ],
        "canvas_size": [120, 80],
        "provider": "local",
        "model": "from-layers",
        "layer_order": "caller_supplied",
        "notes": [
            "layer 3 (layer_3.png) is empty and was dropped",
            "layer 4 (layer_4.png) is empty and was dropped",
            CALLER_ORDER_NOTE,
        ],
    }
    prep_code = cli.main(["prepare", "--request", str(out / "request.json"), "--out", str(tmp_path / "ctx")])
    capsys.readouterr()
    assert prep_code == 0 and (tmp_path / "ctx" / "context.json").is_file()


def test_split_from_layers_reads_a_folder_in_filename_order_and_warns_on_opaque_foreground(tmp_path, capsys, http):
    ref = reference(tmp_path / "ref.png")
    folder = tmp_path / "exported"
    folder.mkdir()
    opaque((240, 160), (245, 240, 230)).convert("RGB").save(folder / "00_bg.jpg", format="JPEG")
    opaque((240, 160), (200, 120, 80)).save(folder / "01_opaque_fg.png", format="PNG")
    block((240, 160), (20, 40, 60, 60), (40, 120, 220, 255)).save(folder / "02_badge.png", format="PNG")
    (folder / "notes.txt").write_text("ignored non-image file", encoding="utf-8")

    out = tmp_path / "split_folder"
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--from-layers", folder)
    assert code == 0, result
    assert http.calls == []
    assert [layer["role"] for layer in result["layers"]] == ["background", "foreground", "foreground"]
    assert [layer["position"] for layer in result["layers"]] == [
        [0, 0, 120, 80],
        [0, 0, 120, 80],
        [10, 20, 20, 10],
    ]
    assert any("fully opaque" in note and "01_opaque_fg.png" in note for note in result["notes"])


def test_split_from_layers_rejects_bad_arguments_or_unusable_layers(tmp_path, capsys, http, key):
    ref = reference(tmp_path / "ref.png")
    fg = tmp_path / "fg.png"
    block((240, 160), (20, 40, 60, 60), (40, 120, 220, 255)).save(fg, format="PNG")

    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a",
                            "--provider", "gemini", "--from-layers", fg)
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")

    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a",
                            "--layers-description", "two blocks", "--from-layers", fg)
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")

    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a",
                            "--from-layers", tmp_path / "missing.png")
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")

    empty_dir = tmp_path / "empty_dir"
    empty_dir.mkdir()
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--from-layers", empty_dir)
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")

    blank = tmp_path / "blank.png"
    Image.new("RGBA", (240, 160), (0, 0, 0, 0)).save(blank, format="PNG")
    code, result, _ = split(capsys, "--image", ref, "--out", tmp_path / "a", "--from-layers", blank)
    assert (code, result["error_code"]) == (1, "INVALID_REQUEST")
    assert "no visible layers" in result["error_message"]
    assert http.calls == []


# --- --preset (built-in particle presets in request.json) ------------------------------------

RESULT_KEYS = ["ok", "request", "layers", "canvas_size", "provider", "model", "layer_order", "notes"]


def full_canvas_layers(folder: Path) -> list:
    """Two full-canvas aligned layers at twice the reference's size: background, red block."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / "00_bg.png", folder / "01_red.png"]
    opaque((240, 160)).save(paths[0], format="PNG")
    block((240, 160), (20, 40, 80, 100)).save(paths[1], format="PNG")
    return paths


def source_args(path: str, http, tmp_path: Path) -> list:
    """The provider path (one gemini answer queued) or the --from-layers path."""
    if path == "provider":
        http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
        return ["--provider", "gemini"]
    return ["--from-layers", *full_canvas_layers(tmp_path / "raw")]


def read_request(out: Path) -> dict:
    return json.loads((out / "request.json").read_text(encoding="utf-8"))


def test_one_preset_is_written_to_the_request_and_listed(tmp_path, capsys, http, key):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini",
                            "--text", "confetti over the blocks", "--preset", "confetti")
    assert code == 0, result
    assert list(result) == [*RESULT_KEYS[:-1], "presets", "notes"]
    assert result["presets"] == ["confetti"] and result["notes"] == [
        "layer 3 is empty and was dropped", "layer 4 is empty and was dropped", ORDER_NOTE]
    names = ["00-background.png", "01-foreground.png", "02-foreground.png"]
    assert read_request(out) == {
        "text": "confetti over the blocks",
        "layer_urls": [f"layers/{name}" for name in names],
        "layer_positions": [[0, 0, 120, 80], [10, 20, 30, 30], [70, 10, 40, 40]],
        "canvas_size": [120, 80],
        "preserve_layer_order": False,
        "particle_effects": [{"preset": "confetti"}],
    }


def test_presets_after_one_flag_and_repeated_flags_are_kept_once_in_order(tmp_path, capsys, http, key):
    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    code, result, _ = split(capsys, "--preset", "sparkle_burst", "confetti", "--image", ref, "--out", out,
                            "--provider", "gemini", "--preset", "sparkle_burst", "--preset", "bubbles", "confetti")
    assert code == 0, result
    assert result["presets"] == ["sparkle_burst", "confetti", "bubbles"]
    assert read_request(out)["particle_effects"] == [
        {"preset": "sparkle_burst"}, {"preset": "confetti"}, {"preset": "bubbles"}]


@pytest.mark.parametrize("path", ["provider", "from_layers"])
def test_an_unknown_preset_is_refused_before_the_call_and_any_write(tmp_path, capsys, http, key, path):
    from kiwibeat.presets import particle_preset_ids

    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    source = source_args(path, http, tmp_path)
    code, result, _ = split(capsys, "--image", ref, "--out", out, *source, "--preset", "confetti", "fireworks")
    assert (code, result["error_code"], result["error_stage"]) == (1, "INVALID_REQUEST", "request")
    assert "unknown particle preset 'fireworks'" in result["error_message"]
    assert f"built-in presets: {', '.join(particle_preset_ids())}" in result["error_message"]
    assert http.calls == [] and not out.exists()


@pytest.mark.parametrize("path", ["provider", "from_layers"])
def test_without_preset_the_request_has_no_particle_effects(tmp_path, capsys, http, key, path):
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    code, result, _ = split(capsys, "--image", ref, "--out", out, *source_args(path, http, tmp_path))
    assert code == 0, result
    assert list(result) == RESULT_KEYS
    assert "particle_effects" not in read_request(out)


def test_from_layers_takes_presets_too(tmp_path, capsys, http):
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    layers = full_canvas_layers(tmp_path / "raw")
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--from-layers", *layers,
                            "--preset", "golden_rain", "sparkle_burst")
    assert code == 0, result
    assert http.calls == []
    assert (result["provider"], result["presets"]) == ("local", ["golden_rain", "sparkle_burst"])
    assert read_request(out) == {
        "layer_urls": ["layers/00-background.png", "layers/01-foreground.png"],
        "layer_positions": [[0, 0, 120, 80], [10, 20, 30, 30]],
        "canvas_size": [120, 80],
        "preserve_layer_order": False,
        "particle_effects": [{"preset": "golden_rain"}, {"preset": "sparkle_burst"}],
    }


def test_prepare_takes_a_split_request_with_presets_as_a_particle_request(tmp_path, capsys, http, key):
    from kiwibeat.core.particle_contract import normalize_particle_effects
    from kiwibeat.presets import load_particle_preset

    http.answers.append(FakeResponse(200, gemini_answer(*gemini_layers_2x())))
    ref = reference(tmp_path / "ref.png")
    out = tmp_path / "out"
    code, result, _ = split(capsys, "--image", ref, "--out", out, "--provider", "gemini",
                            "--text", "confetti falls, sparks around the gold block",
                            "--preset", "confetti", "sparkle_burst")
    assert code == 0, result

    code = cli.main(["prepare", "--request", str(out / "request.json"), "--out", str(tmp_path / "ctx")])
    prepared = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 0, prepared
    assert prepared["pipeline"] == "with_particle_effects" and prepared["layers"] == 3
    context = json.loads((tmp_path / "ctx" / "context.json").read_text(encoding="utf-8"))
    assert context["canvas"] == {"width": 120, "height": 80}
    chosen = [load_particle_preset(preset_id) for preset_id in result["presets"]]
    # The presets are expanded and scaled to the split's canvas, and named for convert.
    assert context["particle_effects"] == normalize_particle_effects(
        [preset.particle_effect_for_canvas(120, 80) for preset in chosen])
    assert context["particle_sources"] == [
        {"preset": preset.id, "layer_ids": list(preset.layer_ids)} for preset in chosen]
    assert context["layer_order"]["preserved"] is False
