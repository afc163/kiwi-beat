"""Core data types for the animation orchestration agent."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

DEFAULT_CANVAS_SIZE = (400, 400)


class PipelineName(str, Enum):
    TEXT_ONLY = "text_only"
    WITH_LAYER_URLS = "with_layer_urls"
    WITH_PARTICLE_EFFECTS = "with_particle_effects"
    FROM_REF_IMAGE = "from_ref_image"
    EDIT_DSL = "edit_dsl"
    EDIT_LAYERS = "edit_layers"


class OutputFormat(str, Enum):
    IR = "ir"
    LOTTIE = "lottie"
    GE = "ge"


@dataclass
class AgentInput:
    """Single user request describing the desired animation."""

    # Optional so edit-mode callers can omit it (the edit_instruction carries
    # intent). Non-edit modes still require non-empty text — enforced by Router.
    text: str = ""
    ref_image_url: Optional[str] = None
    use_ref_splitter: bool = False
    layer_urls: List[str] = field(default_factory=list)
    layer_positions: List[Optional[Tuple[float, float, float, float]]] = field(default_factory=list)
    # Initial Z rotation per layer_urls entry (degrees, clockwise, about the
    # image centre). Applied by post-processing, never shown to the model as a
    # DSL value. Missing entries mean 0.
    layer_rotations: List[float] = field(default_factory=list)
    # Native text assets, normalized by core.validators.text_layers.parse_text_layers.
    # Each becomes exactly one type=text layer with its content/style copied verbatim.
    text_layers: List[Dict[str, Any]] = field(default_factory=list)
    duration_hint: Optional[float] = None
    fps_hint: Optional[int] = None
    canvas_size: Optional[Tuple[int, int]] = DEFAULT_CANVAS_SIZE
    # DSL only by default; Lottie / GE need a converter.
    output_format: OutputFormat = OutputFormat.IR
    debug: bool = False
    enable_retrieval: bool = False

    # --- Retrieved particle enhancement (v1) ---
    # Each item is prepared by the GE team and contains a compact motion
    # profile plus one model-safe layer per GE ParticleSystem. Raw GE fragments
    # and resource closures never enter the model context.
    particle_effects: List[Dict[str, Any]] = field(default_factory=list)

    # --- Secondary editing (v1) ---
    # When edit_instruction is set (and regenerate is False), the request routes
    # to the EDIT_DSL pipeline: apply a natural-language tweak on top of base_dsl.
    edit_instruction: Optional[str] = None
    # base_dsl: inline dict (existing) or URL string (new).  When a URL string
    # is provided the system fetches the JSON automatically.  Must start with
    # http:// or https:// to be recognised as a URL.
    base_dsl: Optional[Union[dict, str]] = None
    parent_run_id: Optional[str] = None
    regenerate: bool = False
    # True only when the caller explicitly supplied canvas_size. Edit mode uses
    # this to decide whether to inherit base_dsl's canvas instead of overwriting.
    canvas_size_explicit: bool = False
    # Keep the bottom-to-top order of layer_urls in the output stacking (the
    # splitter source-layout path always does). On unless the caller passes
    # false (omitted reads as true). Ignored with duplicate
    # layer_urls or KIWIBEAT_PRESERVE_LAYER_ORDER=0.
    preserve_layer_order: bool = True
    # True only when the caller explicitly chose the output format(s). An edit
    # of a base with Particle Layers rejects an explicit Lottie/GE request and
    # otherwise narrows the output to DSL only.
    output_format_explicit: bool = False

    # --- Targeted layer editing (v1.1) ---
    # Layer ids and/or names to edit; non-empty routes to EDIT_LAYERS.
    target_layers: List[str] = field(default_factory=list)
    # Structured image swap for target layers: {layer_id: url}. URLs must come
    # from the payload (the LLM is never allowed to fabricate user-asset URLs).
    replacement_assets: Dict[str, str] = field(default_factory=dict)
    # Deterministic global meta changes applied in code (not the LLM):
    # {"duration": float, "fps": int, "loop": bool}. Canvas uses canvas_size.
    meta_overrides: Optional[Dict[str, Any]] = None

    def __post_init__(self) -> None:
        if not isinstance(self.output_format, OutputFormat):
            self.output_format = OutputFormat(str(self.output_format))


@dataclass
class LayerSplitResult:
    """One layer extracted by the layer-splitter service."""

    url: str
    role_hint: Optional[str] = None
    bbox: Optional[Tuple[float, float, float, float]] = None
    extra: dict = field(default_factory=dict)


@dataclass
class AgentOutput:
    """Result of a successful agent run."""

    lottie_json: str
    dsl: dict
    pipeline: PipelineName
    logs: List[str] = field(default_factory=list)
    output_format: OutputFormat = OutputFormat.IR
    ge_json: str = ""
    run_id: str = ""
    run_dir: Optional[Path] = None
    parent_run_id: str = ""
    prompt: str = ""
    # Caller-facing notes on a successful run (core.response_warnings): parts
    # of the request that were adjusted or not honoured. Empty when none.
    warnings: List[Dict[str, Any]] = field(default_factory=list)
