"""Splitter capabilities and the layer-summary detail flag."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from kiwibeat.pipelines import with_layer_urls
from kiwibeat.pipelines.with_layer_urls import WithLayerUrlsPipeline, _LayerEnrichResult
from kiwibeat.splitter.base import splitter_capability
from kiwibeat.core.types import AgentInput, LayerSplitResult

from .test_dropped_layer_retry_feedback import _deps


@pytest.mark.parametrize("given_metas, kwargs, detailed", [
    (False, {}, True),                         # direct layer_urls request
    (True, {}, False),                         # splitter metas
    (True, {"transcribe_text": True}, True),   # splitter metas, text transcribed
])
def test_transcribe_text_asks_for_detailed_summaries(monkeypatch, tmp_path, given_metas, kwargs, detailed):
    urls = ["http://x/a.png", "http://x/b.png"]
    seen = []

    def fake_enrich(deps, idx, meta, *, detailed, deadline_monotonic=None):
        seen.append(detailed)
        return _LayerEnrichResult()

    monkeypatch.setattr(with_layer_urls, "_enrich_one_layer", fake_enrich)
    metas = [LayerSplitResult(url=u) for u in urls] if given_metas else None
    pipeline = WithLayerUrlsPipeline(layer_metas=metas, **kwargs)
    pipeline._enrich_layer_metas(AgentInput(text="t", layer_urls=urls), _deps(tmp_path, None), [])
    assert seen == [detailed, detailed]


CAPABILITIES = ("preserves_source_order", "needs_text_transcription")


def test_an_unspecced_mock_splitter_has_no_capability():
    splitter = MagicMock()
    assert [splitter_capability(splitter, name) for name in CAPABILITIES] == [False, False]


def test_only_a_true_attribute_is_a_capability():
    class Ordered:
        preserves_source_order = True
        needs_text_transcription = 1  # truthy but not True

    assert splitter_capability(Ordered(), "preserves_source_order") is True
    assert splitter_capability(Ordered(), "needs_text_transcription") is False
    assert splitter_capability(object(), "preserves_source_order") is False


