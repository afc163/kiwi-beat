"""LLM client for one or more OpenAI-compatible chat-completions endpoints.

Every provider is called the same way: ``POST <url>`` with
``Authorization: Bearer <token>`` (tokens tried in order), SSE streaming by
default. Nothing in a request depends on a model name; provider-specific
options come only from ``LLMProviderConfig.extra_body`` /
``vision_extra_body``. A call goes to the first provider listing its model;
a ``vision_only`` provider is tried first for vision (``task="general"``)
calls and never used for animator calls. The generic resilience stays here:
first-byte / idle watchdog (streaming), request deadline, network retry before the first data,
HTTP 429 backoff, truncation and stream-break recovery, the animator fallback
chain with a sticky fallback, and the per-request call cap.
"""

from __future__ import annotations

import base64
import copy
import email.utils
import json
import logging
import math
import random
import re
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol

import requests
import urllib3
from requests.adapters import HTTPAdapter

from ..config import AgentConfig, LLMProviderConfig, routed_providers
from ..deadline import ResponseWatchdog, clamp_timeout, min_call_seconds as _request_min_call_seconds
from ..core.errors import (
    LLMAuthError,
    LLMDeadlineExceeded,
    LLMNetworkError,
    LLMSchemaError,
    model_feedback_text,
)
from ..core.local_files import (
    MAX_LOCAL_IMAGE_BYTES,
    MAX_MODEL_IMAGE_BYTES,
    MAX_MODEL_IMAGE_SIDE,
    downscale_image,
    is_file_url,
    read_file_url,
    sniff_image,
)
from ..observability import json_structure_balance, log_event
from ..core.types import PipelineName
from .http_diagnostics import collect_http_error
from .redaction import (
    body_secrets,
    header_secrets,
    key_secrets,
    redact_url,
    redact_url_in_text,
    url_secrets,
)
from .parsing import (
    decode_sse_line,
    decode_stream_payload,
    extract_json_text,
    extract_stream_chunk_texts,
    find_model_text,
    is_environment_connection_error,
    iter_finish_reasons,
    parse_response_json_or_none,
    raise_if_content_filter,
    strip_trailing_commas,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# TCP keep-alive session (prevents connection drops during long model calls)
# ---------------------------------------------------------------------------

def _keepalive_socket_options() -> list:
    options = list(urllib3.connection.HTTPConnection.default_socket_options)
    options.append((socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1))
    if hasattr(socket, "TCP_KEEPIDLE"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30))
    if hasattr(socket, "TCP_KEEPALIVE"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPALIVE, 30))
    if hasattr(socket, "TCP_KEEPINTVL"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 30))
    if hasattr(socket, "TCP_KEEPCNT"):
        options.append((socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 3))
    return options


class _KeepAliveAdapter(HTTPAdapter):
    """HTTP adapter with TCP keep-alive enabled for long model streams."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        kwargs["socket_options"] = _keepalive_socket_options()
        super().init_poolmanager(*args, **kwargs)


_thread_local = threading.local()


def _http_session() -> requests.Session:
    """Return a thread-local requests.Session with TCP keep-alive."""
    if not hasattr(_thread_local, "session"):
        session = requests.Session()
        adapter = _KeepAliveAdapter()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        _thread_local.session = session
    return _thread_local.session


def _parse_retry_after(value: Any) -> Optional[float]:
    """Seconds to wait from a Retry-After value (delta-seconds or HTTP-date)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        text = str(value).strip()
        try:
            seconds = float(text)
        except ValueError:
            try:
                when = email.utils.parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError):
                return None
            if when is None:
                return None
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            seconds = (when - datetime.now(timezone.utc)).total_seconds()
    if not math.isfinite(seconds):
        return None
    return max(0.0, seconds)


# A transport error this close to the request deadline (or a read timeout
# that was clamped to it) is reported as LLMDeadlineExceeded: socket timeouts
# can fire a few milliseconds before the monotonic deadline.
_DEADLINE_SLACK_SECONDS = 1.0


def _is_read_timeout(exc: BaseException) -> bool:
    """A socket/read timeout, possibly wrapped by requests (iter_lines wraps
    urllib3's ReadTimeoutError in requests.ConnectionError)."""
    if isinstance(exc, (requests.exceptions.ConnectTimeout, urllib3.exceptions.ConnectTimeoutError)):
        return False
    seen = 0
    current: Optional[BaseException] = exc
    while current is not None and seen < 5:
        if isinstance(current, (requests.exceptions.Timeout, urllib3.exceptions.ReadTimeoutError,
                                socket.timeout, TimeoutError)):
            return True
        if any(isinstance(arg, (urllib3.exceptions.ReadTimeoutError, socket.timeout))
               for arg in getattr(current, "args", ())):
            return True
        current = current.__cause__ or current.__context__
        seen += 1
    return False


# Per-attempt response metadata: cleared before each HTTP attempt.
_RESPONSE_META_KEYS = (
    "http_status",
    "content_type",
    "finish_reason",
    "usage",
    "elapsed_ms",
    "data_lines",
    "parsed_chunks",
    "undecodable_data_lines",
    "content_chunks",
    "done_received",
    "first_data_ms",
    "first_content_ms",
    "model_output_chars",
    "transport_error_type",
    "http_error",
    "retry_skipped",
    "deadline_exceeded",
    "read_timeout_clamped_s",
    "timeout_reason",
    "stream_break",
    "reasoning_tokens",
    "json_balance",
    "parse_ok",
)

# One record per HTTP attempt in ``http_attempts``.
_HTTP_ATTEMPT_FIELDS = (
    "provider", "model", "http_status", "elapsed_ms", "finish_reason", "usage",
    "reasoning_tokens", "timeout_reason", "stream_break", "model_output_chars",
    "first_data_ms", "transport_error_type",
)

# A request id kept from a response header: up to 128 printable ASCII chars.
_REQUEST_ID_VALUE = re.compile(r"[\x20-\x7e]{1,128}")


class _CallBudget:
    """Accounting for one logical model call (one ``generate_dsl`` or one
    direct ``generate_text``): every HTTP attempt, the 429 retry allowance,
    and the optional call cap / monotonic deadline that gate any retry.

    The default budget allows no 429 retries and has no cap or deadline, which
    is what direct ``generate_text`` callers (layer understanding) get.
    """

    def __init__(
        self,
        *,
        rate_limit_retries: int = 0,
        max_calls: Optional[int] = None,
        deadline_monotonic: Optional[float] = None,
        min_call_seconds: float = 0.0,
        parent: Optional["_CallBudget"] = None,
    ) -> None:
        self.rate_limit_retries_allowed = max(0, int(rate_limit_retries))
        self.max_calls = max_calls
        self.deadline_monotonic = deadline_monotonic
        # Time a new call needs left at its start (root budget only).
        self.min_call_seconds = max(0.0, float(min_call_seconds))
        self.parent = parent
        self.calls = 0
        self.rate_limit_retries = 0
        self.truncation_retries = 0
        self.stream_break_retries = 0
        self.recovery_allowed = False
        self.http_attempts: List[Dict[str, Any]] = []
        self.extra_meta: Dict[str, Any] = {}

    def for_model(self, *, rate_limit_retries: int, max_calls: int) -> "_CallBudget":
        """Per-model allowance inside this request-level budget.

        The child has its own 429 allowance and call cap; every call and 429
        retry is also counted on this budget, whose overall cap and deadline
        still gate retries, and whose totals ``as_meta`` reports.
        """
        return _CallBudget(
            rate_limit_retries=rate_limit_retries, max_calls=max_calls, parent=self,
        )

    @property
    def root(self) -> "_CallBudget":
        return self.parent.root if self.parent is not None else self

    @property
    def recovery_used(self) -> bool:
        return bool(self.root.truncation_retries + self.root.stream_break_retries)

    @property
    def request_deadline(self) -> Optional[float]:
        """The request-level ``deadline_monotonic`` (held by the root budget)."""
        if self.parent is not None:
            return self.parent.request_deadline
        return self.deadline_monotonic

    @property
    def rate_limit_retries_left(self) -> int:
        return max(0, self.rate_limit_retries_allowed - self.rate_limit_retries)

    def record_call(self) -> None:
        self.calls += 1
        if self.parent is not None:
            self.parent.record_call()

    def record_rate_limit_retry(self) -> None:
        self.rate_limit_retries += 1
        if self.parent is not None:
            self.parent.record_rate_limit_retry()

    def retry_block_reason(
        self, wait_seconds: float = 0.0, *, kind: str = "retry",
    ) -> Optional[str]:
        """Why one more model call (after ``wait_seconds``) is not allowed.

        ``kind="retry"`` is a same-target retry (network before first data,
        429 backoff, truncation) and is bounded by the call cap. ``"rotate"``
        moves to another token/credential or the fallback model; that was
        never limited before, so only the deadline may block it. Either is
        blocked ("deadline") when, after ``wait_seconds``, less than
        ``min_call_seconds`` would be left before the deadline: the same floor
        the pipelines' admission uses for a new attempt.
        """
        if kind not in ("retry", "rotate"):
            raise ValueError(f"unknown retry kind: {kind!r}")
        if kind == "retry" and self.max_calls is not None and self.calls >= self.max_calls:
            return "model_call_cap" if self.parent is not None else "call_cap"
        if self.parent is not None:
            return self.parent.retry_block_reason(wait_seconds, kind=kind)
        if self.deadline_monotonic is not None:
            starts_at = time.monotonic() + wait_seconds
            if (
                starts_at >= self.deadline_monotonic
                or self.deadline_monotonic - starts_at < self.min_call_seconds
            ):
                return "deadline"
        return None

    def as_meta(self) -> Dict[str, Any]:
        if self.parent is not None:
            return self.parent.as_meta()
        return {
            "call_count": self.calls,
            "rate_limit_retries": self.rate_limit_retries,
            "truncation_retries": self.truncation_retries,
            "stream_break_retries": self.stream_break_retries,
            "http_attempts": self.http_attempts,
            **self.extra_meta,
        }


def _deadline_kwargs(budget: Optional[_CallBudget]) -> Dict[str, Any]:
    """``deadline_monotonic`` kwarg for the transport calls, only when set, so
    the call shape stays unchanged for stubs when there is no deadline."""
    deadline = budget.request_deadline if budget is not None else None
    return {} if deadline is None else {"deadline_monotonic": deadline}


class LLMClientProtocol(Protocol):
    """What the pipelines call on a model client.

    ``LLMClient`` implements it for OpenAI-compatible endpoints. A deployment
    that needs gateway-specific behaviour (its own request ids, session
    routing, extra retries) passes its own client through ``run(llm=...)`` or
    subclasses ``LLMClient``; this package adds no hooks for that.
    """

    def generate_dsl(
        self,
        system_prompt: str,
        user_message: str,
        *,
        mode_hint: PipelineName,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        task: str = "animator",
        image_url: Optional[str] = None,
        image_urls: Optional[List[str]] = None,
        deadline_monotonic: Optional[float] = None,
    ) -> Dict[str, Any]: ...

    def generate_text(
        self,
        system_prompt: str,
        user_message: str,
        *,
        mode_hint: PipelineName,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        task: str = "general",
        image_url: Optional[str] = None,
        image_urls: Optional[List[str]] = None,
        deadline_monotonic: Optional[float] = None,
    ) -> str: ...


class LLMClient:
    """Single-shot LLM caller with model/provider lookup and token rotation."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self._call_meta_local = threading.local()
        self.last_call_meta = {}
        self._sse_lock = threading.Lock()
        self._sse_attempt = 0
        self._debug_run_dir: Optional[Path] = None
        # Animator fallback that answered (HTTP 200) earlier in this request;
        # later animator calls start from it. Reset per request by
        # reset_request_state() (orchestrator.run).
        self._sticky_animator_model: Optional[str] = None

    def reset_request_state(self) -> None:
        """Forget per-request routing state (the sticky animator fallback)."""
        self._sticky_animator_model = None
        self.set_debug_run_dir(None)

    def set_debug_run_dir(self, run_dir: Optional[Path]) -> None:
        """Only debug pipelines set this local artifact destination."""
        with self._sse_lock:
            self._debug_run_dir = Path(run_dir) if run_dir is not None else None
            self._sse_attempt = 0

    def _open_sse_dump(self):
        with self._sse_lock:
            if self._debug_run_dir is None:
                return None
            self._sse_attempt += 1
            path = self._debug_run_dir / f"sse_attempt_{self._sse_attempt}.txt"
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                return path.open("wb")
            except OSError:
                return None  # diagnostics must not fail generation

    # ``last_call_meta`` is per thread: parallel callers (e.g. layer
    # enrichment workers) each see only the metadata of their own last call,
    # so finish_reason-based retries and logged ``llm`` fields never mix.
    def _call_meta_store(self) -> threading.local:
        store = self.__dict__.get("_call_meta_local")
        if store is None:
            store = threading.local()
            self.__dict__["_call_meta_local"] = store
        return store

    @property
    def last_call_meta(self) -> Dict[str, Any]:
        store = self._call_meta_store()
        meta = getattr(store, "meta", None)
        if meta is None:
            meta = {}
            store.meta = meta
        return meta

    @last_call_meta.setter
    def last_call_meta(self, value: Dict[str, Any]) -> None:
        self._call_meta_store().meta = value

    def generate_dsl(
        self,
        system_prompt: str,
        user_message: str,
        *,
        mode_hint: PipelineName,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        task: str = "animator",
        image_url: Optional[str] = None,
        image_urls: Optional[List[str]] = None,
        deadline_monotonic: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Generate and parse a DSL object.

        Unlike direct ``generate_text`` calls, this path retries HTTP 429 with
        backoff and re-asks once when a stream ended without a finish reason
        and left the JSON unclosed. Same-model retries of all models in one
        invocation share the overall ``llm_max_calls_per_request`` cap; each
        animator model also gets its own allowance (see ``generate_text``).
        When ``deadline_monotonic`` (a ``time.monotonic()`` value) is given,
        no retry or model switch starts with less than the request's
        ``min_attempt_seconds`` left before it, each read timeout is clamped
        to the time left and a stream still running at the deadline is cut:
        ``LLMDeadlineExceeded`` is raised (never partial text) and passes
        through untouched (no credential rotation, fallback or retry).
        """
        budget = _CallBudget(
            rate_limit_retries=self.config.llm_rate_limit_retries,
            max_calls=max(1, int(self.config.llm_max_calls_per_request)),
            deadline_monotonic=deadline_monotonic,
            min_call_seconds=(
                _request_min_call_seconds(
                    self.config, particle=mode_hint == PipelineName.WITH_PARTICLE_EFFECTS,
                )
                if deadline_monotonic is not None else 0.0
            ),
        )
        budget.recovery_allowed = True
        truncation_retries_left = min(1, max(0, int(self.config.llm_truncation_retries)))
        while True:
            # Go through generate_text so subclasses that capture raw output
            # see every attempt, including the truncation retry.
            raw_text = self.generate_text(
                system_prompt,
                user_message,
                mode_hint=mode_hint,
                max_tokens=max_tokens,
                model_name=model_name,
                task=task,
                image_url=image_url,
                image_urls=image_urls,
                _call_budget=budget,
            )
            try:
                return self._ensure_dict(self._parse_model_json(raw_text))
            except LLMSchemaError as exc:
                # In memory only, for debug dumps of unparseable output
                # (never part of the message, never logged).
                exc.raw_text = raw_text
                # Only a cut stream (no finish reason at all) is retried; a
                # "length"/"max_tokens" stop is a real token limit and would
                # be cut again at the same place.
                cut_stream = (
                    getattr(exc, "truncated", False)
                    and self.last_call_meta.get("finish_reason") is None
                )
                if not cut_stream or truncation_retries_left <= 0 or budget.recovery_used:
                    raise
                blocked = budget.retry_block_reason()
                if blocked:
                    self.last_call_meta["retry_skipped"] = blocked
                    logger.warning(
                        "[LLM retry] truncated stream, not retrying (%s; %d calls made)",
                        blocked, budget.calls,
                    )
                    raise
                truncation_retries_left -= 1
                budget.truncation_retries += 1
                budget.extra_meta["truncation_retry_from"] = {
                    key: self.last_call_meta.get(key)
                    for key in (
                        "model_output_chars",
                        "elapsed_ms",
                        "done_received",
                        "json_balance",
                    )
                }
                logger.warning(
                    "[LLM retry] truncated stream, retrying once "
                    "(finish_reason=None, %s chars received)",
                    self.last_call_meta.get("model_output_chars"),
                )

    def generate_text(
        self,
        system_prompt: str,
        user_message: str,
        *,
        mode_hint: PipelineName,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        task: str = "general",
        image_url: Optional[str] = None,
        image_urls: Optional[List[str]] = None,
        deadline_monotonic: Optional[float] = None,
        _call_budget: Optional[_CallBudget] = None,
    ) -> str:
        # Direct callers (layer understanding) pass no budget, so the raw call
        # gets the default one without 429 retries: they have their own
        # retry/fallback and run in parallel, so backing off here would
        # multiply requests. generate_dsl passes its own budget. The kwarg is
        # only forwarded when set, keeping _generate_raw_text's call shape.
        # A direct caller's ``deadline_monotonic`` only adds the deadline to
        # that default budget: clamped timeouts, stream watchdog, no retry or
        # fallback past it (LLMDeadlineExceeded).
        budget = _call_budget
        if budget is None and deadline_monotonic is not None:
            budget = _CallBudget(deadline_monotonic=deadline_monotonic)
        raw_kwargs: Dict[str, Any] = {} if budget is None else {"budget": budget}
        model = model_name or self._default_model_for_task(task)
        images = self._normalize_image_urls(image_url, image_urls)
        if task != "general":
            return self._generate_animator_text(
                system_prompt,
                user_message,
                mode_hint=mode_hint,
                max_tokens=max_tokens,
                task=task,
                primary=model,
                explicit_model=bool(model_name),
                images=images,
                budget=budget,
            )
        provider = self._provider_for_model(model, vision=True)
        self._begin_call_metadata(
            provider=provider,
            model=model,
            task=task,
            mode_hint=mode_hint,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
            user_message=user_message,
            image_count=len(images),
        )
        try:
            return self._generate_raw_text(
                provider,
                model,
                system_prompt,
                user_message,
                max_tokens=max_tokens,
                image_urls=images,
                task=task,
                **raw_kwargs,
            )
        except (LLMNetworkError, LLMAuthError) as exc:
            fallback = self._fallback_model_for_task(task)
            if not fallback or fallback == model:
                raise
            blocked = budget.retry_block_reason(kind="rotate") if budget is not None else None
            if blocked:
                self.last_call_meta["retry_skipped"] = blocked
                raise
            logger.warning(
                "[LLM fallback] %s/%s failed (%s: %s), trying fallback %s",
                provider.name, model, type(exc).__name__, exc, fallback,
            )
            fb_provider = self._provider_for_model(fallback, vision=True)
            fallback_from = {
                "provider": provider.name,
                "model": model,
                "error_type": type(exc).__name__,
                "elapsed_ms": self.last_call_meta.get("elapsed_ms"),
                "http_status": self.last_call_meta.get("http_status"),
            }
            self._begin_call_metadata(
                provider=fb_provider,
                model=fallback,
                task=task,
                mode_hint=mode_hint,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
                user_message=user_message,
                image_count=len(images),
            )
            self.last_call_meta["fallback_from"] = fallback_from
            return self._generate_raw_text(
                fb_provider,
                fallback,
                system_prompt,
                user_message,
                max_tokens=max_tokens,
                image_urls=images,
                task=task,
                **raw_kwargs,
            )

    def _generate_animator_text(
        self,
        system_prompt: str,
        user_message: str,
        *,
        mode_hint: PipelineName,
        max_tokens: Optional[int],
        task: str,
        primary: str,
        explicit_model: bool,
        images: List[str],
        budget: Optional[_CallBudget],
    ) -> str:
        """Animator call over the fallback chain.

        Models are tried in order (primary, then routable fallbacks) on
        LLMNetworkError/LLMAuthError. Each model gets its own network-retry
        allowance and call cap; only the last model spends 429 retries, the
        others switch at once. Without an explicit ``model_name`` the call
        starts from the request's sticky fallback, never going back. When
        every model fails, the first tried model's own exception is raised.
        """
        chain = [primary, *self._animator_fallbacks(primary)]
        sticky = None
        if not explicit_model:
            sticky = getattr(self, "_sticky_animator_model", None)
            if sticky in chain[1:]:
                chain = chain[chain.index(sticky):]
            else:
                sticky = None
        hops: List[Dict[str, Any]] = []
        first_error: Optional[Exception] = None
        last_error: Optional[Exception] = None
        for index, model in enumerate(chain):
            if index == 0:
                # The first model is routed like any direct call.
                provider = self._provider_for_model(model)
            else:
                blocked = (
                    budget.retry_block_reason(kind="rotate") if budget is not None else None
                )
                if blocked:
                    self.last_call_meta["retry_skipped"] = blocked
                    break
                provider = self._listed_ready_provider(model)
                logger.warning(
                    "[LLM fallback] %s/%s failed (%s: %s), trying fallback %s",
                    hops[-1]["provider"], hops[-1]["model"],
                    type(last_error).__name__, last_error, model,
                )
            self._begin_call_metadata(
                provider=provider,
                model=model,
                task=task,
                mode_hint=mode_hint,
                max_tokens=max_tokens,
                system_prompt=system_prompt,
                user_message=user_message,
                image_count=len(images),
            )
            if sticky:
                self.last_call_meta["sticky_model"] = sticky
            if hops:
                self.last_call_meta["fallback_from"] = dict(hops[0])
                self.last_call_meta["fallback_chain"] = [dict(hop) for hop in hops]
            raw_kwargs: Dict[str, Any] = {}
            if budget is not None:
                rate_limit = (
                    max(0, int(self.config.llm_rate_limit_retries))
                    if index == len(chain) - 1 else 0
                )
                raw_kwargs["budget"] = budget.for_model(
                    rate_limit_retries=rate_limit,
                    max_calls=1 + max(0, int(provider.initial_network_retries)) + rate_limit
                    + int(budget.recovery_allowed and not budget.recovery_used),
                )
            try:
                text = self._generate_raw_text(
                    provider,
                    model,
                    system_prompt,
                    user_message,
                    max_tokens=max_tokens,
                    image_urls=images,
                    task=task,
                    **raw_kwargs,
                )
            except LLMDeadlineExceeded:
                # Out of time: no fallback model, no sticky change.
                raise
            except (LLMNetworkError, LLMAuthError) as exc:
                if first_error is None:
                    first_error = exc
                last_error = exc
                hops.append({
                    "provider": provider.name,
                    "model": model,
                    "error_type": type(exc).__name__,
                    "elapsed_ms": self.last_call_meta.get("elapsed_ms"),
                    "http_status": self.last_call_meta.get("http_status"),
                })
                continue
            except Exception:
                # A fallback that answered HTTP 200 stays sticky even when its
                # content is rejected (e.g. content filter).
                if index and self.last_call_meta.get("http_status") == 200:
                    self._remember_sticky(model, explicit_model)
                raise
            if index:
                self._remember_sticky(model, explicit_model)
            self.last_call_meta["final_model"] = model
            return text

        if len(chain) > 1:
            self.last_call_meta["fallback_chain"] = [dict(hop) for hop in hops]
            self.last_call_meta["raised_from_model"] = chain[0]
        # Re-raise the first model's own exception (not re-wrapped) so error
        # codes keep mapping from it (429 -> MODEL_RATE_LIMITED etc.).
        raise first_error

    def _remember_sticky(self, model: str, explicit_model: bool) -> None:
        if not explicit_model:
            self._sticky_animator_model = model

    def _animator_fallbacks(self, primary: str) -> List[str]:
        """Configured animator fallbacks after ``primary`` that are routable.

        Routable means explicitly listed by a ready provider (url + auth).
        """
        configured = tuple(getattr(self.config, "fallback_animator_models", ()) or ())
        if not configured and self.config.fallback_animator_model:
            configured = (self.config.fallback_animator_model,)
        out: List[str] = []
        seen = {primary}
        for model in configured:
            if not model or model in seen:
                continue
            seen.add(model)
            if self._listed_ready_provider(model) is None:
                logger.warning(
                    "[LLM fallback] skipping %s: no ready provider lists it", model,
                )
                continue
            out.append(model)
        return out

    def _listed_ready_provider(self, model: str) -> Optional[LLMProviderConfig]:
        """A ready provider (url + auth) that lists the animator ``model``;
        vision-only providers never serve animator calls."""
        for provider in routed_providers(self.config.llm_providers, vision=False):
            if model in provider.models and provider.url and provider.has_auth():
                return provider
        return None

    def _begin_call_metadata(
        self,
        *,
        provider: LLMProviderConfig,
        model: str,
        task: str,
        mode_hint: PipelineName,
        max_tokens: Optional[int],
        system_prompt: str,
        user_message: str,
        image_count: int,
    ) -> None:
        self.last_call_meta = {
            "provider": provider.name,
            "model": model,
            "task": task,
            "mode_hint": mode_hint.value,
            "transport": "sse" if provider.stream else "json",
            # The output-token limit sent (None: the request carries none).
            "max_tokens": self._token_limit(provider, max_tokens)[1],
            "system_prompt_chars": len(system_prompt),
            "user_message_chars": len(user_message),
            "image_count": image_count,
        }

    def _token_limit(self, provider: LLMProviderConfig, max_tokens: Optional[int]) -> tuple:
        """``(body field, value)`` of the output-token limit, or ``(None, None)``
        when the provider sends none (``token_limit_field == "none"``)."""
        field = provider.token_limit_field
        if field not in ("max_tokens", "max_completion_tokens"):
            return None, None
        return field, max_tokens or self.config.max_tokens

    def _default_model_for_task(self, task: str) -> str:
        if task == "general":
            return (
                self.config.default_general_model
                or self.config.default_animator_model
                or self.config.model_name
            )
        return self.config.default_animator_model or self.config.model_name

    def _fallback_model_for_task(self, task: str) -> str:
        if task == "general":
            return self.config.fallback_general_model
        return self.config.fallback_animator_model

    def _provider_for_model(self, model: str, *, vision: bool = False) -> LLMProviderConfig:
        """The first provider listing ``model`` in ``routed_providers`` order:
        a vision call (``vision``) tries the vision-only providers first; an
        animator call never uses them."""
        for provider in routed_providers(self.config.llm_providers, vision=vision):
            if model in provider.models:
                if not provider.url:
                    raise LLMNetworkError(f"provider {provider.name} of model {model} has no URL")
                if not provider.has_auth():
                    raise LLMAuthError(f"provider {provider.name} of model {model} has no credentials")
                return provider

        available = ", ".join(self.available_models()) or "<none>"
        raise LLMNetworkError(f"no LLM provider serves model {model!r}; available models: {available}")

    def available_models(self) -> List[str]:
        out: List[str] = []
        seen = set()
        for provider in self.config.llm_providers:
            for model in provider.models:
                if model not in seen:
                    out.append(model)
                    seen.add(model)
        return out

    def _message_content(
        self,
        text: str,
        image_urls: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        content: List[Dict[str, Any]] = [{"type": "text", "text": text}]
        for image_url in image_urls or []:
            content.append({"type": "image_url", "image_url": {"url": image_url}})
        return content

    @staticmethod
    def _normalize_image_urls(
        image_url: Optional[str],
        image_urls: Optional[List[str]],
    ) -> List[str]:
        out: List[str] = []
        if image_url:
            out.append(image_url)
        for item in image_urls or []:
            if item:
                out.append(item)
        return out

    def _request_image_url(
        self, provider: LLMProviderConfig, image_url: str, budget: Optional[_CallBudget],
    ) -> str:
        """The image reference put into the request: ``data:`` URIs as they
        are, ``file://`` always inlined, ``http(s)`` inlined (``image_mode``
        ``inline``) or sent as the URL (``url``)."""
        if image_url.startswith("data:"):
            return image_url
        if provider.image_mode == "url" and not is_file_url(image_url):
            return image_url
        return self._image_url_to_data_uri(image_url, **_deadline_kwargs(budget))

    def _build_request_body(
        self,
        provider: LLMProviderConfig,
        model: str,
        system_prompt: str,
        user_message: str,
        *,
        max_tokens: Optional[int],
        image_urls: List[str],
        task: str,
    ) -> Dict[str, Any]:
        """Chat-completions body: built fields first, then the provider's
        extra body (``vision_extra_body`` for ``task="general"`` when it is
        not None), whose keys override built ones. Nothing depends on the
        model name."""
        system_content: Any = system_prompt
        user_content: Any = user_message
        if provider.content_blocks:
            system_content = self._message_content(system_prompt)
            user_content = self._message_content(user_message, image_urls)
        elif image_urls:
            user_content = self._message_content(user_message, image_urls)
        body: Dict[str, Any] = {"model": model}
        limit_field, limit = self._token_limit(provider, max_tokens)
        if limit_field is not None:
            body[limit_field] = limit
        body["stream"] = bool(provider.stream)
        body["messages"] = [
            {"role": "system", "content": system_content},
            {"role": "user", "content": user_content},
        ]
        if provider.stream and provider.stream_usage:
            body["stream_options"] = {"include_usage": True}
        extra = provider.extra_body
        if task == "general" and provider.vision_extra_body is not None:
            extra = provider.vision_extra_body
        body.update(copy.deepcopy(dict(extra or {})))
        return body

    def _generate_raw_text(
        self,
        provider: LLMProviderConfig,
        model: str,
        system_prompt: str,
        user_message: str,
        *,
        max_tokens: Optional[int],
        image_urls: List[str],
        budget: Optional[_CallBudget] = None,
        task: str = "animator",
    ) -> str:
        """One model call on ``provider``: tokens in order (an auth failure
        moves to the next token), with network retries before the first data
        and HTTP 429 backoff within the budget."""
        budget = budget if budget is not None else _CallBudget()
        request_image_urls = [
            self._request_image_url(provider, url, budget) for url in image_urls
        ]
        payload = self._build_request_body(
            provider, model, system_prompt, user_message,
            max_tokens=max_tokens, image_urls=request_image_urls, task=task,
        )
        store = self._call_meta_store()
        store.provider = provider
        try:
            return self._call_with_tokens(provider, model, payload, budget)
        finally:
            store.provider = None

    def _call_with_tokens(
        self, provider: LLMProviderConfig, model: str, payload: Dict[str, Any], budget: _CallBudget,
    ) -> str:
        last_error: Optional[Exception] = None
        for credential_attempt, token in enumerate(provider.tokens, start=1):
            if last_error is not None:
                blocked = budget.retry_block_reason(kind="rotate")
                if blocked:
                    self.last_call_meta["retry_skipped"] = blocked
                    break
            self.last_call_meta["credential_attempt"] = credential_attempt
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            }
            headers.update(provider.extra_headers)
            network_retries_left = max(0, provider.initial_network_retries)
            network_retries = 0
            provider_attempt = 0
            while True:
                provider_attempt += 1
                self.last_call_meta["provider_attempt"] = provider_attempt
                # retry_count keeps counting only the before-first-data
                # network retries; 429 retries are in rate_limit_retries.
                self.last_call_meta["retry_count"] = network_retries
                try:
                    if provider.stream:
                        return self._transport_with_recovery(
                            self._post_stream_and_extract_text, budget,
                            provider.url,
                            headers,
                            payload,
                            provider_name=provider.name,
                            model=model,
                            **_deadline_kwargs(budget),
                        )
                    return self._transport_with_recovery(
                        self._post_and_extract_text, budget,
                        provider.url,
                        headers,
                        payload,
                        provider_name=provider.name,
                        model=model,
                        **_deadline_kwargs(budget),
                    )
                except LLMDeadlineExceeded:
                    # Out of time: not a token failure, never wrapped as
                    # "every token ... failed" and never retried.
                    raise
                except LLMAuthError as exc:
                    last_error = exc
                    break
                except LLMNetworkError as exc:
                    last_error = exc
                    if self.last_call_meta.get("timeout_reason") or self.last_call_meta.get("stream_break"):
                        raise  # no same-target retry via another token
                    http_status = self.last_call_meta.get("http_status")
                    if http_status == 429:
                        if self._wait_before_rate_limit_retry(provider, model, budget):
                            continue
                        break
                    before_first_data = self.last_call_meta.get("first_data_ms") is None
                    transient_status = not (
                        isinstance(http_status, int) and 400 <= http_status < 500
                    )
                    if before_first_data and transient_status and network_retries_left > 0:
                        blocked = budget.retry_block_reason()
                        if blocked:
                            self.last_call_meta["retry_skipped"] = blocked
                            break
                        network_retries_left -= 1
                        network_retries += 1
                        logger.warning(
                            "[LLM retry] %s/%s failed before first SSE data "
                            "(%s: %s), retrying once",
                            provider.name,
                            model,
                            type(exc).__name__,
                            exc,
                        )
                        continue
                    break
                # Any other exception (an empty answer: LLMSchemaError; a
                # content filter: ValueError) is about the answer, not the
                # token: it propagates unchanged, with no other token, no
                # re-send and no all-tokens-failed LLMNetworkError wrapping
                # (which would also start the fallback chain).

        if isinstance(last_error, LLMAuthError):
            raise last_error
        error = LLMNetworkError(
            f"every token of provider {provider.name} failed; last error: {last_error!r}"
        )
        error.http_status = getattr(last_error, "http_status", None)
        raise error

    def _transport_with_recovery(self, transport, budget: _CallBudget, *args, **kwargs) -> str:
        """One complete transport attempt; a recovery always discards its text.

        The explicit overall cap includes recovery calls. The model allowance
        reserves one extra call, shared with the single truncation recovery.
        """
        while True:
            self._reset_response_metadata_for_retry()
            budget.record_call()
            self.last_call_meta.update(budget.as_meta())
            try:
                return transport(*args, **kwargs)
            except LLMNetworkError:
                if self._allow_stream_break_retry(budget):
                    continue
                raise
            finally:
                budget.root.http_attempts.append({
                    k: self.last_call_meta[k] for k in _HTTP_ATTEMPT_FIELDS if k in self.last_call_meta
                })
                self.last_call_meta.update(budget.as_meta())

    def _allow_stream_break_retry(self, budget: _CallBudget) -> bool:
        broken = self.last_call_meta.get("stream_break")
        if not broken:
            return False
        elapsed = float(broken.get("elapsed_ms", 0)) / 1000
        remaining = (budget.request_deadline - time.monotonic()
                     if budget.request_deadline is not None else None)
        needed = max(240.0, elapsed + 30.0)
        if not self.config.stream_break_retry or not budget.root.recovery_allowed:
            reason = "disabled"
        elif not broken.get("had_data"):
            reason = "no_data"
        elif budget.recovery_used:
            reason = "recovery_exhausted"
        elif remaining is None:
            reason = "no_deadline"
        elif remaining < needed:
            reason = "insufficient_time"
        else:
            reason = budget.retry_block_reason() or "allowed"
        allowed = reason == "allowed"
        decision = dict(allowed=allowed, reason=reason, elapsed_ms=broken.get("elapsed_ms"),
                        remaining_seconds=remaining, required_seconds=needed)
        budget.root.extra_meta.setdefault("stream_break_retry", []).append(decision)
        log_event(logger, "stream_break_retry", provider=self.last_call_meta.get("provider"),
                  model=self.last_call_meta.get("model"), **decision)
        if allowed:
            budget.root.stream_break_retries += 1
        return allowed

    def _wait_before_rate_limit_retry(
        self,
        provider: LLMProviderConfig,
        model: str,
        budget: _CallBudget,
    ) -> bool:
        """Sleep before retrying an HTTP 429 when the budget allows it.

        Returns False (no sleep) when no 429 retry is left, or when the wait
        plus another call would pass the call cap or the deadline.
        """
        if budget.rate_limit_retries_left <= 0:
            return False
        wait = self._rate_limit_wait_seconds(budget.rate_limit_retries)
        blocked = budget.retry_block_reason(wait)
        if blocked:
            self.last_call_meta["retry_skipped"] = blocked
            logger.warning(
                "[LLM retry] 429 from %s/%s, not retrying (%s)",
                provider.name, model, blocked,
            )
            return False
        logger.warning(
            "[LLM retry] 429 from %s/%s (retry %d/%d), waiting %.1fs",
            provider.name,
            model,
            budget.rate_limit_retries + 1,
            budget.rate_limit_retries_allowed,
            wait,
        )
        time.sleep(wait)
        budget.record_rate_limit_retry()
        return True

    def _rate_limit_wait_seconds(self, retry_index: int) -> float:
        """Retry-After when parseable, else the configured backoff step;
        capped by llm_rate_limit_max_wait_seconds, with +-20% jitter."""
        cap = max(0.0, float(self.config.llm_rate_limit_max_wait_seconds))
        headers = (self.last_call_meta.get("http_error") or {}).get("headers") or {}
        base = _parse_retry_after(headers.get("retry-after"))
        if base is None:
            backoff = tuple(self.config.llm_rate_limit_backoff_seconds) or (0.0,)
            base = max(0.0, float(backoff[min(retry_index, len(backoff) - 1)]))
        base = min(base, cap)
        return min(base * random.uniform(0.8, 1.2), cap)

    def _reset_response_metadata_for_retry(self) -> None:
        for key in _RESPONSE_META_KEYS:
            self.last_call_meta.pop(key, None)

    def _image_url_to_data_uri(
        self, image_url: str, *, deadline_monotonic: Optional[float] = None,
    ) -> str:
        """Download ``image_url`` as a data URI. With ``deadline_monotonic``
        the download is clamped to the time left and aborted at the deadline
        (``LLMDeadlineExceeded``). A ``file://`` image is read locally (PNG/
        JPEG/WebP/GIF, the request check's cap; one over 16 MiB is downscaled
        first) unless the config disallows file URLs."""
        if image_url.startswith("data:"):
            return image_url
        if is_file_url(image_url):
            return self._file_url_to_data_uri(image_url)

        import requests

        timeout = (self.config.connect_timeout, min(self.config.read_timeout, 60.0))
        now = time.monotonic()
        get_kwargs: Dict[str, Any] = {}
        if deadline_monotonic is not None:
            timeout = clamp_timeout(timeout, deadline_monotonic, now=now)
            get_kwargs["stream"] = True  # body read under the watchdog
        watchdog: Optional[ResponseWatchdog] = None
        try:
            resp = requests.get(image_url, timeout=timeout, **get_kwargs)
            watchdog = ResponseWatchdog(resp, deadline_monotonic, now=now)
            resp.raise_for_status()
            content = resp.content
        except Exception as exc:
            fired = watchdog is not None and watchdog.stop()
            if fired or (
                deadline_monotonic is not None
                and time.monotonic() >= deadline_monotonic - _DEADLINE_SLACK_SECONDS
            ):
                self.last_call_meta["deadline_exceeded"] = "image_download"
                raise LLMDeadlineExceeded(
                    f"image download exceeded the request deadline: {type(exc).__name__}", reason="read_timeout",
                ) from exc
            error = LLMNetworkError(f"inlining the image as base64 failed: {exc}")
            # An HTTP error response (raise_for_status) carries its status.
            error.http_status = getattr(getattr(exc, "response", None), "status_code", None)
            raise error from exc
        if watchdog.stop():  # fired after the read: the body may be cut
            self.last_call_meta["deadline_exceeded"] = "image_download"
            raise LLMDeadlineExceeded("image download exceeded the request deadline", reason="read_timeout")

        content_type = (resp.headers.get("content-type") or "").split(";", 1)[0].strip()
        if not content_type:
            content_type = "image/jpeg"
        encoded = base64.b64encode(content).decode("ascii")
        return f"data:{content_type};base64,{encoded}"

    def _file_url_to_data_uri(self, image_url: str) -> str:
        if not getattr(self.config, "allow_file_urls", True):
            raise LLMNetworkError(f"file:// images are not allowed by this configuration: {image_url}")
        try:
            # The request check's cap, so an accepted image never fails here
            # because of its size: too large to inline as it is, it is downscaled.
            raw = read_file_url(image_url, MAX_LOCAL_IMAGE_BYTES)
            mime = sniff_image(raw)
            if len(raw) > MAX_MODEL_IMAGE_BYTES:
                original_bytes = len(raw)
                raw, mime = downscale_image(raw, MAX_MODEL_IMAGE_SIDE)
                logger.info(
                    "[LLM image] local image of %d bytes downscaled to %d bytes (%s) before inlining",
                    original_bytes, len(raw), mime,
                )
        except (OSError, ValueError) as exc:
            raise LLMNetworkError(f"reading local image failed: {exc}") from exc
        return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"

    def _post_and_extract_text(
        self,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
        *,
        provider_name: str,
        model: str,
        deadline_monotonic: Optional[float] = None,
    ) -> str:
        started = time.monotonic()
        self.last_call_meta.update(
            provider=provider_name,
            model=model,
            transport="json",
            endpoint=redact_url(url),
        )
        read_timeout, clamped = self._deadline_read_timeout(deadline_monotonic, started)
        timeout = (self.config.connect_timeout, read_timeout)
        # With a deadline the body is read after post() returns (stream=True)
        # so the watchdog can abort it there; without one the call is unchanged.
        stream_kwargs: Dict[str, Any] = {} if deadline_monotonic is None else {"stream": True}
        try:
            resp = _http_session().post(url, headers=headers, json=payload, timeout=timeout, **stream_kwargs)
        except Exception as exc:
            self._record_transport_failure(started, exc)
            self._raise_if_deadline(exc, deadline_monotonic, clamped)
            if _is_read_timeout(exc):
                self.last_call_meta["timeout_reason"] = "first_byte_timeout"
                raise LLMNetworkError("timed out waiting for the model response") from exc
            if is_environment_connection_error(exc):
                raise LLMNetworkError(f"cannot connect to the LLM service: {redact_url_in_text(str(exc), url)}") from exc
            raise LLMNetworkError(f"LLM request failed: {redact_url_in_text(str(exc), url)}") from exc

        watchdog = ResponseWatchdog(resp, deadline_monotonic, now=time.monotonic())
        try:
            status = resp.status_code
            self._record_http_response(resp, started)
            if status >= 400:
                self._raise_http_error(resp, headers, payload, started)
            body = resp.text
        except (LLMAuthError, LLMNetworkError):
            watchdog.stop()
            raise  # HTTP status errors from _raise_http_error (status already known)
        except Exception as exc:
            self._raise_if_watchdog_fired(watchdog, exc)
            # Body read failure (only possible with stream=True): same
            # handling as a failure inside post() without a deadline.
            self._record_transport_failure(started, exc)
            self._raise_if_deadline(exc, deadline_monotonic, clamped)
            raise LLMNetworkError(f"LLM request failed: {redact_url_in_text(str(exc), url)}") from exc
        finally:
            if stream_kwargs:
                resp.close()   # read after post() returned: release the connection
        response_json = parse_response_json_or_none(body)
        # Fired after a complete (parseable) body: ignored; otherwise the body
        # may have been cut by the abort and is never used.
        if watchdog.stop() and response_json is None:
            raise self._watchdog_deadline_error(len(body))

        if response_json is not None:
            raise_if_content_filter(response_json)
            self._record_response_envelope(response_json)
        model_text = find_model_text(body).strip()
        if not model_text:
            self.last_call_meta.update(model_output_chars=0, parse_ok=False)
            raise LLMSchemaError("empty model response", model_feedback="模型返回为空")
        self.last_call_meta["model_output_chars"] = len(model_text)
        return model_text

    def _post_stream_and_extract_text(self, *args, **kwargs) -> str:
        dump = self._open_sse_dump()
        try:
            return self._stream_request(*args, **kwargs, dump=dump)
        finally:
            if dump is not None:
                try:
                    dump.close()
                except OSError:
                    pass

    def _post_waiting_for_headers(self, watchdog: ResponseWatchdog, *args, **kwargs):
        """Bound POST even while requests has not exposed a response yet.

        A daemon owns only POST (no parsing or metadata). On expiry the caller
        can return immediately; a late response is shut down by attach(). The
        underlying recv is still bounded by the configured transport timeout.
        Discard that session on expiry so a later attempt cannot reuse it while
        the old worker is finishing. No private socket timeout mutation.
        """
        session = _http_session()
        done = threading.Event()
        outcome: Dict[str, Any] = {}

        def post():
            try:
                resp = session.post(*args, **kwargs)
                watchdog.attach(resp)
                outcome["response"] = resp
            except Exception as exc:
                outcome["error"] = exc
            finally:
                done.set()

        worker = threading.Thread(target=post, name="llm-response-headers", daemon=True)
        worker.start()
        while not done.wait(0.02):
            if watchdog.fired:
                if getattr(_thread_local, "session", None) is session:
                    del _thread_local.session
                raise self._watchdog_error(watchdog, 0)
        if watchdog.fired:
            raise self._watchdog_error(watchdog, 0)
        if "error" in outcome:
            raise outcome["error"]
        return outcome["response"]

    def _stream_request(
        self, url: str, headers: Dict[str, str], payload: Dict[str, Any], *,
        provider_name: str, model: str, deadline_monotonic: Optional[float] = None,
        dump=None,
    ) -> str:
        """Wait for data, then bound idle gaps; comments never reset progress."""
        request_started = time.monotonic()
        self.last_call_meta.update(
            provider=provider_name,
            model=model,
            transport="sse",
            endpoint=redact_url(url),
        )
        read_timeout, clamped = self._deadline_read_timeout(deadline_monotonic, request_started, streaming=True)
        timeout = (self.config.connect_timeout, read_timeout)
        watchdog = ResponseWatchdog(
            None, deadline_monotonic, now=request_started,
            first_byte_timeout=self.config.first_byte_timeout_seconds,
            idle_timeout=self.config.stream_idle_timeout_seconds,
        )
        try:
            resp = self._post_waiting_for_headers(watchdog,
                url, headers=headers, json=payload, timeout=timeout, stream=True,
            )
        except Exception as exc:
            self._record_transport_failure(request_started, exc)
            self._raise_if_watchdog_fired(watchdog, exc)
            self._raise_if_deadline(exc, deadline_monotonic, clamped)
            if _is_read_timeout(exc):
                self.last_call_meta["timeout_reason"] = "first_byte_timeout"
                raise LLMNetworkError("timed out waiting for the first data line from the model") from exc
            if is_environment_connection_error(exc):
                raise LLMNetworkError(f"cannot connect to the LLM service: {redact_url_in_text(str(exc), url)}") from exc
            raise LLMNetworkError(f"LLM request failed: {redact_url_in_text(str(exc), url)}") from exc

        status = resp.status_code
        self.last_call_meta.update(
            http_status=status,
            content_type=resp.headers.get("Content-Type"),
        )
        self._record_trace_id(resp)
        if status >= 400:
            # The status is known: the HTTP error stands even if the watchdog
            # cut its (diagnostic-only) body read.
            try:
                self._raise_http_error(resp, headers, payload, request_started)
            finally:
                watchdog.stop()

        # If the gateway didn't honour stream:true (no event-stream content type),
        # treat the body as a regular JSON response — silently degrade to non-stream.
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if "event-stream" not in content_type:
            # The body is one JSON document: a body aborted by the watchdog
            # either raises or does not parse; a parseable one is complete.
            try:
                body = resp.text
            except Exception as exc:
                self._record_transport_failure(request_started, exc)
                self._raise_if_watchdog_fired(watchdog, exc)
                self._raise_if_deadline(exc, deadline_monotonic, clamped)
                self._record_stream_break(exc, 0, False, request_started)
                raise LLMNetworkError("reading the model response failed") from exc
            finally:
                resp.close()
            self.last_call_meta.update(
                transport="json_fallback",
                elapsed_ms=round((time.monotonic() - request_started) * 1000, 3),
                response_bytes=len(body.encode("utf-8")),
            )
            response_json = parse_response_json_or_none(body)
            if watchdog.stop() and response_json is None:
                raise self._watchdog_error(watchdog, len(body))
            if response_json is not None:
                raise_if_content_filter(response_json)
                self._record_response_envelope(response_json)
            model_text = find_model_text(body).strip()
            if not model_text:
                self.last_call_meta.update(model_output_chars=0, parse_ok=False)
                raise LLMSchemaError("empty model response", model_feedback="模型返回为空")
            self.last_call_meta["model_output_chars"] = len(model_text)
            return model_text

        # SSE streaming path
        full_content = ""
        data_lines = 0
        parsed_chunks = 0
        undecodable_data_lines = 0
        content_chunks = 0
        done_received = False
        first_data_ms: Optional[float] = None
        first_content_ms: Optional[float] = None
        watchdog_fired = False

        try:
            for raw_line in resp.iter_lines(decode_unicode=False):
                if dump is not None:
                    try:
                        dump.write((raw_line if isinstance(raw_line, bytes) else raw_line.encode("utf-8")) + b"\n")
                    except OSError:
                        dump = None
                if watchdog.fired:
                    raise self._watchdog_error(watchdog, len(full_content))
                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    self.last_call_meta["deadline_exceeded"] = "stream"
                    self.last_call_meta["timeout_reason"] = "deadline"
                    raise LLMDeadlineExceeded(
                        f"model output exceeded the request deadline, aborted "
                        f"({len(full_content)} characters received)",
                        reason="stream_deadline",
                    )
                line = decode_sse_line(raw_line)
                if not line:
                    continue
                if not line.startswith("data:"):
                    continue
                watchdog.data_received()
                if watchdog.fired:
                    raise self._watchdog_error(watchdog, len(full_content))
                data_lines += 1
                if first_data_ms is None:
                    first_data_ms = round(
                        (time.monotonic() - request_started) * 1000,
                        3,
                    )
                chunk_text = line.split(":", 1)[1].strip()
                chunk, done = decode_stream_payload(chunk_text)
                if done:
                    done_received = True
                    break
                if chunk is None:
                    undecodable_data_lines += 1
                    continue
                parsed_chunks += 1
                if isinstance(chunk, dict) and chunk.get("object") == "error":
                    raise LLMNetworkError("the model stream returned an error event")
                raise_if_content_filter(chunk)
                self._record_response_envelope(chunk)
                texts = extract_stream_chunk_texts(chunk)
                if texts:
                    if first_content_ms is None:
                        first_content_ms = round(
                            (time.monotonic() - request_started) * 1000,
                            3,
                        )
                    content_chunks += 1
                    full_content += "".join(texts)
        except Exception as exc:
            self.last_call_meta.update(
                elapsed_ms=round((time.monotonic() - request_started) * 1000, 3),
                data_lines=data_lines,
                parsed_chunks=parsed_chunks,
                undecodable_data_lines=undecodable_data_lines,
                content_chunks=content_chunks,
                done_received=done_received,
                first_data_ms=first_data_ms,
                first_content_ms=first_content_ms,
                model_output_chars=len(full_content),
                transport_error_type=type(exc).__name__,
            )
            if not isinstance(exc, LLMDeadlineExceeded):
                # A watchdog abort takes precedence over the socket exception.
                self._raise_if_watchdog_fired(watchdog, exc, len(full_content))
                self._raise_if_deadline(exc, deadline_monotonic, clamped)
                if isinstance(exc, (requests.exceptions.RequestException, urllib3.exceptions.HTTPError,
                                    OSError)):
                    self._record_stream_break(exc, len(full_content), data_lines > 0, request_started)
                    raise LLMNetworkError(f"model output connection broken: {type(exc).__name__}") from exc
            raise
        finally:
            # Stopped as soon as the loop ends, before the close.
            watchdog_fired = watchdog.stop()
            resp.close()

        self.last_call_meta.update(
            elapsed_ms=round((time.monotonic() - request_started) * 1000, 3),
            data_lines=data_lines,
            parsed_chunks=parsed_chunks,
            undecodable_data_lines=undecodable_data_lines,
            content_chunks=content_chunks,
            done_received=done_received,
            first_data_ms=first_data_ms,
            first_content_ms=first_content_ms,
            model_output_chars=len(full_content),
        )
        # The loop may also end quietly (EOF) when the watchdog aborted it;
        # Even a finish-reason chunk must not hide a later watchdog abort.
        if watchdog_fired:
            raise self._watchdog_error(watchdog, len(full_content))

        if full_content.strip():
            model_text = full_content
        else:
            # Server didn't speak OpenAI streaming format — try generic extractor
            # on the whole SSE dump as a last resort.
            model_text = find_model_text(full_content)

        model_text = model_text.strip()
        if not model_text:
            self.last_call_meta.update(model_output_chars=0, parse_ok=False)
            raise LLMSchemaError("empty model response (stream)", model_feedback="模型返回为空 (stream)")
        self.last_call_meta["model_output_chars"] = len(model_text)
        return model_text

    def _record_stream_break(self, exc, received_chars: int, had_data: bool, started: float) -> None:
        self.last_call_meta["stream_break"] = {
            "type": type(exc).__name__, "received_chars": received_chars,
            "elapsed_ms": round((time.monotonic() - started) * 1000, 3), "had_data": had_data,
        }

    def _watchdog_error(self, watchdog: ResponseWatchdog, received_chars: int):
        reason = watchdog.reason or "deadline"
        self.last_call_meta["timeout_reason"] = reason
        if reason == "deadline":
            return self._watchdog_deadline_error(received_chars)
        message = ("timed out waiting for the first data line from the model"
                   if reason == "first_byte_timeout" else "model output idle timeout")
        return LLMNetworkError(f"{message}, connection aborted ({received_chars} characters received)")

    def _watchdog_deadline_error(self, received_chars: int) -> LLMDeadlineExceeded:
        self.last_call_meta["timeout_reason"] = "deadline"
        self.last_call_meta["deadline_exceeded"] = "watchdog"
        return LLMDeadlineExceeded(
            f"model output exceeded the request deadline, connection aborted "
            f"({received_chars} characters received)",
            reason="stream_deadline",
        )

    def _raise_if_watchdog_fired(
        self, watchdog: ResponseWatchdog, exc: BaseException, received_chars: int = 0,
    ) -> None:
        """Stop the timer and map its phase reason; only deadline is a hard
        request timeout. First-data / idle failures may switch models."""
        if watchdog.stop():
            raise self._watchdog_error(watchdog, received_chars) from exc

    def _deadline_read_timeout(
        self, deadline_monotonic: Optional[float], now: float, *, streaming: bool = False,
    ) -> tuple:
        """``(read_timeout, clamped)`` for one HTTP call under a deadline.

        Raises LLMDeadlineExceeded when no time is left at all.
        """
        read_timeout = (max(self.config.first_byte_timeout_seconds, self.config.stream_idle_timeout_seconds)
                        if streaming else float(self.config.read_timeout))
        if deadline_monotonic is None:
            return read_timeout, False
        remaining = deadline_monotonic - now
        if remaining <= 0:
            self.last_call_meta["timeout_reason"] = "deadline"
            self.last_call_meta["deadline_exceeded"] = "before_request"
            raise LLMDeadlineExceeded("request deadline already passed; no model call was made", reason="admission")
        if remaining < read_timeout:
            self.last_call_meta["read_timeout_clamped_s"] = round(remaining, 3)
            return remaining, True
        return read_timeout, False

    def _raise_if_deadline(
        self, exc: BaseException, deadline_monotonic: Optional[float], clamped: bool,
    ) -> None:
        """Turn a transport error at (or caused by) the deadline into LLMDeadlineExceeded."""
        if deadline_monotonic is None:
            return
        at_deadline = time.monotonic() >= deadline_monotonic - _DEADLINE_SLACK_SECONDS
        if at_deadline or (clamped and _is_read_timeout(exc)):
            self.last_call_meta["timeout_reason"] = "deadline"
            self.last_call_meta["deadline_exceeded"] = "read_timeout"
            raise LLMDeadlineExceeded(
                f"model call exceeded the request deadline: {type(exc).__name__}", reason="read_timeout",
            ) from exc

    def _raise_http_error(
        self, resp: requests.Response, headers: dict, payload: dict, started: float,
    ) -> None:
        secrets = self._secret_values(headers, payload)
        try:
            self.last_call_meta["http_error"] = collect_http_error(resp, secrets=secrets)
        except Exception:
            # Diagnostic extraction must never hide the original HTTP failure.
            self.last_call_meta["http_error"] = {"diagnostics_failed": True}
        finally:
            self.last_call_meta["elapsed_ms"] = round((time.monotonic() - started) * 1000, 3)
            try:
                resp.close()
            except Exception:
                self.last_call_meta["http_error"]["close_failed"] = True
        status = resp.status_code
        if status in (401, 403):
            auth_error = LLMAuthError(f"LLM authentication failed: HTTP {status}")
            auth_error.http_status = status
            raise auth_error
        if status >= 500:
            error = LLMNetworkError(f"LLM server error (5xx): HTTP {status}")
        else:
            error = LLMNetworkError(f"LLM HTTP error: HTTP {status}; see llm.http_error for details")
        error.http_status = status
        raise error

    def _record_transport_failure(self, started: float, exc: BaseException) -> None:
        self.last_call_meta.update(
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
            transport_error_type=type(exc).__name__,
        )

    def _record_http_response(self, resp: requests.Response, started: float) -> None:
        self.last_call_meta.update(
            http_status=resp.status_code,
            content_type=resp.headers.get("Content-Type"),
            response_bytes=len(resp.content),
            elapsed_ms=round((time.monotonic() - started) * 1000, 3),
        )
        self._record_trace_id(resp)

    def _current_provider(self) -> Optional[LLMProviderConfig]:
        """The provider of the call in progress on this thread (set by
        ``_generate_raw_text``), or None for a direct transport call."""
        return getattr(self._call_meta_store(), "provider", None)

    def _provider_secrets(self) -> List[str]:
        """Every token, URL userinfo / credential query value, secret
        extra-header value and extra-body key of the current provider (none
        shorter than ``redaction.MIN_SECRET_CHARS``)."""
        provider = self._current_provider()
        if provider is None:
            return []
        secrets = key_secrets(provider.tokens)
        secrets.extend(url_secrets(provider.url))
        secrets.extend(header_secrets(provider.extra_headers))
        secrets.extend(body_secrets(provider.extra_body))
        secrets.extend(body_secrets(provider.vision_extra_body))
        return secrets

    def _secret_values(self, headers: Dict[str, Any], payload: Any) -> List[str]:
        """Values to redact from HTTP error diagnostics: secret request
        headers, secret body keys and every secret of the current provider
        (``llm/redaction.py``)."""
        secrets = header_secrets(headers)
        secrets.extend(body_secrets(payload))
        secrets.extend(self._provider_secrets())
        return [secret for secret in secrets if secret]

    def _record_trace_id(self, resp: Any) -> None:
        """Request id from the provider's ``request_id_header`` (looked up
        case-insensitively) so a call can be traced with the provider. Kept
        only when it is 1-128 printable ASCII characters and contains no
        secret of the provider (``_provider_secrets``)."""
        provider = self._current_provider()
        wanted = (getattr(provider, "request_id_header", "") or "x-request-id").lower()
        try:
            items = list(resp.headers.items())
        except Exception:
            return
        value = next((v for k, v in items if isinstance(k, str) and k.lower() == wanted), None)
        if not isinstance(value, str):
            return
        value = value.strip()
        if not _REQUEST_ID_VALUE.fullmatch(value):
            return
        if any(secret and secret in value for secret in self._provider_secrets()):
            return
        self.last_call_meta["trace_id"] = value

    def _record_response_envelope(self, payload: Dict[str, Any]) -> None:
        reasons = [reason for reason in iter_finish_reasons(payload) if reason]
        if reasons:
            self.last_call_meta["finish_reason"] = reasons[-1]
        usage = payload.get("usage") or payload.get("usageMetadata")
        if isinstance(usage, dict):
            safe_usage = {
                str(key): value
                for key, value in usage.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            completion_details = usage.get("completion_tokens_details")
            if isinstance(completion_details, dict):
                reasoning_tokens = completion_details.get("reasoning_tokens")
                if isinstance(reasoning_tokens, (int, float)) and not isinstance(
                    reasoning_tokens,
                    bool,
                ):
                    safe_usage["reasoning_tokens"] = reasoning_tokens
            if "thoughtsTokenCount" in safe_usage:
                safe_usage["reasoning_tokens"] = safe_usage["thoughtsTokenCount"]
            if safe_usage:
                self.last_call_meta["usage"] = safe_usage
                if "reasoning_tokens" in safe_usage:
                    self.last_call_meta["reasoning_tokens"] = safe_usage["reasoning_tokens"]

    def _parse_model_json(self, model_text: str) -> Any:
        self.last_call_meta["model_output_chars"] = len(model_text)
        try:
            json_text = extract_json_text(model_text)
            try:
                parsed = json.loads(json_text)
            except json.JSONDecodeError as exc:
                repaired = self._repair_trailing_commas(json_text)
                if repaired is None:
                    raise
                json_text, parsed = repaired
                self.last_call_meta.update(json_repaired="trailing_comma", json_repair_error=str(exc))
        except json.JSONDecodeError as exc:
            candidate = locals().get("json_text", model_text)
            self.last_call_meta.update(
                parse_ok=False,
                extracted_json_chars=len(candidate),
                json_error_message=exc.msg,
                json_error_line=exc.lineno,
                json_error_column=exc.colno,
                json_error_position=exc.pos,
                json_balance=json_structure_balance(candidate),
            )
            # The Chinese model_feedback is what a retry tells the model.
            error = LLMSchemaError(f"cannot parse the model response: {exc}",
                                   model_feedback=f"无法解析模型响应: {exc}")
            if self._looks_truncated(self.last_call_meta["json_balance"]):
                finish_reason = self.last_call_meta.get("finish_reason")
                error = LLMSchemaError(
                    f"model output truncated: unclosed JSON (finish_reason={finish_reason}, "
                    f"{len(model_text)} characters received); original error: {exc}",
                    model_feedback=(
                        "模型输出被截断：JSON 未闭合"
                        f"（finish_reason={finish_reason}，"
                        f"已收到 {len(model_text)} 字符）; 原始错误: {exc}"
                    ),
                )
                error.truncated = True
            raise error from exc
        except Exception as exc:
            self.last_call_meta.update(
                parse_ok=False,
                json_error_message=str(exc),
                json_balance=json_structure_balance(model_text),
            )
            raise LLMSchemaError(f"cannot parse the model response: {exc}",
                                 model_feedback=f"无法解析模型响应: {model_feedback_text(exc)}") from exc
        self.last_call_meta.update(
            parse_ok=True,
            extracted_json_chars=len(json_text),
            json_balance=json_structure_balance(json_text),
        )
        return parsed

    @staticmethod
    def _repair_trailing_commas(json_text: str) -> Optional[tuple]:
        """Parse ``json_text`` again after dropping trailing commas only.

        A comma before ``}`` ("Expecting property name enclosed in double
        quotes") can fail every attempt when the retry repeats the same answer.
        Removing such commas cannot change a value; anything else
        still fails. Returns ``(text, parsed)`` or ``None``.
        """
        start, end = json_text.find("{"), json_text.rfind("}")
        if start == -1 or end <= start:
            return None
        fixed = strip_trailing_commas(json_text[start:end + 1])
        if fixed == json_text[start:end + 1]:
            return None
        try:
            return fixed, json.loads(fixed)
        except json.JSONDecodeError:
            return None

    def _looks_truncated(self, balance: Any) -> bool:
        """Unclosed JSON plus no normal stop means the output was cut off."""
        if not isinstance(balance, dict):
            return False
        unclosed = any(
            isinstance(balance.get(key), int) and balance[key] > 0
            for key in ("brace_delta", "bracket_delta", "unterminated_string")
        )
        return unclosed and self.last_call_meta.get("finish_reason") in (None, "length", "max_tokens")

    def _ensure_dict(self, parsed: Any) -> Dict[str, Any]:
        if not isinstance(parsed, dict):
            self.last_call_meta.update(
                schema_ok=False,
                parsed_top_level_type=type(parsed).__name__,
            )
            raise LLMSchemaError(f"the DSL top level must be an object, got {type(parsed).__name__}",
                                 model_feedback=f"DSL 顶层应为对象,实际类型: {type(parsed).__name__}")
        self.last_call_meta.update(schema_ok=True, parsed_top_level_type="dict")
        return parsed
