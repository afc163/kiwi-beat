from kiwibeat.splitter.mock import MockLayerSplitter
from kiwibeat.splitter.base import build_splitter
from kiwibeat.config import AgentConfig
from kiwibeat.core.types import LayerSplitResult


def test_default_fixture_returns_three_layers():
    s = MockLayerSplitter()
    res = s.split("any://image.png")
    assert len(res) == 3
    assert all(isinstance(x, LayerSplitResult) for x in res)
    assert res[0].role_hint == "背景"


def test_custom_fixture_returned():
    fixture = [
        LayerSplitResult(url="x://1", role_hint="a"),
        LayerSplitResult(url="x://2", role_hint="b"),
    ]
    s = MockLayerSplitter(fixture=fixture)
    res = s.split("ref://img")
    assert [r.url for r in res] == ["x://1", "x://2"]


def test_calls_recorded():
    s = MockLayerSplitter()
    s.split("ref://a")
    s.split("ref://b")
    assert s.calls == ["ref://a", "ref://b"]


def test_returned_list_is_isolated_from_internal_state():
    s = MockLayerSplitter()
    res = s.split("x")
    res.append(LayerSplitResult(url="injected"))
    res2 = s.split("x")
    assert all(r.url != "injected" for r in res2)


def test_build_splitter_factory_mock():
    cfg = AgentConfig(splitter_impl="mock")
    s = build_splitter(cfg)
    assert isinstance(s, MockLayerSplitter)


