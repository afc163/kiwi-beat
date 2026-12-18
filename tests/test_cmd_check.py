"""``kiwibeat check`` on hand-written answers: accepted, rejected with the
model diagnostic, soft problems with and without ``--final``, the same result
as ``generate`` for the same answer, and the design-bridge step.

All inputs are built here; the design-bridge is replaced (``kiwibeat.bridge``
monkeypatched) except where a test says otherwise.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from kiwibeat import bridge, cli

from .test_cmd_prepare import (
    ScriptedModel, edit_request, generate, layers_answer, layers_request, prepare, text_answer, text_request,
    write_json,
)


REAL_AVAILABLE = bridge.available


@pytest.fixture(autouse=True)
def no_bridge(monkeypatch):
    """No Node in these tests unless one asks for it."""
    monkeypatch.setattr(bridge, "available", lambda: False)


def check(capsys, ctx: Path, raw: Path, out: Path, *extra):
    code = cli.main(["check", "--context", str(ctx), "--input", str(raw), "--output", str(out), *extra])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1, lines
    return code, json.loads(lines[0])


def prepared(tmp_path, capsys, request: Path):
    out = tmp_path / "ctx"
    code, result = prepare(capsys, request, out)
    assert code == 0, result
    return out, json.loads((out / "context.json").read_text(encoding="utf-8"))


def layers_setup(tmp_path, capsys, **extra):
    request = layers_request(tmp_path, **extra)
    ctx, context = prepared(tmp_path, capsys, request)
    return request, ctx, context, context["request"]["layer_urls"]


# --- accept / reject -------------------------------------------------------------------

def test_check_accepts_a_good_answer_and_never_touches_the_input(tmp_path, capsys):
    _, ctx, context, urls = layers_setup(tmp_path, capsys)
    raw = write_json(tmp_path / "raw.json", layers_answer(urls))
    before = raw.read_bytes()
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result
    assert set(result) == {"ok", "dsl", "pipeline", "warnings", "bridge"}
    assert result["dsl"] == str((tmp_path / "final.json").resolve()) and result["pipeline"] == "with_layer_urls"
    assert result["bridge"] == {"checked": False, "reason": result["bridge"]["reason"]}
    assert "not available" in result["bridge"]["reason"]
    assert raw.read_bytes() == before
    final = json.loads((tmp_path / "final.json").read_text(encoding="utf-8"))
    ids = [layer["id"] for layer in final["layers"]]
    assert "sun__rot" in ids and "sun" not in ids          # the rotation wrapper was applied
    assert final["layers"][-1]["type"] == "text" and "text" in final["layers"][-1]   # nested text block

    # Every run starts from the raw input: the same output again.
    code, again = check(capsys, ctx, raw, tmp_path / "again.json")
    assert code == 0 and again["warnings"] == result["warnings"]
    assert json.loads((tmp_path / "again.json").read_text(encoding="utf-8")) == final
    assert raw.read_bytes() == before


def test_check_rejects_a_structural_error_and_writes_nothing(tmp_path, capsys):
    _, ctx, context, urls = layers_setup(tmp_path, capsys)
    answer = layers_answer(urls)
    del answer["layers"][2]                                  # the sun is dropped
    raw = write_json(tmp_path / "raw.json", answer)
    out = tmp_path / "final.json"
    out.write_text("stale", encoding="utf-8")
    for extra in ((), ("--final",)):
        code, result = check(capsys, ctx, raw, out, *extra)
        assert code == 1 and result["ok"] is False
        assert set(result) >= {"error_code", "error_stage", "retryable", "error_message", "model_feedback", "soft"}
        assert result["error_code"] == "MODEL_DROPPED_LAYERS" and result["retryable"] is True
        assert result["error_stage"] == "result_validation" and result["soft"] is False
        # What generate's retry would send: the dropped input layer by its prompt idx.
        assert "输出漏掉了 1 个输入图层：[2]" in result["model_feedback"]
        assert not out.exists()


def test_check_duplicate_ids_feedback_is_the_validation_retry_text(tmp_path, capsys):
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    answer = layers_answer(urls)
    answer["layers"][1]["id"] = "bg"
    code, result = check(capsys, ctx, write_json(tmp_path / "raw.json", answer), tmp_path / "final.json")
    assert code == 1 and result["error_code"] == "MODEL_RESULT_INVALID" and result["soft"] is False
    assert result["model_feedback"].startswith("上一次生成未通过校验")
    assert "bg" in result["model_feedback"]


def test_check_unparseable_answer_and_fenced_answer(tmp_path, capsys):
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    raw = tmp_path / "raw.json"
    raw.write_text('{"meta": {', encoding="utf-8")
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 1 and result["error_code"] == "MODEL_OUTPUT_INVALID"
    assert "不是完整合法的 JSON" in result["model_feedback"]
    # Parsed as generate parses a model answer: a code fence and a trailing comma are fine.
    text = json.dumps(layers_answer(urls), ensure_ascii=False)
    raw.write_text("```json\n" + text[:-1] + ",}\n```", encoding="utf-8")
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0, result


# --- soft problems ---------------------------------------------------------------------

def _still(answer: dict) -> dict:
    answer = copy.deepcopy(answer)
    for layer in answer["layers"]:
        if layer["id"] == "title":
            layer["position"] = {"a": False, "value": [150, 80, 1]}
        if layer["id"] == "sun":
            layer["rotation"] = {"a": False, "value": [0, 0, 0]}
    return answer


def _crowded(answer: dict) -> dict:
    answer = copy.deepcopy(answer)
    for layer in answer["layers"]:
        if layer["id"] == "sun":       # right on top of the title
            layer["position"] = {"a": False, "value": [150, 80, 2]}
    return answer


@pytest.mark.parametrize("make, code, warning", [
    (_still, "MODEL_RESULT_INVALID", "animation_missing"),
    (_crowded, "MODEL_RESULT_INVALID", "layout_overlap_unresolved"),
])
def test_soft_problem_fails_without_final_and_is_a_warning_with_final(tmp_path, capsys, make, code, warning):
    request, ctx, _, urls = layers_setup(tmp_path, capsys)
    answer = make(layers_answer(urls))
    raw = write_json(tmp_path / "raw.json", answer)
    exit_code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert exit_code == 1 and result["error_code"] == code and result["soft"] is True, result
    assert result["model_feedback"].startswith("上一次生成未通过校验")
    assert not (tmp_path / "final.json").exists()

    exit_code, result = check(capsys, ctx, raw, tmp_path / "final.json", "--final")
    assert exit_code == 0, result
    assert warning in [item["code"] for item in result["warnings"]]
    # The same as generate's last attempt on the same answer.
    model = ScriptedModel(answer)
    out = generate(request, tmp_path, model, validation_retries=0)
    assert json.loads((tmp_path / "final.json").read_text(encoding="utf-8")) == out.dsl
    assert result["warnings"] == out.warnings


def test_layer_order_not_kept_fails_softly_and_final_returns_it_without_the_order(tmp_path, capsys):
    request, ctx, _, urls = layers_setup(tmp_path, capsys)
    answer = layers_answer(urls)
    bg, title, sun, text = answer["layers"]
    # The background and the sun share an animated group, the title (between
    # them in source order) sits outside it: no z edit can keep the order.
    group = {
        "id": "pair", "name": "pair", "type": "null", "width": 300, "height": 400, "time_range": [0, 2],
        "description": {"self": "pair", "composite": "pair"},
        "position": {"a": False, "value": [0, 0, 0]}, "anchor": {"a": False, "value": [0, 0, 0]},
        "rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
        "opacity": {"a": True, "animation": [{"t": [0, 0.5], "start": 0, "end": 1, "easing": [0, 0, 1, 1]}]},
        "children": [dict(bg, parent="pair"), dict(sun, parent="pair")],
    }
    answer["layers"] = [group, title, text]
    raw = write_json(tmp_path / "raw.json", answer)
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 1 and result["soft"] is True and result["error_code"] == "MODEL_RESULT_INVALID", result
    code, final = check(capsys, ctx, raw, tmp_path / "final.json", "--final")
    assert code == 0, final
    assert "layer_order_unresolved" in [item["code"] for item in final["warnings"]]
    out = generate(request, tmp_path, ScriptedModel(answer), validation_retries=0)
    assert json.loads((tmp_path / "final.json").read_text(encoding="utf-8")) == out.dsl
    assert final["warnings"] == out.warnings


# --- the same as generate --------------------------------------------------------------

@pytest.mark.parametrize("kind", ["text_only", "with_layer_urls", "edit_dsl"])
def test_check_result_equals_generate_for_the_same_answer(tmp_path, capsys, kind):
    if kind == "text_only":
        request = text_request(tmp_path)
        ctx, context = prepared(tmp_path, capsys, request)
        answer = text_answer()
    elif kind == "with_layer_urls":
        request, ctx, context, urls = layers_setup(tmp_path, capsys)
        answer = layers_answer(urls)
    else:
        request = edit_request(tmp_path)
        ctx, context = prepared(tmp_path, capsys, request)
        answer = json.loads((ctx / "base_dsl.json").read_text(encoding="utf-8"))
        box = answer["layers"][1]
        box["position"]["animation"][0]["t"] = [0, 1.8]     # slower
        box["asset"]["svg"] = box["asset"]["svg"].replace("#e33", "#00f")   # a redraw is put back
    raw = write_json(tmp_path / "raw.json", answer)
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0 and result["pipeline"] == kind, result

    model = ScriptedModel(answer)
    out = generate(request, tmp_path, model)
    assert len(model.calls) == 1 and out.pipeline.value == kind
    assert json.loads((tmp_path / "final.json").read_text(encoding="utf-8")) == out.dsl
    assert result["warnings"] == out.warnings
    if kind == "edit_dsl":
        assert [w["code"] for w in result["warnings"]] == ["svg_assets_restored"]


def test_check_never_calls_a_model(tmp_path, capsys, monkeypatch):
    from kiwibeat.llm import client

    def forbidden(*args, **kwargs):
        raise AssertionError("model client used")

    for name in ("__init__", "generate_dsl", "generate_text"):
        monkeypatch.setattr(client.LLMClient, name, forbidden)
    monkeypatch.setenv("KIWIBEAT_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("KIWIBEAT_LLM_API_KEY", "sk-never-used-0123456789")
    monkeypatch.setenv("KIWIBEAT_MODEL", "m")
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    code, result = check(capsys, ctx, write_json(tmp_path / "raw.json", layers_answer(urls)),
                         tmp_path / "final.json")
    assert code == 0, result


# --- usage -----------------------------------------------------------------------------

def test_check_usage_errors(tmp_path, capsys):
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    raw = write_json(tmp_path / "raw.json", layers_answer(urls))
    for context_dir, raw_path, out in (
        (tmp_path / "nowhere", raw, tmp_path / "final.json"),
        (ctx, tmp_path / "missing.json", tmp_path / "final.json"),
        (ctx, raw, raw),
    ):
        code, result = check(capsys, context_dir, raw_path, out)
        assert code == 1 and result["error_code"] == "INVALID_REQUEST", result
        assert result["model_feedback"] is None and result["soft"] is False
    assert json.loads(raw.read_text(encoding="utf-8")) == layers_answer(urls)
    with pytest.raises(SystemExit) as caught:
        cli.main(["check", "--context", str(ctx)])
    assert caught.value.code == 2
    capsys.readouterr()


# --- design-bridge ---------------------------------------------------------------------

def test_bridge_errors_fail_the_check_with_a_chinese_diagnostic(tmp_path, capsys, monkeypatch):
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    raw = write_json(tmp_path / "raw.json", layers_answer(urls))
    seen = []
    monkeypatch.setattr(bridge, "available", lambda: True)
    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: seen.append(dsl) or {
        "ok": False, "warnings": [],
        "errors": [{"code": "E_TIME", "path": "layers[1].time_range", "layer_id": "title", "message": "bad range"}],
    })
    code, result = check(capsys, ctx, raw, tmp_path / "final.json", "--final")
    assert code == 1 and result["error_code"] == "MODEL_RESULT_INVALID" and result["soft"] is False
    assert "design-bridge" in result["error_message"] and "E_TIME" in result["error_message"]
    assert result["model_feedback"].startswith("DSL 未通过转换器（design-bridge）的结构校验，共 1 处问题")
    assert "[E_TIME] layers[1].time_range (layer title)：bad range" in result["model_feedback"]
    assert result["bridge"]["checked"] is True and result["bridge"]["errors"][0]["code"] == "E_TIME"
    assert not (tmp_path / "final.json").exists()
    assert [layer["id"] for layer in seen[0]["layers"]][2] == "sun__rot"   # the post-processed DSL


def test_bridge_warnings_are_reported_and_bridge_failures_skip(tmp_path, capsys, monkeypatch):
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    raw = write_json(tmp_path / "raw.json", layers_answer(urls))
    monkeypatch.setattr(bridge, "available", lambda: True)
    warning = {"code": "W_FONT", "path": "layers[3]", "layer_id": "headline", "message": "font fallback"}
    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: {"ok": True, "errors": [], "warnings": [warning]})
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0 and result["bridge"] == {"checked": True, "warnings": [warning]}

    def broken(dsl, **kw):
        raise bridge.BridgeError("node exploded", "internal")

    monkeypatch.setattr(bridge, "validate_dsl", broken)
    code, result = check(capsys, ctx, raw, tmp_path / "final.json")
    assert code == 0 and result["bridge"]["checked"] is False and "node exploded" in result["bridge"]["reason"]

    monkeypatch.setattr(bridge, "validate_dsl", lambda dsl, **kw: pytest.fail("bridge called"))
    code, result = check(capsys, ctx, raw, tmp_path / "final.json", "--no-bridge")
    assert code == 0 and result["bridge"] == {"checked": False, "reason": "skipped (--no-bridge)"}


@pytest.mark.skipif(not REAL_AVAILABLE(), reason="Node or the bridge npm packages are not installed")
def test_real_bridge_accepts_the_checked_answer(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(bridge, "available", REAL_AVAILABLE)
    _, ctx, _, urls = layers_setup(tmp_path, capsys)
    code, result = check(capsys, ctx, write_json(tmp_path / "raw.json", layers_answer(urls)),
                         tmp_path / "final.json")
    assert code == 0, result
    assert result["bridge"]["checked"] is True, result
