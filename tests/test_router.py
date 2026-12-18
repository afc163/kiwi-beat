import pytest

from kiwibeat.core.errors import RouterError
from kiwibeat.router import Router
from kiwibeat.core.types import AgentInput, PipelineName


def test_text_only():
    inp = AgentInput(text="白云从左飘到右")
    assert Router.route(inp) == PipelineName.TEXT_ONLY


def test_single_layer_url():
    inp = AgentInput(text="t", layer_urls=["http://x/dog.png"])
    assert Router.route(inp) == PipelineName.WITH_LAYER_URLS


def test_multi_layer_urls():
    inp = AgentInput(text="t", layer_urls=["http://x/a.png", "http://x/b.png"])
    assert Router.route(inp) == PipelineName.WITH_LAYER_URLS


def test_ref_image_only():
    inp = AgentInput(text="t", ref_image_url="http://x/ref.png")
    assert Router.route(inp) == PipelineName.FROM_REF_IMAGE


def test_ref_and_layers_conflict_raises():
    inp = AgentInput(
        text="t", ref_image_url="http://x/ref.png", layer_urls=["http://x/a.png"]
    )
    with pytest.raises(RouterError, match="cannot be given together"):
        Router.route(inp)


@pytest.mark.parametrize("text", ["", "   ", None])
def test_empty_text_raises(text):
    inp = AgentInput(text=text or "")
    with pytest.raises(RouterError, match="text"):
        Router.route(inp)
