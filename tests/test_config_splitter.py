"""KIWIBEAT_SPLITTER: unset (no built-in splitter) or "mock"; anything else is CONFIG_INVALID."""
import pytest

from kiwibeat.config import AgentConfig, load_config
from kiwibeat.core.error_codes import describe_failure
from kiwibeat.core.errors import AgentError
from kiwibeat.splitter.base import build_splitter
from kiwibeat.splitter.mock import MockLayerSplitter


def test_no_splitter_by_default(monkeypatch):
    monkeypatch.delenv("KIWIBEAT_SPLITTER", raising=False)
    cfg = load_config()
    assert cfg.splitter_impl is None and AgentConfig().splitter_impl is None
    assert build_splitter(cfg) is None


@pytest.mark.parametrize("raw", ["mock", " MOCK "])
def test_mock_splitter_from_env(monkeypatch, raw):
    monkeypatch.setenv("KIWIBEAT_SPLITTER", raw)
    cfg = load_config()
    assert cfg.splitter_impl == "mock"
    assert isinstance(build_splitter(cfg), MockLayerSplitter)


@pytest.mark.parametrize("raw", ["http", "auto", "mockk"])
def test_unknown_splitter_is_config_invalid(monkeypatch, raw):
    monkeypatch.setenv("KIWIBEAT_SPLITTER", raw)
    with pytest.raises(AgentError, match="KIWIBEAT_SPLITTER") as caught:
        load_config()
    assert caught.value.config_invalid is True
    assert describe_failure(caught.value)["error_code"] == "CONFIG_INVALID"
    with pytest.raises(AgentError):
        load_config(overrides={"splitter_impl": raw})


# --- reference image without a splitter ---------------------------------------------

def test_reference_split_without_a_splitter_is_splitter_not_configured(tmp_path):
    from kiwibeat import orchestrator
    from kiwibeat.core.errors import SplitterError
    from kiwibeat.core.types import AgentInput

    from .conftest import stub_config
    from .test_pipeline_text_only import _StubLLM

    llm = _StubLLM([])
    inp = AgentInput(text="t", ref_image_url="https://assets.example.com/ref.png", use_ref_splitter=True)
    with pytest.raises(SplitterError, match="use_ref_splitter") as caught:
        orchestrator.run(inp, stub_config(output_root=tmp_path), llm=llm)
    assert caught.value.not_configured is True and caught.value.stage == "split_reference_image"
    described = describe_failure(caught.value)
    assert (described["error_code"], described["error_stage"], described["retryable"]) == (
        "SPLITTER_NOT_CONFIGURED", "splitter", False)
    assert llm.calls == []


def test_mock_splitter_still_runs_the_reference_pipeline(monkeypatch, tmp_path):
    from kiwibeat import orchestrator
    from kiwibeat.core.types import AgentInput
    from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline

    from .conftest import stub_config
    from .test_pipeline_with_layers import _StubLLM, _build_dsl

    monkeypatch.setattr(WithLayerUrlsPipeline, "_enrich_layer_metas", lambda self, inp, deps, logs: [
        meta for meta in self._layer_metas])
    monkeypatch.setattr("kiwibeat.pipelines.from_ref_image._read_image_size", lambda url, **kw: (400, 400))
    urls = [f"mock://layer_{i}.png" for i in range(3)]
    llm = _StubLLM([_build_dsl(urls)])
    cfg = stub_config(output_root=tmp_path, splitter_impl="mock", motion_check=False)
    inp = AgentInput(text="t", ref_image_url="https://assets.example.com/ref.png", use_ref_splitter=True)
    out = orchestrator.run(inp, cfg, llm=llm)
    assert out.pipeline.value == "from_ref_image" and len(llm.calls) == 1
