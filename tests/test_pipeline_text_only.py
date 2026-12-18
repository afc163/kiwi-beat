"""End-to-end M1 test using a stub LLM. Exercises real DSL → IR → Lottie path."""
from __future__ import annotations

from pathlib import Path

import pytest

from kiwibeat.config import AgentConfig
from kiwibeat.core.errors import ValidationError
from kiwibeat.llm.client import LLMClient
from kiwibeat.prompts.registry import PromptRegistry
from kiwibeat.pipelines.base import PipelineDeps
from kiwibeat.pipelines.text_only import TextOnlyPipeline
from kiwibeat.core.types import AgentInput

from .conftest import stub_config


_VALID_SVG = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 10 10'><rect width='10' height='10'/></svg>"


def _valid_dsl():
    return {
        "meta": {"name": "demo", "duration": 1.0, "fps": 30, "width": 100, "height": 100, "loop": False},
        "layers": [
            {
                "id": "L1",
                "name": "rect",
                "type": "layer",
                "width": 10,
                "height": 10,
                "description": {"self": "a rect", "composite": "a rect"},
                "time_range": [0, 1],
                "position": {"a": False, "value": [50, 50, 0]},
                "rotation": {"a": False, "value": [0, 0, 0]},
                "scale": {"a": False, "value": [1.0, 1.0, 1.0]},
                "anchor": {"a": False, "value": [5, 5, 0]},
                "opacity": {"a": False, "value": 1.0},
                "asset": {"source": "llm_svg", "format": "svg", "svg": _VALID_SVG},
            }
        ],
    }


class _StubLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def generate_dsl(self, system_prompt, user_message, *, mode_hint, max_tokens=None, deadline_monotonic=None):
        self.calls.append({"system": system_prompt, "user": user_message, "mode": mode_hint})
        if not self.responses:
            raise RuntimeError("Stub LLM exhausted")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _config(tmp_path):
    return stub_config(
        output_root=tmp_path / "agent_output",
    )


def _deps(cfg, llm, debug=True):
    return PipelineDeps(llm=llm, prompts=PromptRegistry(cfg), config=cfg, debug=debug)


def test_text_only_validation_fails_after_retries(tmp_path):
    cfg = _config(tmp_path)
    bad = _valid_dsl()
    bad["layers"][0]["asset"]["svg"] = "<svg><script>x</script></svg>"
    llm = _StubLLM([bad, bad])  # both attempts fail
    with pytest.raises(ValidationError):
        TextOnlyPipeline().run(AgentInput(text="t"), _deps(cfg, llm))
    assert len(llm.calls) == 2


