"""design-bridge compatibility (``kiwibeat.core.bridge_compat``): the rewrites,
the switch, the step at the end of every pipeline, and, where Node and the
bridge packages are installed, design-bridge's own verdict before and after.

All DSLs are tiny and built here.
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

import pytest

from kiwibeat import bridge, cli
from kiwibeat.config import load_config
from kiwibeat.core.bridge_compat import apply_bridge_compat, normalize_for_bridge
from kiwibeat.core.local_files import path_to_file_url
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.pipelines import with_layer_urls as wlu
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.edit_dsl import EditDslPipeline
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.prompts.registry import PromptRegistry

from .conftest import stub_config
from .test_cmd_prepare import draw_images, image_layer, moving, prepare, write_json

REAL_BRIDGE = bridge.available()
needs_bridge = pytest.mark.skipif(not REAL_BRIDGE, reason="Node or the bridge npm packages are not installed")

STATIC = {"rotation": {"a": False, "value": [0, 0, 0]}, "scale": {"a": False, "value": [1, 1, 1]},
          "anchor": {"a": False, "value": [20, 10, 0]}, "opacity": {"a": False, "value": 1}}
# The shape in design-bridge's own form (never rewritten here).
SHAPE = {"type": 2, "shape": "Cone", "arcMode": 0, "angle": 20, "radius": 0.5, "arc": 180}


def _picture(layer_id="pic", *, source="user", url="https://example.com/compat/pic.png", **extra) -> dict:
    layer = {
        "id": layer_id, "name": layer_id, "type": "layer", "width": 40, "height": 20, "time_range": [0, 2],
        "description": {"self": layer_id, "composite": layer_id},
        "asset": {"url": url, "source": source, "format": "", "prompt": ""},
        "position": {"a": True, "animation": [{"t": [0, 1], "start": [20, 10, 0], "end": [120, 60, 0],
                                               "easing": [0.42, 0, 0.58, 1]}]},
        **copy.deepcopy(STATIC),
    }
    layer.update(extra)
    return layer


def _sparks(layer_id="sparks", *, bursts=None, max_count=30, z=1) -> dict:
    return {
        "id": layer_id, "name": layer_id, "type": "particle", "width": 100, "height": 50,
        "description": {"self": "sparks", "composite": "sparks"},
        "position": {"a": False, "value": [100, 50, z]},
        "particle": {
            "shape": copy.deepcopy(SHAPE),
            "options": {"maxCount": max_count, "startLifetime": [0, 1.5]},
            "emission": {"rateOverTime": [0, 0],
                         "bursts": bursts if bursts is not None else [{"time": 0, "count": 10, "cycles": 1, "interval": 0}]},
        },
    }


def _dsl(*layers, duration=2) -> dict:
    return {"meta": {"name": "compat", "duration": duration, "fps": 30, "width": 200, "height": 100, "loop": True},
            "layers": list(layers)}


def _rules(rows):
    return [(row["rule"], row["layer_id"], row["path"]) for row in rows]


# --- retrieved assets ------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["https://example.com/a.png", "http://example.com/a.png?x=1", "HTTPS://example.com/a"])
def test_retrieved_asset_with_an_http_url_becomes_user(url):
    dsl = _dsl(_picture(source="retrieved", url=url))
    rows = normalize_for_bridge(dsl)
    assert dsl["layers"][0]["asset"]["source"] == "user"
    assert dsl["layers"][0]["asset"]["url"] == url
    assert rows == [{"rule": "retrieved_source", "layer_id": "pic", "path": "asset.source",
                     "from": "retrieved", "to": "user"}]


def test_retrieved_assets_are_found_in_groups():
    child = _picture("child", source="retrieved", parent="group")
    group = _picture("group", children=[child])
    group.update(type="null")
    del group["asset"]
    dsl = _dsl(group)
    assert _rules(normalize_for_bridge(dsl)) == [("retrieved_source", "child", "asset.source")]
    assert dsl["layers"][0]["children"][0]["asset"]["source"] == "user"


@pytest.mark.parametrize("url", ["", "file:///tmp/a.png", "data:image/png;base64,AAAA", "https:///a.png",
                                 "https://example.com/a b.png", None])
def test_retrieved_asset_without_an_http_url_is_left_and_reported(url):
    dsl = _dsl(_picture(source="retrieved", url=url))
    before = copy.deepcopy(dsl)
    rows = normalize_for_bridge(dsl)
    assert dsl == before
    assert rows == [{"rule": "retrieved_source", "layer_id": "pic", "path": "asset.url", "value": url,
                     "skipped": "not_an_http_url"}]


def test_retrieved_assets_stay_with_a_retrieval_hook_and_other_sources_never_change():
    dsl = _dsl(_picture("a", source="retrieved"), _picture("b"), _picture("c", source="llm_svg"))
    before = copy.deepcopy(dsl)
    assert normalize_for_bridge(dsl, keep_retrieved=True) == []
    assert dsl == before
    assert _rules(normalize_for_bridge(dsl)) == [("retrieved_source", "a", "asset.source")]
    assert [layer["asset"]["source"] for layer in dsl["layers"]] == ["user", "user", "llm_svg"]


# --- particle numbers --------------------------------------------------------------------

def test_numeric_strings_in_particle_fields_become_numbers():
    sparks = _sparks(bursts=[{"time": "0.5", "count": "10", "cycles": "1", "interval": " 0 "}], max_count="30")
    sparks.update(width="100", height="50.5")
    sparks["position"]["value"] = ["100", 50, "1"]
    sparks["particle"]["options"]["startLifetime"] = ["4", ["1", "2.5"]]
    sparks["particle"]["emission"]["rateOverTime"] = ["0", "5"]
    dsl = _dsl(sparks)
    rows = normalize_for_bridge(dsl)
    layer = dsl["layers"][0]
    particle = layer["particle"]
    assert particle["emission"]["bursts"] == [{"time": 0.5, "count": 10, "cycles": 1, "interval": 0}]
    assert particle["options"] == {"maxCount": 30, "startLifetime": [4, [1, 2.5]]}
    assert particle["emission"]["rateOverTime"] == [0, 5]
    assert (layer["width"], layer["height"], layer["position"]["value"]) == (100, 50.5, [100, 50, 1])
    for value in (particle["emission"]["bursts"][0]["count"], particle["options"]["maxCount"],
                  particle["options"]["startLifetime"][0]):
        assert type(value) is int
    assert {row["rule"] for row in rows} == {"numeric_string"}
    assert ("numeric_string", "sparks", "particle.emission.bursts[0].count") in _rules(rows)
    assert {"rule": "numeric_string", "layer_id": "sparks", "path": "particle.options.maxCount",
            "from": "30", "to": 30} in rows
    assert len(rows) == 14          # width, height, 2 position, maxCount, 3 + 2 expression, 4 burst


def test_integral_decimals_are_integers_only_in_integer_fields():
    sparks = _sparks(bursts=[{"time": "1.0", "count": "10.0", "cycles": "2.0", "interval": "1e-1"}],
                     max_count="2e1")
    dsl = _dsl(sparks)
    normalize_for_bridge(dsl)
    burst = dsl["layers"][0]["particle"]["emission"]["bursts"][0]
    assert burst == {"time": 1.0, "count": 10, "cycles": 2, "interval": 0.1}
    assert type(burst["time"]) is float and type(burst["count"]) is int and type(burst["cycles"]) is int
    assert dsl["layers"][0]["particle"]["options"]["maxCount"] == 20


@pytest.mark.parametrize("text", ["ten", "", "nan", "inf", "1e999", "0x10", "1_000", "1,5"])
def test_strings_that_are_not_decimal_numbers_are_left_and_reported(text):
    dsl = _dsl(_sparks(bursts=[{"time": 0, "count": text, "cycles": 1, "interval": 0}]))
    rows = normalize_for_bridge(dsl)
    assert dsl["layers"][0]["particle"]["emission"]["bursts"][0]["count"] == text
    assert rows == [{"rule": "numeric_string", "layer_id": "sparks", "path": "particle.emission.bursts[0].count",
                     "value": text, "skipped": "not_a_number"}]


def test_shape_and_ordinary_layers_are_never_touched():
    sparks = _sparks()
    sparks["particle"]["shape"] = {"type": "2", "shape": "Cone", "radius": "0.5", "arc": "180"}
    picture = _picture()
    picture["width"] = "40"
    dsl = _dsl(picture, sparks)
    before = copy.deepcopy(dsl)
    assert normalize_for_bridge(dsl) == []
    assert dsl == before


# --- repeating bursts --------------------------------------------------------------------

@pytest.mark.parametrize("burst, before", [
    ({"time": 0, "count": 5, "cycles": 0, "interval": 0}, 0),
    ({"time": 0, "count": 5, "cycles": 3, "interval": 0}, 0),
    ({"time": 0, "count": 5, "cycles": 3}, None),
    ({"time": 0, "count": 5}, None),                                     # cycles missing = until the end
    ({"time": 0, "count": 5, "cycles": 0, "interval": None}, None),
    ({"time": 0, "count": 5, "cycles": "0", "interval": "0"}, 0),        # strings first, then the interval
])
def test_a_repeating_burst_without_an_interval_fires_every_second(burst, before):
    dsl = _dsl(_sparks(bursts=[burst]))
    rows = normalize_for_bridge(dsl)
    out = dsl["layers"][0]["particle"]["emission"]["bursts"][0]
    assert out["interval"] == 1 and type(out["interval"]) is int
    assert {"rule": "burst_interval", "layer_id": "sparks", "path": "particle.emission.bursts[0].interval",
            "from": before, "to": 1} in rows


@pytest.mark.parametrize("burst", [
    {"time": 0, "count": 5, "cycles": 1, "interval": 0},                 # fires once: the interval is unused
    {"time": 0, "count": 5, "cycles": 1},
    {"time": 0, "count": 5, "cycles": 0, "interval": 0.25},
    {"time": 0, "count": 5, "cycles": 4, "interval": 2},
])
def test_single_bursts_and_set_intervals_are_kept(burst):
    dsl = _dsl(_sparks(bursts=[copy.deepcopy(burst)]))
    assert normalize_for_bridge(dsl) == []
    assert dsl["layers"][0]["particle"]["emission"]["bursts"] == [burst]


def test_a_negative_interval_is_left_and_reported():
    dsl = _dsl(_sparks(bursts=[{"time": 0, "count": 5, "cycles": 0, "interval": -1}]))
    rows = normalize_for_bridge(dsl)
    assert dsl["layers"][0]["particle"]["emission"]["bursts"][0]["interval"] == -1
    assert rows == [{"rule": "burst_interval", "layer_id": "sparks", "path": "particle.emission.bursts[0].interval",
                     "value": -1, "skipped": "not_a_positive_number"}]


def test_particles_inside_a_wrapper_are_normalized_and_a_second_pass_changes_nothing():
    inner = _sparks(bursts=[{"time": "0", "count": "4", "cycles": 0, "interval": 0}])
    inner["parent"] = "sparks_wrap"
    wrapper = {"id": "sparks_wrap", "name": "sparks", "type": "null", "width": 100, "height": 50,
               "description": {"self": "sparks", "composite": "sparks"}, "time_range": [0, 2],
               "position": {"a": False, "value": [0, 0, 1]}, **copy.deepcopy(STATIC), "children": [inner]}
    dsl = _dsl(wrapper)
    rows = normalize_for_bridge(dsl)
    assert dsl["layers"][0]["children"][0]["particle"]["emission"]["bursts"] == [
        {"time": 0, "count": 4, "cycles": 0, "interval": 1}]
    assert [row["rule"] for row in rows] == ["numeric_string", "numeric_string", "burst_interval"]
    again = copy.deepcopy(dsl)
    assert normalize_for_bridge(again) == [] and again == dsl


# --- the step and its switch ---------------------------------------------------------------

class _Deps:
    def __init__(self, *, compat=True, resolver=None):
        self.config = stub_config(bridge_compat=compat)
        self.asset_resolver = resolver


def test_the_switch_reads_kiwibeat_bridge_compat(monkeypatch):
    assert load_config().bridge_compat is True
    for value, expected in (("0", False), ("false", False), ("off", False), ("1", True)):
        monkeypatch.setenv("KIWIBEAT_BRIDGE_COMPAT", value)
        assert load_config().bridge_compat is expected


def test_the_step_logs_one_event_and_is_off_with_the_switch(caplog):
    dsl = _dsl(_picture(source="retrieved"), _sparks(bursts=[{"time": 0, "count": "3", "cycles": 0}]))
    logs = []
    off = copy.deepcopy(dsl)
    assert apply_bridge_compat(off, _Deps(compat=False), logs, trace_id="t", pipeline="p") == []
    assert off == dsl and logs == []

    with caplog.at_level(logging.INFO, logger="kiwibeat.core.bridge_compat"):
        rows = apply_bridge_compat(dsl, _Deps(), logs, trace_id="t", pipeline="p")
    assert [row["rule"] for row in rows] == ["retrieved_source", "numeric_string", "burst_interval"]
    events = [json.loads(record.getMessage()) for record in caplog.records]
    assert [event["event"] for event in events] == ["bridge_compat_normalized"]
    assert events[0]["count"] == 3 and "skipped" not in events[0]
    assert caplog.records[0].levelno == logging.INFO
    assert logs == ["  design-bridge compatibility: 3 change(s)"]


def test_the_step_keeps_retrieved_with_a_hook_and_warns_in_the_log_about_what_it_left(caplog):
    dsl = _dsl(_picture(source="retrieved"), _picture("b", source="retrieved", url="file:///tmp/b.png"))
    with caplog.at_level(logging.INFO, logger="kiwibeat.core.bridge_compat"):
        assert apply_bridge_compat(dsl, _Deps(resolver=lambda dsl, **kw: []), [], trace_id="t",
                                   pipeline="p") == []
        assert dsl["layers"][0]["asset"]["source"] == "retrieved"
        rows = apply_bridge_compat(dsl, _Deps(), [], trace_id="t", pipeline="p")
    assert [row.get("skipped") for row in rows] == [None, "not_an_http_url"]
    [record] = caplog.records
    event = json.loads(record.getMessage())
    assert record.levelno == logging.WARNING and event["skipped_count"] == 1 and event["count"] == 1


# --- in the pipelines (no Node) ----------------------------------------------------------------

def _particle_effects(bursts) -> list:
    layer = _sparks(bursts=bursts, max_count="30")
    return [{
        "motion_profile": {"behavior_summary": "sparks burst", "entry_side": "centre",
                           "motion_direction": "outward", "motion_scope": "around the centre",
                           "emission_pattern": "source_defined"},
        "particle_layers": [layer],
    }]


class _Model:
    def __init__(self, *answers):
        self.answers = [copy.deepcopy(answer) for answer in answers]
        self.calls = 0

    def generate_dsl(self, system_prompt, user_message, **kwargs):
        self.calls += 1
        return self.answers.pop(0)


def _particle_run(tmp_path, monkeypatch, *, compat=True):
    url = "https://example.com/compat/product.png"
    bursts = [{"time": "0", "count": "10", "cycles": 0, "interval": "0"}]
    effects = _particle_effects(bursts)
    answer = _dsl(_picture("product", url=url, anchor={"a": False, "value": [20, 10, 0]}),
                  copy.deepcopy(effects[0]["particle_layers"][0]), duration=2)
    answer["meta"].update(width=200, height=100)
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: [LayerSplitResult(url=url)])
    cfg = stub_config(output_root=tmp_path / "out", validation_retries=0, bridge_compat=compat)
    deps = PipelineDeps(llm=_Model(answer), prompts=PromptRegistry(cfg), config=cfg)
    return WithParticleEffectsPipeline().run(AgentInput(
        text="sparks around the product", layer_urls=[url], canvas_size=(200, 100), duration_hint=2,
        output_format=OutputFormat.IR, particle_effects=effects,
    ), deps)


def test_particle_pipeline_output_is_normalized_after_the_contract_checks(tmp_path, monkeypatch):
    out = _particle_run(tmp_path, monkeypatch)
    [particle] = [layer for layer in out.dsl["layers"] if layer["type"] == "particle"]
    assert particle["particle"]["emission"]["bursts"] == [{"time": 0, "count": 10, "cycles": 0, "interval": 1}]
    assert particle["particle"]["options"]["maxCount"] == 30
    assert particle["particle"]["shape"] == SHAPE

    # Off: the contract's output as it was (the source literals are kept).
    off = _particle_run(tmp_path / "off", monkeypatch, compat=False)
    [particle] = [layer for layer in off.dsl["layers"] if layer["type"] == "particle"]
    assert particle["particle"]["emission"]["bursts"] == [{"time": "0", "count": "10", "cycles": 0, "interval": "0"}]


def _edit_base(images: dict) -> dict:
    """An edit base needing every rewrite: a retrieved image, a particle with
    string numbers and a repeating burst without an interval."""
    photo = image_layer("photo", "https://example.com/compat/photo.png", 40, 40,
                        moving([20, 20, 1], [200, 300, 1]), anchor=(20, 20, 0))
    photo["asset"] = {"url": "https://example.com/compat/photo.png", "source": "retrieved", "format": "",
                      "prompt": ""}
    sparks = _sparks(bursts=[{"time": "0", "count": "10", "cycles": 0, "interval": 0}], max_count="30", z=2)
    sparks["position"]["value"] = [150, 200, 2]
    return {
        "meta": {"name": "base", "duration": 2, "fps": 30, "width": 300, "height": 400, "loop": True},
        "layers": [image_layer("bg", path_to_file_url(images["bg"]), 300, 400, {"a": False, "value": [0, 0, 0]}),
                   photo, sparks],
    }


def test_edit_pipeline_output_is_normalized(tmp_path):
    base = _edit_base(draw_images(tmp_path / "art"))
    cfg = stub_config(output_root=tmp_path / "out", validation_retries=0)
    model = _Model(base)
    out = EditDslPipeline().run(AgentInput(text="", edit_instruction="keep it", base_dsl=copy.deepcopy(base)),
                                PipelineDeps(llm=model, prompts=PromptRegistry(cfg), config=cfg))
    layers = {layer["id"]: layer for layer in out.dsl["layers"]}
    assert layers["photo"]["asset"]["source"] == "user"
    assert layers["sparks"]["particle"]["emission"]["bursts"] == [{"time": 0, "count": 10, "cycles": 0, "interval": 1}]
    assert layers["sparks"]["particle"]["options"]["maxCount"] == 30


# --- design-bridge itself ---------------------------------------------------------------------

def _bridge_codes(dsl) -> list:
    result = bridge.validate_dsl(dsl)
    return sorted({issue["code"] for issue in result["errors"]})


@needs_bridge
@pytest.mark.parametrize("name, dsl, codes", [
    ("retrieved", _dsl(_picture(source="retrieved")), ["A004"]),
    ("repeating burst", _dsl(_sparks(bursts=[{"time": 0, "count": 5, "cycles": 0, "interval": 0}])), ["PT004"]),
    ("numeric strings", _dsl(_sparks(bursts=[{"time": "0", "count": "5", "cycles": "1", "interval": "0"}],
                                     max_count="30")), ["PT004", "PT007"]),
])
def test_design_bridge_rejects_these_before_and_accepts_them_after(name, dsl, codes):
    assert _bridge_codes(dsl) == codes, name
    assert normalize_for_bridge(dsl)
    result = bridge.validate_dsl(dsl)
    assert result["ok"] is True and result["errors"] == [], (name, result)


@needs_bridge
def test_check_sends_the_normalized_dsl_to_design_bridge(tmp_path, capsys, monkeypatch):
    """``kiwibeat check`` on an edit whose base needs every rewrite: accepted by
    the real design-bridge with the step, rejected without it."""
    def offline(url, **kwargs):
        raise OSError("no network in tests")

    monkeypatch.setattr(wlu, "_read_image_size", offline)    # prepare copies the base's http image
    base = _edit_base(draw_images(tmp_path / "art"))
    request = write_json(tmp_path / "edit.json", {"edit_instruction": "keep it", "base_dsl": base})
    code, prepared = prepare(capsys, request, tmp_path / "ctx")
    assert code == 0, prepared
    raw = tmp_path / "raw.json"
    raw.write_text((tmp_path / "ctx" / "base_dsl.json").read_text(encoding="utf-8"), encoding="utf-8")

    def check(out: Path):
        code = cli.main(["check", "--context", str(tmp_path / "ctx"), "--input", str(raw), "--output", str(out)])
        lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
        return code, json.loads(lines[-1])

    code, result = check(tmp_path / "final.json")
    assert code == 0, result
    assert result["bridge"]["checked"] is True, result
    final = json.loads((tmp_path / "final.json").read_text(encoding="utf-8"))
    layers = {layer["id"]: layer for layer in final["layers"]}
    assert layers["photo"]["asset"]["source"] == "user"
    assert layers["sparks"]["particle"]["emission"]["bursts"][0] == {"time": 0, "count": 10, "cycles": 0,
                                                                     "interval": 1}

    # The switch is fixed when the context is prepared: prepare again with it off.
    monkeypatch.setenv("KIWIBEAT_BRIDGE_COMPAT", "0")
    code, prepared = prepare(capsys, request, tmp_path / "ctx")
    assert code == 0, prepared
    monkeypatch.delenv("KIWIBEAT_BRIDGE_COMPAT")
    code, result = check(tmp_path / "final_off.json")
    assert code == 1 and result["error_code"] == "MODEL_RESULT_INVALID", result
    errors = result["bridge"]["errors"]
    assert {issue["code"] for issue in errors} == {"A004", "PT004", "PT007"}
    assert {issue["path"] for issue in errors} >= {
        "layers[1].asset.source", "layers[2].particle.options.maxCount",
        "layers[2].particle.emission.bursts[0].interval"}
    assert not (tmp_path / "final_off.json").exists()
