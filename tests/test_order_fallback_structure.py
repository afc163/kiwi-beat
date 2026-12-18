"""preserve_layer_order fallbacks never launder structural errors, name their reason by
the last attempt's failure, and see interleaved groups without a converter.

Every test drives the pipeline's attempt loop with a scripted model and no
converter (the default).
"""
from __future__ import annotations

import copy
import logging

import pytest

from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import ValidationError
from kiwibeat.core.types import AgentInput, LayerSplitResult, OutputFormat
from kiwibeat.core.validators.source_layer_order import LayerOrderError
from kiwibeat.pipelines.with_particle_effects import WithParticleEffectsPipeline

from . import test_particle_generation as particle_case
from . import test_preserve_layer_order as order_case


def _order_warnings(out):
    return [w for w in out.warnings if w["code"] == "layer_order_unresolved"]


def _duplicate_ids():
    """Every source present and in order, but two layers share an id."""
    dsl = order_case._model([0, 1, 2])
    dsl["layers"][2]["id"] = dsl["layers"][1]["id"]
    return dsl


# ------------------------------------------------- duplicate ids (item 2)


def test_duplicate_ids_on_every_attempt_fail_instead_of_an_order_fallback(tmp_path, monkeypatch, caplog):
    with caplog.at_level(logging.INFO), pytest.raises(ValidationError) as caught:
        order_case._run(tmp_path, monkeypatch, [_duplicate_ids(), _duplicate_ids()], retries=1)
    error = caught.value
    # A structural error, never the order error an order fallback would accept.
    assert type(error) is ValidationError and not isinstance(error, LayerOrderError)
    assert "layer id L1 is used 2 times" in str(error) and "L1 出现 2 次" in error.model_feedback
    assert describe_failure(error)["error_code"] == "MODEL_RESULT_INVALID"
    assert order_case._events(caplog, "layer_order_unresolved") == []
    assert order_case._events(caplog, "layer_order_fallback_failed") == []


def test_duplicate_ids_are_fed_back_to_the_model(tmp_path, monkeypatch):
    good = order_case._model([0, 1, 2])
    out, llm = order_case._run(tmp_path, monkeypatch, [_duplicate_ids(), good], retries=1)
    assert len(llm.calls) == 2 and "L1 出现 2 次" in llm.calls[1][1]
    assert [layer["id"] for layer in out.dsl["layers"]] == ["L0", "L1", "L2"]
    assert _order_warnings(out) == []


def test_single_attempt_with_duplicate_ids_fails(tmp_path, monkeypatch):
    with pytest.raises(ValidationError, match="is used 2 times") as caught:
        order_case._run(tmp_path, monkeypatch, [_duplicate_ids()], retries=0)
    assert "出现 2 次" in caught.value.model_feedback


def test_an_order_fallback_is_still_taken_when_a_later_answer_is_structurally_broken(tmp_path, monkeypatch):
    # Attempt 1 breaks only the order; attempt 2 has duplicate ids: attempt 1
    # is returned without the order, named as a later failure.
    out, llm = order_case._run(tmp_path, monkeypatch, [order_case._interleaved(), _duplicate_ids()], retries=1)
    assert len(llm.calls) == 2
    assert [w["reason"] for w in _order_warnings(out)] == ["later_attempt_failed"]
    assert {layer["id"] for layer in out.dsl["layers"]} == {"pair", "L1"}


# ------------------------------------- interleaved groups without a converter (item 4)


def test_interleaved_group_is_an_order_error_without_a_converter(tmp_path, monkeypatch):
    good = order_case._model([0, 1, 2])
    out, llm = order_case._run(tmp_path, monkeypatch, [order_case._interleaved(), good], retries=1)
    assert len(llm.calls) == 2
    feedback = llm.calls[1][1]
    assert "编组 pair 含 L0(source_z=0)、L2(source_z=2)" in feedback and "L1(source_z=1) 不在该组内" in feedback
    assert _order_warnings(out) == [] and [layer["id"] for layer in out.dsl["layers"]] == ["L0", "L1", "L2"]


def test_static_interleaved_group_is_still_dissolved_without_a_retry(tmp_path, monkeypatch):
    out, llm = order_case._run(tmp_path, monkeypatch, [order_case._interleaved(fade=False)], retries=1)
    assert len(llm.calls) == 1 and _order_warnings(out) == []


# ----------------------------------- reason of the order fallback (item 3)


@pytest.mark.parametrize("retries", [0, 1, 2])
def test_order_broken_on_every_attempt_is_attempts_exhausted(tmp_path, monkeypatch, caplog, retries):
    answers = [order_case._interleaved() for _ in range(retries + 1)]
    with caplog.at_level(logging.INFO):
        out, llm = order_case._run(tmp_path, monkeypatch, answers, retries=retries)
    assert len(llm.calls) == retries + 1
    assert [w["reason"] for w in _order_warnings(out)] == ["attempts_exhausted"]
    events = order_case._events(caplog, "layer_order_unresolved")
    assert [(e["reason"], e["order_attempt"]) for e in events] == [("attempts_exhausted", 1)]
    # The earliest answer is returned, without the order.
    assert {layer["id"] for layer in out.dsl["layers"]} == {"pair", "L1"}


class _BackToFrontConverter:
    """Stacks the sources back to front: an order check read from its compile would always fail."""

    def __init__(self):
        self.calls = 0

    def dsl_to_lottie(self, dsl, **kwargs):
        self.calls += 1
        return None, {"w": 400, "h": 400, "layers": [{"refId": f"img_L{i}", "nm": f"L{i}"} for i in range(3)]}

    def lottie_to_ge(self, lottie, *, work_dir):
        raise AssertionError("not asked for GE")


@pytest.mark.parametrize("retries", [1, 2])
def test_a_converter_never_decides_the_order(tmp_path, monkeypatch, retries):
    # The order is checked on the DSL: a converter's stacking changes
    # nothing, it only compiles the accepted answer (once, for the output).
    converter = _BackToFrontConverter()
    monkeypatch.setattr(order_case, "PipelineDeps", _with_converter(converter))
    answers = [order_case._model([0, 1, 2]) for _ in range(retries + 1)]
    out, llm = order_case._run(tmp_path, monkeypatch, answers, retries=retries)
    assert len(llm.calls) == 1 and converter.calls == 1
    assert _order_warnings(out) == []


@pytest.mark.parametrize("retries", [1, 2])
def test_a_converter_does_not_hide_an_order_error(tmp_path, monkeypatch, retries):
    # Interleaved on every attempt: the DSL check fails each one, whatever
    # the converter would stack.
    converter = _BackToFrontConverter()
    monkeypatch.setattr(order_case, "PipelineDeps", _with_converter(converter))
    answers = [order_case._interleaved() for _ in range(retries + 1)]
    out, llm = order_case._run(tmp_path, monkeypatch, answers, retries=retries)
    assert len(llm.calls) == retries + 1
    assert [w["reason"] for w in _order_warnings(out)] == ["attempts_exhausted"]


def _with_converter(converter):
    from kiwibeat.pipelines.base import PipelineDeps

    def build(*args, **kwargs):
        deps = PipelineDeps(*args, **kwargs)
        deps.converter = converter
        return deps
    return build


def test_particle_order_is_never_read_from_a_compile(tmp_path, monkeypatch):
    # The particle loop still compiles the ordinary layers when a converter
    # is set (a compile error is retried), but the order is the DSL's.
    converter = _BackToFrontConverter()
    monkeypatch.setattr(particle_case, "PipelineDeps", _with_converter(converter))
    answers = [_with_particle(order_case._model([0, 1, 2])) for _ in range(2)]
    out, llm = _particle_run(tmp_path, monkeypatch, answers, retries=1)
    assert len(llm.calls) == 1 and converter.calls == 1
    assert _order_warnings(out) == []


def test_order_then_other_failure_is_later_attempt_failed(tmp_path, monkeypatch):
    other = order_case._model([0, 1, 2])
    other["layers"][0]["opacity"] = {"a": False, "value": "not-a-number"}
    out, _ = order_case._run(tmp_path, monkeypatch, [order_case._interleaved(), other], retries=1)
    assert [w["reason"] for w in _order_warnings(out)] == ["later_attempt_failed"]


# ------------------------------------------------------- particle pipeline


_URLS = order_case.URLS


def _particle_run(tmp_path, monkeypatch, answers, retries):
    metas = order_case._lock_metas(order_case.BOXES)
    monkeypatch.setattr(WithParticleEffectsPipeline, "_enrich_layer_metas",
                        lambda self, inp, deps, logs: copy.deepcopy(metas))
    llm = particle_case._StubLLM(answers)
    deps = particle_case._deps(tmp_path, llm, retries=retries, motion_check=False)
    inp = AgentInput(text="加金币", layer_urls=list(_URLS), canvas_size=(400, 400),
                     layer_positions=[list(b) for b in order_case.BOXES], output_format=OutputFormat.IR,
                     particle_effects=particle_case._particle_effects(), preserve_layer_order=True)
    return WithParticleEffectsPipeline().run(inp, deps), llm


def _with_particle(dsl):
    dsl = copy.deepcopy(dsl)
    dsl["layers"].append(particle_case._particle_layer())
    return dsl


def test_particle_interleaved_group_retries_then_exhausts(tmp_path, monkeypatch):
    answers = [_with_particle(order_case._interleaved()), _with_particle(order_case._interleaved())]
    out, llm = _particle_run(tmp_path, monkeypatch, answers, retries=1)
    assert len(llm.calls) == 2 and "编组 pair" in llm.calls[1]["user"]
    assert [w["reason"] for w in _order_warnings(out)] == ["attempts_exhausted"]


def test_particle_interleaved_group_then_good_answer(tmp_path, monkeypatch):
    answers = [_with_particle(order_case._interleaved()), _with_particle(order_case._model([0, 1, 2]))]
    out, llm = _particle_run(tmp_path, monkeypatch, answers, retries=1)
    assert len(llm.calls) == 2 and _order_warnings(out) == []
