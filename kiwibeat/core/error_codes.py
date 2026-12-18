"""Stable error codes returned to callers when a request fails.

``describe_failure`` turns any exception raised by ``kiwibeat.orchestrator.run``
into a small, stable dict that the caller (the CLI, or a service wrapping the
package) adds to the failure response. Callers can branch on ``error_code`` /
``retryable`` and build their own user-facing text; ``error_message`` always
keeps the original message. ``docs/error-codes.md`` lists every code.

Codes are decided by exception type and structured attributes, never by
message text. Codes are part of the public contract: add new ones, never
rename or reuse.
"""

from __future__ import annotations

from typing import Any, Dict

from .errors import (
    AgentError,
    EditError,
    ImageResourceError,
    LLMAuthError,
    LLMDeadlineExceeded,
    LLMNetworkError,
    LLMSchemaError,
    RenderError,
    RouterError,
    SplitterError,
    SplitterTimeoutError,
    UserAssetError,
    ValidationError,
)
from .particle_contract import ParticleSourceUnsupportedError
from .validators.llm_svg_guard import OversizedTextError

# Where in the service the request failed, keyed by the pipeline stage name.
_STAGE_LABELS = {
    "request_setup": ("request", "Request"),
    "resolve_base": ("request", "Request"),
    "resolve_targets": ("request", "Request"),
    "initialize_llm": ("model_gateway", "Model endpoint"),
    "split_reference_image": ("splitter", "Reference image splitter"),
    "resolve_reference_canvas": ("splitter", "Reference image splitter"),
    "enrich_layers": ("layer_understanding", "Layer understanding"),
    "llm_generate": ("animation_model", "Animation model"),
    "validate_dsl": ("result_validation", "Result validation"),
    "validate_particle_dsl": ("result_validation", "Result validation"),
    "postprocess_dsl": ("result_validation", "Result validation"),
    "dsl_to_lottie": ("format_conversion", "Format conversion"),
    "write_output_artifacts": ("format_conversion", "Format conversion"),
    "image_resources": ("image_resources", "Image reading and upload"),
}

# error_code -> (default stage key, retryable, suggested text for end users)
CODES: Dict[str, tuple] = {
    "INVALID_REQUEST": ("request", False, "The request is invalid; check its fields and send it again."),
    "PARTICLE_SOURCE_UNSUPPORTED": (
        "request", False,
        "A particle source uses a GE value type that is not supported yet; use another particle source.",
    ),
    "MODEL_RATE_LIMITED": ("model_gateway", True, "The model endpoint is rate limited; try again later."),
    "MODEL_GATEWAY_UNAVAILABLE": (
        "model_gateway", True, "The model endpoint is temporarily unavailable; try again later.",
    ),
    "MODEL_GATEWAY_AUTH": (
        "model_gateway", False,
        "The model endpoint rejected the credentials; this is a configuration problem: check the API key "
        "or contact the service operator.",
    ),
    "MODEL_OUTPUT_TRUNCATED": (
        "animation_model", True,
        "The model output was too long and got cut off; retry the request unchanged, without removing layers.",
    ),
    "GENERATION_TIMEOUT": (
        "animation_model", True,
        "Generation ran past the time limit; try again later. With many layers, allow a longer call timeout.",
    ),
    "MODEL_OUTPUT_INVALID": ("animation_model", True, "The model output was not valid JSON; try again."),
    "MODEL_CONTENT_FILTERED": (
        "animation_model", False,
        "The model provider's content filter blocked the answer; change the request text or images.",
    ),
    "MODEL_DROPPED_LAYERS": (
        "result_validation", True,
        "The model left out some of the input layers; retry the request unchanged, without removing or "
        "merging layers.",
    ),
    "MODEL_ASSET_MISMATCH": (
        "result_validation", True, "The assets the model referenced do not match the input; try again.",
    ),
    "PARTICLE_CONTRACT_VIOLATION": (
        "result_validation", True, "The particle parameters the model wrote break the particle contract; try again.",
    ),
    "MODEL_RESULT_INVALID": ("result_validation", True, "The animation the model wrote is invalid; try again."),
    "SPLITTER_TIMEOUT": ("splitter", True, "Splitting the reference image timed out; try again later."),
    "SPLITTER_FAILED": (
        "splitter", True, "Splitting the reference image failed; use another image or try again later.",
    ),
    "IMAGE_RESOURCE_FAILED": (
        "image_resources", True, "Reading or uploading an image failed; check the image URLs and try again.",
    ),
    "CONVERSION_FAILED": (
        "format_conversion", False, "Converting the animation format failed; contact the service operator.",
    ),
    "INTERNAL_ERROR": ("internal", False, "Unexpected error; contact the service operator."),
    "CONFIG_INVALID": (
        "configuration", False,
        "A configuration value (environment variable) is invalid; fix it and run again.",
    ),
    "MODEL_NOT_CONFIGURED": (
        "configuration", False,
        "No usable model endpoint is configured; set the endpoint URL, API key and model name.",
    ),
    "CONVERTER_NOT_AVAILABLE": (
        "format_conversion", False,
        "The design-bridge converter cannot run; install Node 20.19 or newer and run "
        "`npm install` in the bridge folder.",
    ),
    "SPLITTER_NOT_CONFIGURED": (
        "splitter", False,
        "No layer splitter is configured; inject one, or send use_ref_splitter: false "
        "to animate the whole reference image.",
    ),
}

_STAGE_NAMES = {key: label for key, label in _STAGE_LABELS.values()}
_STAGE_NAMES.update(internal="Internal", configuration="Configuration")


def _code_for(exc: BaseException, stage: str) -> str:
    if isinstance(exc, ParticleSourceUnsupportedError):
        return "PARTICLE_SOURCE_UNSUPPORTED"
    if getattr(exc, "content_filter", False):  # a plain ValueError marked by llm.parsing
        return "MODEL_CONTENT_FILTERED"
    if isinstance(exc, (RouterError, EditError)):
        return "INVALID_REQUEST"
    if isinstance(exc, LLMDeadlineExceeded):
        return "GENERATION_TIMEOUT"
    if isinstance(exc, LLMAuthError):
        return "MODEL_GATEWAY_AUTH"
    if isinstance(exc, LLMNetworkError):
        if getattr(exc, "http_status", None) == 429:
            return "MODEL_RATE_LIMITED"
        return "MODEL_GATEWAY_UNAVAILABLE"
    if isinstance(exc, LLMSchemaError):
        return "MODEL_OUTPUT_TRUNCATED" if getattr(exc, "truncated", False) else "MODEL_OUTPUT_INVALID"
    if isinstance(exc, SplitterError) and getattr(exc, "not_configured", False):
        return "SPLITTER_NOT_CONFIGURED"
    if isinstance(exc, SplitterTimeoutError):
        return "SPLITTER_TIMEOUT"
    if isinstance(exc, SplitterError):
        return "SPLITTER_FAILED"
    if isinstance(exc, ImageResourceError):
        return "IMAGE_RESOURCE_FAILED"
    if isinstance(exc, UserAssetError):
        return "MODEL_DROPPED_LAYERS" if getattr(exc, "missing_count", 0) else "MODEL_ASSET_MISMATCH"
    if isinstance(exc, OversizedTextError):
        return "MODEL_RESULT_INVALID"  # oversized model text, in a particle request too
    if isinstance(exc, ValidationError):
        if stage == "validate_particle_dsl" or getattr(exc, "particle_contract", None):
            return "PARTICLE_CONTRACT_VIOLATION"
        return "MODEL_RESULT_INVALID"
    if isinstance(exc, RenderError):
        return "CONVERSION_FAILED"
    # Configuration problems are plain AgentErrors marked with an attribute.
    if isinstance(exc, AgentError) and getattr(exc, "config_invalid", False):
        return "CONFIG_INVALID"
    if isinstance(exc, AgentError) and getattr(exc, "not_configured", False):
        return "MODEL_NOT_CONFIGURED"
    return "INTERNAL_ERROR"


def describe_failure(exc: BaseException) -> Dict[str, Any]:
    """Stable fields for a failure response; never includes credentials or payloads."""
    stage = str(getattr(exc, "stage", "") or "")
    code = _code_for(exc, stage)
    detail: Dict[str, Any] = {}
    if code == "MODEL_DROPPED_LAYERS":
        detail = {"input_layers": getattr(exc, "expected_count", None),
                  "missing_layers": getattr(exc, "missing_count", None)}
    elif code == "GENERATION_TIMEOUT" and getattr(exc, "budget_seconds", None):
        detail = {"budget_seconds": exc.budget_seconds}
    return describe_code(code, stage=stage, detail=detail)


def describe_code(code: str, *, stage: str = "", detail: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Stable failure fields for an explicit ``code`` from ``CODES``."""
    default_stage, retryable, hint = CODES[code]
    stage_key = _STAGE_LABELS.get(stage, (default_stage, None))[0]
    return {
        "error_code": code,
        "error_stage": stage_key,
        "error_stage_name": _STAGE_NAMES.get(stage_key, stage_key),
        "retryable": retryable,
        "user_hint": hint,
        **({"error_detail": detail} if detail else {}),
    }
