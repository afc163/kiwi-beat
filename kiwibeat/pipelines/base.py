"""Pipeline protocol and shared dependency container."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Protocol

from ..config import AgentConfig
from ..converter import Converter, default_converter
from ..core.image_resources import ImageResources
from ..core.io_utils import make_run_dir
from ..llm.client import LLMClientProtocol
from ..prompts.registry import PromptRegistry
from ..core.types import AgentInput, AgentOutput, PipelineName

if TYPE_CHECKING:  # avoid import cycle at runtime
    from ..splitter.base import LayerSplitter

# Image retrieval hook, called as ``resolver(dsl, topk=...)``: replaces
# retrievable ``source=llm_svg`` assets of ``dsl`` in place and returns one
# ``{"layer_id", "query", "url", "fallback"}`` row per replaced asset.
AssetResolver = Callable[..., List[Dict[str, Any]]]


@dataclass
class PipelineDeps:
    llm: LLMClientProtocol
    prompts: PromptRegistry
    config: AgentConfig
    splitter: Optional["LayerSplitter"] = None  # only required by FROM_REF_IMAGE
    debug: bool = False
    run_id: str = ""
    image_resources: ImageResources = field(default_factory=ImageResources)
    converter: Optional[Converter] = field(default_factory=default_converter)
    # None: no image retrieval (finalize_generated_dsl skips it).
    asset_resolver: Optional[AssetResolver] = None

    def configure_sse_debug(self, inp: AgentInput, run_dir: Optional[Path]) -> Optional[Path]:
        """Request debug saves SSE locally without enabling other disk dumps."""
        configure = getattr(self.llm, "set_debug_run_dir", None)
        if callable(configure):
            if run_dir is None and inp.debug:
                run_dir = make_run_dir(self.config.output_root, label="agent_run")
            configure(run_dir if self.debug or inp.debug else None)
        return run_dir


class Pipeline(Protocol):
    name: PipelineName

    def run(self, inp: AgentInput, deps: PipelineDeps) -> AgentOutput: ...
