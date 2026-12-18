"""Agent error hierarchy. Top-level orchestrator never returns partial results."""

from __future__ import annotations


class AgentError(Exception):
    """Base class for all agent failures."""

    # Diagnostic sent back to the model on a retry; None sends the message.
    model_feedback: str | None = None

    def __init__(self, *args: object, model_feedback: str | None = None) -> None:
        super().__init__(*args)
        if model_feedback is not None:
            self.model_feedback = model_feedback


class RouterError(AgentError):
    """AgentInput field combination is invalid."""


class LLMError(AgentError):
    """Base for LLM-side failures."""


class LLMNetworkError(LLMError):
    """Connect/read timeout or network unreachable. Triggers credential rotation."""

    # Status of the HTTP error response behind this error; None without one.
    http_status: int | None = None


class LLMAuthError(LLMError):
    """Auth failed (401/403). Credential is taken offline temporarily."""

    # Status of the HTTP error response (401 or 403); None without one.
    http_status: int | None = None


class LLMSchemaError(LLMError):
    """Response is not parseable JSON or missing required fields."""


class LLMDeadlineExceeded(LLMError):
    """The request time budget ran out before or during a model call.

    Deliberately not a LLMNetworkError / LLMSchemaError / LLMAuthError: it
    must never rotate credentials, switch to a fallback model, trigger a
    truncation or validation retry, or be parsed as partial output. ``reason``
    is ``admission`` (no call started), ``stream_deadline`` (wall clock passed
    while streaming) or ``read_timeout`` (a read timeout clamped to the
    deadline fired).
    """

    def __init__(self, message: str, *, reason: str = "stream_deadline",
                 budget_seconds: float | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.budget_seconds = budget_seconds


class SplitterError(AgentError):
    """Base for layer-splitter failures."""


class SplitterTimeoutError(SplitterError):
    """Splitter HTTP call timed out."""


class SplitterEmptyResultError(SplitterError):
    """Splitter returned zero layers — cannot continue."""


class ValidationError(AgentError):
    """DSL validation failed after LLM generation."""

    # True: the model's Particle Layers break the particle contract (error code
    # PARTICLE_CONTRACT_VIOLATION); False: they do not; None: not declared.
    particle_contract: bool | None = None


class SvgPatternError(ValidationError):
    """Inline SVG contains a prohibited pattern (script, foreignObject, ...)."""


class UserAssetError(ValidationError):
    """source=user asset has missing/extra/mismatched URL slots."""


class EditError(AgentError):
    """Secondary-edit request is unusable (missing/oversized base DSL, etc.)."""


class ImageResourceError(AgentError):
    """Image validation/publication failed; never retry the LLM for this error."""

    stage = "image_resources"


class RenderError(AgentError):
    """Final IR → Lottie path failed."""


class IRConvertError(RenderError):
    """DSL dict could not be deserialized into IR Composition."""


class LottieConvertError(RenderError):
    """IR → Lottie conversion raised."""


def particle_contract_error(message: str, model_feedback: str | None = None) -> ValidationError:
    """A plain ``ValidationError`` declared as a particle contract violation."""
    error = ValidationError(message, model_feedback=model_feedback)
    error.particle_contract = True
    return error


def model_feedback_text(exc: BaseException) -> str:
    """Diagnostic to send back to the model for ``exc``: its ``model_feedback`` when set, else its message."""
    feedback = getattr(exc, "model_feedback", None)
    return str(exc) if feedback is None else feedback
