"""preserve_layer_order: keep the caller's bottom-to-top layer_urls order."""

from __future__ import annotations

import copy
import hashlib
import json
import logging

import pytest

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.errors import UserAssetError, ValidationError
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.orchestrator import normalize_for_run
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.from_ref_image import FromRefImagePipeline
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.source_layer_order import LayerOrderError
from kiwibeat.core.validators.z_order import initial_z, keep_free_layer_slots, layer_z_snapshot

from . import test_particle_generation as particle_case

URLS = [f"https://cdn.example.test/order{i}.png?v=1" for i in range(3)]
BOXES = [[0, 0, 200, 200], [100, 100, 200, 200], [150, 150, 100, 60]]
ORDER_LINE = "- 保持传入图层顺序：图层列表从底到顶，source_z 越大越靠前"
NO_ORDER_LINE = "不要假设 URL 顺序等同于视觉层级"


# ------------------------------------------------------------------ fixtures


def _lock_metas(boxes, urls=URLS):
    """Enriched metas; the same construction as the probe that recorded LOCKED_USER_PROMPTS."""
    metas = []
    for i, (url, box) in enumerate(zip(urls, boxes)):
        meta = LayerSplitResult(url=url, bbox=tuple(box) if box else None,
                                extra={"canvas_size": [400, 400], "source_index": i, "layer_id": f"s{i}"})
        meta.extra.update(idx=i, image_width=200, image_height=200, aspect_ratio=1.0, summary=f"图层{i}")
        if box:
            meta.extra["start_bbox"] = list(box)
        metas.append(meta)
    return metas


def _static(value):
    return {"a": False, "value": value}


def _image(lid, url, box, z):
    x, y, w, h = box
    return {"id": lid, "name": lid, "type": "layer", "width": w, "height": h,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None,
            "children": [], "position": _static([x, y, z]), "anchor": _static([0, 0, 0]),
            "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1),
            "asset": {"source": "user", "url": url, "format": "", "prompt": ""}}


def _deco(lid, z):
    """A layer the model added on its own (no source index): a text layer, as
    self-drawn SVG decorations are dropped by default (KIWIBEAT_ALLOW_LLM_SVG)."""
    return {"id": lid, "name": lid, "type": "text", "width": 10, "height": 10,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None,
            "children": [], "content": lid, "size": 10, "color": "#FFFFFF", "align": "left",
            "position": _static([50, 50, z]), "anchor": _static([0, 0, 0]), "scale": _static([1, 1, 1]),
            "rotation": _static([0, 0, 0]), "opacity": _static(1)}


def _group(lid, z, children):
    for child in children:
        child["parent"] = lid
    return {"id": lid, "name": lid, "type": "null", "width": 400, "height": 400,
            "description": {"self": lid, "composite": lid}, "time_range": [0, 2], "parent": None,
            "children": children, "position": _static([0, 0, z]), "anchor": _static([0, 0, 0]),
            "scale": _static([1, 1, 1]), "rotation": _static([0, 0, 0]), "opacity": _static(1)}


def _model(zs, *extra, boxes=BOXES, urls=URLS):
    layers = [_image(f"L{i}", url, box or [20 + 120 * i, 20, 100, 100], z)
              for i, (url, box, z) in enumerate(zip(urls, boxes, zs))]
    return {"meta": {"name": "t", "duration": 2, "fps": 30, "width": 400, "height": 400, "loop": True},
            "layers": layers + list(extra)}


def _interleaved(fade=True):
    """L0 and L2 grouped, L1 outside: no z keeps the input order (needs regrouping).

    The group fades in as one, so it is no pure container a requested-order
    flow would dissolve instead (``dissolve_static_groups``); ``fade=False``
    gives the static one."""
    layers = _model([0, 1, 2])["layers"]
    group = _group("pair", 5, [layers[0], layers[2]])
    if fade:
        group["opacity"] = {"a": True, "animation": [{"t": [0, 0.5], "start": [0], "end": [1],
                                                      "easing": [0, 0, 1, 1]}]}
    return {**_model([]), "layers": [group, layers[1]]}


class _LLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_text(self, *args, **kwargs):
        return "asset"

    def generate_dsl(self, system, user, **kwargs):
        self.calls.append((system, user))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


class _FakeLayoutSplitter:  # a splitter that keeps the source layer order (Ming layout), as a plain class
    preserves_source_order = True

    def __init__(self, metas):
        self.metas = metas

    def split(self, url):
        return copy.deepcopy(self.metas)


def _config(tmp_path, retries=0, **overrides):
    overrides.setdefault("motion_check", False)  # fixtures are still pictures
    return AgentConfig(output_root=tmp_path, validation_retries=retries, lottie_image_mode="url", **overrides)


def _run(tmp_path, monkeypatch, responses, *, flag=True, urls=URLS, boxes=BOXES, retries=0, metas=None,
         **overrides):
    metas = metas or _lock_metas(boxes, urls)
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    cfg = _config(tmp_path, retries, **overrides)
    llm = _LLM(responses)
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, run_id="order-test", debug=False)
    inp = AgentInput(text="做个动效", layer_urls=list(urls), layer_positions=[list(b) if b else None for b in boxes],
                     canvas_size=(400, 400), preserve_layer_order=flag)
    return WithLayerUrlsPipeline().run(inp, deps), llm


def _events(caplog, name):
    out = []
    for record in caplog.records:
        try:
            payload = json.loads(record.getMessage())
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("event") == name:
            out.append(payload)
    return out


def _front_to_back(out):
    return [layer["nm"] for layer in json.loads(out.lottie_json)["layers"]]


def _zs(dsl):
    return {layer["id"]: initial_z(layer) for layer in dsl["layers"]}


# ------------------------------------------------------- prompts and locks

# sha256 of the first user message, recorded with the code before
# preserve_layer_order existed, on the same fixed requests.
LOCKED_USER_PROMPTS = {
    "layers": "d8d78deb3bbd6b2c0a425fb2703e0f40937784f81f94410736f42c7777ea2ff0",
    "layers_free": "3847a7798f068cd52fc7f56f30dbc07d6035a6578faee3d5807172e29d9f305f",
    "ming": "cd4ae2076b4aa80119adb62287911adc6fa8616018bddfc307998933e1c25ea0",
    "particle": "df919b6f136d52e586ccab857f36bdd729c7485ccc83420bbcb6c5f60cebac03",
}


def _first_user_message(tmp_path, monkeypatch, kind, flag, **config):
    # The locks are the KIWIBEAT_ALLOW_LLM_SVG=1 text: the SVG ban rewords the
    # "added decoration" lines of the user message (test_no_llm_svg.py).
    config.setdefault("allow_llm_svg", True)
    metas = _lock_metas([None, None, None] if kind == "layers_free" else BOXES)
    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    cfg = AgentConfig(output_root=tmp_path, validation_retries=0, motion_check=False, **config)
    llm = _LLM([RuntimeError("stop")])
    deps = PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, splitter=_FakeLayoutSplitter(metas),
                        run_id="lock", debug=False)
    kwargs = {} if flag is None else {"preserve_layer_order": flag}
    inp = AgentInput(text="做个动效", layer_urls=list(URLS), canvas_size=(400, 400),
                     output_format=OutputFormat.IR, **kwargs)
    with pytest.raises(RuntimeError, match="stop"):
        if kind == "ming":
            FromRefImagePipeline().run(AgentInput(text="做个动效", ref_image_url="https://x.test/ref.png",
                                                  use_ref_splitter=True, output_format=OutputFormat.IR,
                                                  **kwargs), deps)
        elif kind == "particle":
            inp.particle_effects = particle_case._particle_effects()
            WithParticleEffectsPipeline().run(inp, deps)
        else:
            WithLayerUrlsPipeline().run(inp, deps)
    return llm.calls[0][1]


@pytest.mark.parametrize("kind", sorted(LOCKED_USER_PROMPTS))
def test_prompt_is_byte_identical_with_the_flag_off(tmp_path, monkeypatch, kind):
    user = _first_user_message(tmp_path, monkeypatch, kind, False)
    assert hashlib.sha256(user.encode()).hexdigest() == LOCKED_USER_PROMPTS[kind]


@pytest.mark.parametrize("kind", ["layers", "layers_free", "particle"])
def test_omitted_flag_reads_as_true(tmp_path, monkeypatch, kind):
    # On by default: omitting the field is the same request as true.
    omitted = _first_user_message(tmp_path, monkeypatch, kind, None)
    assert omitted == _first_user_message(tmp_path, monkeypatch, kind, True)
    assert ORDER_LINE in omitted and hashlib.sha256(omitted.encode()).hexdigest() != LOCKED_USER_PROMPTS[kind]


@pytest.mark.parametrize("kind", sorted(LOCKED_USER_PROMPTS))
@pytest.mark.parametrize("flag", [None, True])
def test_config_switch_off_restores_the_pre_feature_prompt(tmp_path, monkeypatch, kind, flag):
    user = _first_user_message(tmp_path, monkeypatch, kind, flag, preserve_layer_order=False)
    assert hashlib.sha256(user.encode()).hexdigest() == LOCKED_USER_PROMPTS[kind]


@pytest.mark.parametrize("flag", [None, True])
def test_ming_prompt_is_unchanged_and_ignores_the_request_field(tmp_path, monkeypatch, flag):
    user = _first_user_message(tmp_path, monkeypatch, "ming", flag)
    assert hashlib.sha256(user.encode()).hexdigest() == LOCKED_USER_PROMPTS["ming"]
    assert "这些图层来自 Ming 拆图" in user and ORDER_LINE not in user


def test_flag_prompt_has_neutral_order_lines_and_no_ming_layout_lines(tmp_path, monkeypatch):
    user = _first_user_message(tmp_path, monkeypatch, "layers", True)
    for idx in range(3):
        assert f"source_z={idx} (只读)" in user
    assert ORDER_LINE in user and "组内传入图层仍使用各自 source_z" in user
    assert "传入图层之间的 Z 层级按 source_z" in user
    assert NO_ORDER_LINE not in user and "Z 层级按视觉角色决定而不是按 URL 顺序决定" not in user
    assert "Ming" not in user and "text_group" not in user
    # Ming-only layout and hidden-wait lines stay out.
    for source_layout_only in ("默认保持 start_bbox 原始布局", "等待期间 opacity=0", "opacity 按 0→1→0"):
        assert source_layout_only not in user


# ------------------------------------------------------------ with_layer_urls


@pytest.mark.parametrize("urls, expected", [(URLS, [0, 1, 2]), ([URLS[0], URLS[0], URLS[2]], [None] * 3)])
def test_enrichment_log_reports_the_decided_order(tmp_path, monkeypatch, caplog, urls, expected):
    monkeypatch.setattr("kiwibeat.pipelines.with_layer_urls._read_image_size", lambda *_a, **_k: (200, 200))
    cfg = _config(tmp_path)
    deps = PipelineDeps(llm=_LLM([RuntimeError("stop")]), prompts=PromptRegistry(cfg), config=cfg,
                        run_id="order-test", debug=False)
    inp = AgentInput(text="t", layer_urls=list(urls), layer_positions=[list(b) for b in BOXES],
                     preserve_layer_order=True)
    with caplog.at_level(logging.INFO), pytest.raises(RuntimeError):
        WithLayerUrlsPipeline().run(inp, deps)
    events = _events(caplog, "layer_enrichment_completed")
    assert [e.get("source_z") for e in events] == expected  # None fields are not logged
    assert [e["preserve_source_order"] for e in events] == [expected[0] is not None] * 3


def test_switch_reads_the_environment(monkeypatch):
    monkeypatch.setattr("kiwibeat.config._load_llm_provider", lambda: None)
    monkeypatch.delenv("KIWIBEAT_PRESERVE_LAYER_ORDER", raising=False)
    assert load_config().preserve_layer_order and AgentConfig().preserve_layer_order
    monkeypatch.setenv("KIWIBEAT_PRESERVE_LAYER_ORDER", "0")
    assert not load_config().preserve_layer_order


def test_dropped_layers_still_fail_as_without_the_flag(tmp_path, monkeypatch):
    dropped = _model([0, 1, 2])
    dropped["layers"].pop()
    for flag in (True, False):
        with pytest.raises(UserAssetError) as caught:
            _run(tmp_path / str(flag), monkeypatch, [dropped], flag=flag)
        assert caught.value.missing_count == 1


def test_unusable_last_answer_raises_its_own_error_not_the_order_error(tmp_path, monkeypatch):
    broken = _model([0, 1, 2])
    broken["layers"][1]["position"]["value"] = [100, 100]  # no z: the restore cannot bind it
    with pytest.raises(ValidationError) as plain:
        _run(tmp_path / "plain", monkeypatch, [broken], flag=False)
    with pytest.raises(ValidationError) as flagged:
        _run(tmp_path, monkeypatch, [broken])
    assert not isinstance(flagged.value, LayerOrderError)
    assert str(flagged.value) == str(plain.value)


def test_regenerate_with_urls_from_the_base_drops_the_flag():
    base = _model([0, 1, 2])
    inp = AgentInput(text="t", edit_instruction="再来一次", base_dsl=base, regenerate=True,
                     preserve_layer_order=True)
    assert normalize_for_run(inp).preserve_layer_order is False
    # Omitted (on by default) is dropped alike.
    inp = AgentInput(text="t", edit_instruction="再来一次", base_dsl=base, regenerate=True)
    assert normalize_for_run(inp).preserve_layer_order is False
    inp = AgentInput(text="t", edit_instruction="再来一次", base_dsl=base, regenerate=True,
                     layer_urls=list(URLS), preserve_layer_order=True)
    assert normalize_for_run(inp).preserve_layer_order is True


# ------------------------------------------------------- particle pipeline


def _particle_run(tmp_path, monkeypatch, model, *, flag=True, retries=0):
    product, card = "https://example.com/product.png", "https://example.com/card.png"
    metas = [LayerSplitResult(url=card), LayerSplitResult(url=product)]
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    llm = particle_case._StubLLM([model])
    out = WithParticleEffectsPipeline().run(AgentInput(
        text="加金币爆发", layer_urls=[card, product], canvas_size=(400, 400), output_format=OutputFormat.IR,
        particle_effects=particle_case._particle_effects(), preserve_layer_order=flag,
    ), particle_case._deps(tmp_path, llm, retries=retries))
    return out, llm


def _particle_model(card_z, product_z, particle_z):
    model = particle_case._model_dsl("https://example.com/product.png")
    product, particle = model["layers"]
    card = copy.deepcopy(product)
    card.update(id="card", name="卡片")
    card["asset"] = dict(card["asset"], url="https://example.com/card.png")
    card["position"] = _static([200, 330, card_z])
    product["position"]["value"][2] = product_z
    particle["position"]["value"][2] = particle_z
    model["layers"] = [card, product, particle]
    return model


# ---------------------------------------------------------- slot rule (unit)


def _flat(*layers):
    return {"layers": list(layers)}


def _l(lid, z, **extra):
    return {"id": lid, "type": "layer", "position": _static([0, 0, z]), **extra}


def _restore(dsl, new_z):
    for layer in dsl["layers"]:
        if layer["id"] in new_z:
            layer["position"]["value"][2] = new_z[layer["id"]]


def _rows(*ids):
    return [{"layer_id": lid} for lid in ids]


def test_slot_rule_is_a_no_op_when_the_model_used_the_source_z():
    dsl = _flat(_l("bg", -1), _l("A", 0), _l("deco", 0.5), _l("B", 1), _l("C", 2), _l("title", 3))
    before = layer_z_snapshot(dsl)
    expected = copy.deepcopy(dsl)
    assert keep_free_layer_slots(dsl, _rows("A", "B", "C"), before) == []
    assert dsl == expected


def test_slot_rule_keeps_bottom_top_and_on_layer_places():
    # Model order B, A, C (bottom to top); restored order A, B, C.
    dsl = _flat(_l("bg", -1), _l("B", 0), _l("A", 1), _l("on_a", 1.5), _l("C", 2), _l("title", 3))
    before = layer_z_snapshot(dsl)
    _restore(dsl, {"A": 0, "B": 1, "C": 2})
    changes = keep_free_layer_slots(dsl, _rows("A", "B", "C"), before)
    assert [row["layer_id"] for row in changes] == ["on_a"]
    zs = _zs(dsl)
    assert zs["bg"] == -1 and zs["title"] == 3 and 0 < zs["on_a"] < 1


def test_slot_rule_moves_a_model_frame_background_below_and_keeps_equal_z_equal():
    dsl = _flat(_l("A", 10), _l("B", 11), _l("bg", 5), _l("p1", 10.5), _l("p2", 10.5))
    before = layer_z_snapshot(dsl)
    _restore(dsl, {"A": 0, "B": 1})
    keep_free_layer_slots(dsl, _rows("A", "B"), before)
    zs = _zs(dsl)
    assert zs["bg"] < 0
    assert 0 < zs["p1"] == zs["p2"] < 1


def test_slot_rule_shifts_animated_z_and_skips_groups_with_sources():
    animated = _l("glow", 0)
    animated["position"] = {"a": True, "animation": [
        {"t": [0, 1], "start": [0, 0, 5], "end": [0, 0, 6], "easing": [0, 0, 1, 1]}]}
    inner_a, inner_b = _l("A", 3), _l("B", 4)
    group = {"id": "g", "type": "null", "position": _static([0, 0, 4]), "children": [inner_a, inner_b]}
    dsl = _flat(_l("C", 0), group, animated)
    before = layer_z_snapshot(dsl)
    # Restored: C on top, the group below it.
    _restore(dsl, {"C": 2})
    inner_a["position"]["value"][2], inner_b["position"]["value"][2] = 0, 1
    group["position"]["value"][2] = 1
    keep_free_layer_slots(dsl, _rows("A", "B", "C"), before)
    # glow was above everything: it stays above C, with the curve shifted alike.
    curve = animated["position"]["animation"][0]
    assert curve["start"][2] > 2 and curve["end"][2] - curve["start"][2] == pytest.approx(1)
    assert group["position"]["value"][2] == 1


# ---------------------------------------------------------- request parsing


