"""Request time budget shared by every ``generate_dsl`` caller loop.

The model-call deadline of a request is::

    deadline = budget_start + budget - reserve

``budget_start`` is ``config.request_started_monotonic`` (set by the caller
that received the request) when it is a finite number not in the future, else
pipeline start.
``budget`` / ``reserve`` come from ``request_budget_seconds`` /
``postprocess_reserve_seconds``; the particle pipeline also honours the legacy
``particle_*`` aliases when they are explicitly set. A per-request
``timeout_seconds`` (``config.request_timeout_seconds``) replaces the budget,
clamped to ``[MIN_REQUEST_TIMEOUT_SECONDS, budget]``, with reserve
``min(reserve, 20% of it)``.

Before every model call the pipeline asks ``admits(now)``: a call starts only
with at least ``min_attempt_seconds`` left. The estimate is a fixed floor on
purpose, never the previous attempt's duration (a lazy short output takes
~7 s, a full big-poster answer minutes). The deadline itself is passed to
``generate_dsl`` so no retry or model switch starts past it and a running
stream is cut there (``LLMDeadlineExceeded`` -> ``GENERATION_TIMEOUT``).
Inside ``generate_dsl`` a retry or model switch also needs
``min_call_seconds(config)`` left (the same capped floor).
"""

from __future__ import annotations

import logging
import math
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple, Union

from .config import (
    DEFAULT_MIN_ATTEMPT_SECONDS, DEFAULT_POSTPROCESS_RESERVE_SECONDS, DEFAULT_REQUEST_BUDGET_SECONDS,
)
from .core.errors import LLMDeadlineExceeded, ValidationError
from .observability import log_event

# Smallest per-request timeout_seconds honoured; smaller values are raised to it.
MIN_REQUEST_TIMEOUT_SECONDS = 60.0
# With timeout_seconds the post-processing reserve is at most this share of it.
REQUEST_TIMEOUT_RESERVE_FRACTION = 0.2
# min_attempt_seconds never asks for more than this share of the generation
# window (budget - reserve), so a short timeout_seconds still admits attempt 1.
MIN_ATTEMPT_WINDOW_FRACTION = 0.5


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


@dataclass(frozen=True)
class RequestBudget:
    budget_seconds: float
    reserve_seconds: float
    min_attempt_seconds: float
    started: float            # monotonic origin of the budget
    pipeline_started: float
    origin: str               # "request" | "pipeline"
    source: str               # "config" | "particle_alias" | "timeout_seconds"

    @property
    def deadline(self) -> float:
        """``time.monotonic()`` value after which no model output is used."""
        return self.started + self.budget_seconds - self.reserve_seconds

    @property
    def enrichment_deadline(self) -> float:
        """Layer enrichment must end here: the first model call still needs
        ``min_attempt_seconds`` (the admission threshold)."""
        return self.deadline - self.min_attempt_seconds

    @property
    def request_end(self) -> float:
        """Absolute end of the request (budget start + budget, reserve included):
        post-processing and the artifact upload must be done by then."""
        return self.started + self.budget_seconds

    def remaining(self, now: float) -> float:
        return self.deadline - now

    def admits(self, now: float) -> bool:
        """Whether a model call may start at ``now``."""
        return self.remaining(now) >= self.min_attempt_seconds

    def log_fields(self, now: float) -> Dict[str, Any]:
        return {
            "budget_origin": self.origin,
            "budget_source": self.source,
            "budget_seconds": self.budget_seconds,
            "postprocess_reserve_seconds": self.reserve_seconds,
            "min_attempt_seconds": self.min_attempt_seconds,
            "budget_elapsed_ms": round((now - self.started) * 1000, 3),
            "pipeline_elapsed_ms": round((now - self.pipeline_started) * 1000, 3),
            "remaining_seconds": round(self.remaining(now), 3),
        }

    def log_conversion(
        self, logger: logging.Logger, *, trace_id: Optional[str], pipeline: str,
        started: float, now: float, **extra: Any,
    ) -> None:
        """Log the final DSL -> Lottie/GE conversion (local CPU, cannot be
        interrupted): its duration and the budget left after it."""
        log_event(
            logger, "output_conversion_finished", trace_id=trace_id, pipeline=pipeline,
            stage="postprocess",
            conversion_elapsed_ms=round((now - started) * 1000, 3),
            past_model_deadline=now > self.deadline,
            remaining_to_request_end_seconds=round(self.request_end - now, 3),
            **self.log_fields(now), **extra,
        )

    def refuse_attempt(
        self,
        now: float,
        *,
        logger: logging.Logger,
        trace_id: Optional[str],
        pipeline: str,
        attempt: int,
        last_error: Optional[BaseException] = None,
        **extra: Any,
    ) -> LLMDeadlineExceeded:
        """Log a model call refused for lack of time; return the timeout error.

        The caller decides what to raise: with an earlier attempt's error it
        keeps its usual end-of-loop handling (overlap fallback, particle
        clamp, else that error); without one it raises the returned error.
        """
        log_event(
            logger, "llm_attempt_refused", trace_id=trace_id, level=logging.WARNING,
            pipeline=pipeline, stage="llm_generate", attempt=attempt,
            reason="insufficient_time",
            previous_error_type=type(last_error).__name__ if last_error is not None else None,
            **self.log_fields(now), **extra,
        )
        error = LLMDeadlineExceeded(
            f"{max(0.0, self.remaining(now)):.1f}s left is not enough to start model call {attempt} "
            f"(needs at least {self.min_attempt_seconds:.0f}s; budget {self.budget_seconds:.0f}s)",
            reason="admission",
            budget_seconds=self.budget_seconds,
        )
        error.stage = "llm_generate"
        return error


Timeout = Union[float, Tuple[float, float]]


def clamp_timeout(
    timeout: Timeout, deadline_monotonic: Optional[float], *, now: float, floor: float = 0.0,
) -> Timeout:
    """An HTTP timeout (seconds or ``(connect, read)``) clamped to the time left.

    Each part becomes ``min(part, max(floor, deadline - now))``; without a
    deadline it is returned unchanged. With no time left (and no floor) the
    call must not start: ``LLMDeadlineExceeded(reason="admission")``.
    """
    if deadline_monotonic is None:
        return timeout
    left = max(float(floor), deadline_monotonic - now)
    if left <= 0:
        raise LLMDeadlineExceeded("past the request deadline; no network request was sent", reason="admission")
    if isinstance(timeout, tuple):
        return tuple(min(float(part), left) for part in timeout)
    return min(float(timeout), left)


def abort_response(resp: Any) -> None:
    """Shut down a requests response's socket(s), then close it; never raises.

    ``resp.close()`` alone does not wake a ``recv`` blocked in another thread
    (verified with requests 2.32 / urllib3 2.5), ``shutdown(SHUT_RDWR)`` does.
    ``socket.socket.shutdown`` is called unbound so an SSLSocket's TLS state
    is left alone; the reader then sees EOF or a connection error.
    """
    raw = getattr(resp, "raw", None)
    fp = getattr(getattr(raw, "_fp", None), "fp", None)
    for sock in (
        getattr(getattr(raw, "_connection", None), "sock", None),
        getattr(getattr(fp, "raw", None), "_sock", None),
    ):
        if isinstance(sock, socket.socket):
            try:
                socket.socket.shutdown(sock, socket.SHUT_RDWR)
            except Exception:
                pass
    try:
        resp.close()
    except Exception:
        pass


class ResponseWatchdog:
    """Thread-safe deadline / first-data / idle watchdog, started before POST.

    ``attach`` may be called after expiry (late response headers); it closes
    that response immediately. Only ``data_received`` advances the idle clock.
    One timer wakes at the earliest limit, then re-arms if data moved it. No
    socket timeouts are mutated. Legacy callers can supply only a deadline.
    """

    def __init__(
        self, resp: Any, deadline_monotonic: Optional[float], *, now: float,
        first_byte_timeout: Optional[float] = None,
        idle_timeout: Optional[float] = None,
    ) -> None:
        self._resp = resp
        self._lock = threading.Lock()
        self._stopped = False
        self.fired = False
        self.reason: Optional[str] = None
        self._deadline = deadline_monotonic
        self._started = now
        self._clock_started = time.monotonic()
        self._first_byte = first_byte_timeout
        self._idle = idle_timeout
        self._last_data: Optional[float] = None
        self._timer: Optional[threading.Timer] = None
        self._schedule(now)

    def _now(self) -> float:
        # Keep the caller's clock origin (also useful for fake-clock tests).
        return self._started + time.monotonic() - self._clock_started

    def _limits(self) -> list:
        limits = []
        if self._deadline is not None:
            limits.append((self._deadline, "deadline"))
        if self._last_data is None and self._first_byte is not None:
            limits.append((self._started + self._first_byte, "first_byte_timeout"))
        elif self._last_data is not None and self._idle is not None:
            limits.append((self._last_data + self._idle, "stream_idle_timeout"))
        return limits

    def _schedule(self, now: float) -> None:
        limits = self._limits()
        if not limits:
            return
        self._scheduled_at = min(t for t, _ in limits)
        self._timer = threading.Timer(max(0.0, self._scheduled_at - now), self._fire)
        self._timer.daemon = True
        self._timer.name = "response-watchdog"
        self._timer.start()

    def _expire_locked(self, now: float) -> bool:
        if self._stopped or self.fired:
            return False
        # Deadline wins whenever both limits have expired, regardless of order.
        for limit, reason in self._limits():
            if now >= limit:
                self.reason = reason
                self.fired = True
                return True
        return False

    def _fire(self) -> None:
        with self._lock:
            if self._stopped or self.fired:
                return
            now = self._now()
            expired = self._expire_locked(now)
            resp = self._resp
            if not expired:
                self._schedule(now)
        if expired and resp is not None:
            abort_response(resp)

    def attach(self, resp: Any) -> None:
        with self._lock:
            self._resp = resp
            self._expire_locked(self._now())
            expired = self.fired or self._stopped
        if expired:
            abort_response(resp)

    def data_received(self) -> None:
        with self._lock:
            now = self._now()
            expired = self._expire_locked(now)
            if not self.fired and not self._stopped:
                self._last_data = now
                # The first data line can shorten the active limit.
                if self._timer is not None:
                    next_limit = min(t for t, _ in self._limits()) if self._limits() else None
                    if next_limit is not None and next_limit < self._scheduled_at:
                        self._timer.cancel()
                        self._schedule(now)
            resp = self._resp
        if expired and resp is not None:
            abort_response(resp)

    def stop(self) -> bool:
        """Stop immediately and idempotently; return whether it expired."""
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
            return self.fired


def _capped_min_attempt_seconds(config: Any, window_seconds: float) -> float:
    """``config.min_attempt_seconds`` (default when unset/invalid), at least 0
    and at most ``MIN_ATTEMPT_WINDOW_FRACTION`` of the generation window."""
    min_attempt = _finite_number(getattr(config, "min_attempt_seconds", DEFAULT_MIN_ATTEMPT_SECONDS))
    min_attempt = max(0.0, min_attempt if min_attempt is not None else DEFAULT_MIN_ATTEMPT_SECONDS)
    return min(min_attempt, MIN_ATTEMPT_WINDOW_FRACTION * max(0.0, window_seconds))


def min_call_seconds(config: Any, *, particle: bool = False) -> float:
    """``min_attempt_seconds`` of this request's budget, for the LLM client.

    Same rule as the pipelines' admission (``request_budget``), so a 429
    backoff retry, network retry or model switch inside ``generate_dsl``
    needs as much time left as a new attempt. 0 when the budget is invalid
    (the pipeline already refused such a config).
    """
    try:
        return request_budget(config, pipeline_started=0.0, particle=particle).min_attempt_seconds
    except ValidationError:
        return 0.0


def request_budget(config: Any, *, pipeline_started: float, particle: bool = False) -> RequestBudget:
    """Build the request budget from ``config`` (see module docstring)."""
    budget_name, reserve_name = "request_budget_seconds", "postprocess_reserve_seconds"
    # Defaults also cover duck-typed configs (tests, harnesses) without the fields.
    budget = getattr(config, "request_budget_seconds", DEFAULT_REQUEST_BUDGET_SECONDS)
    reserve = getattr(config, "postprocess_reserve_seconds", DEFAULT_POSTPROCESS_RESERVE_SECONDS)
    source = "config"
    if particle:
        alias_budget = getattr(config, "particle_retry_budget_seconds", None)
        alias_reserve = getattr(config, "particle_postprocess_reserve_seconds", None)
        if alias_budget is not None:
            budget, budget_name, source = alias_budget, "particle_retry_budget_seconds", "particle_alias"
        if alias_reserve is not None:
            reserve, reserve_name = alias_reserve, "particle_postprocess_reserve_seconds"
    budget = _finite_number(budget)
    if budget is None or budget <= 0:
        raise ValidationError(f"{budget_name} must be a positive finite number")
    reserve = _finite_number(reserve)
    if reserve is None or reserve < 0:
        raise ValidationError(f"{reserve_name} must be a non-negative finite number")

    timeout = _finite_number(getattr(config, "request_timeout_seconds", None))
    if timeout is not None and timeout > 0:
        budget = min(max(timeout, MIN_REQUEST_TIMEOUT_SECONDS), budget)
        reserve = min(reserve, REQUEST_TIMEOUT_RESERVE_FRACTION * budget)
        source = "timeout_seconds"

    min_attempt = _capped_min_attempt_seconds(config, budget - reserve)

    started = pipeline_started
    origin = "pipeline"
    request_started = _finite_number(getattr(config, "request_started_monotonic", None))
    if request_started is not None and request_started <= pipeline_started:
        started, origin = request_started, "request"
    return RequestBudget(
        budget_seconds=budget,
        reserve_seconds=reserve,
        min_attempt_seconds=min_attempt,
        started=started,
        pipeline_started=pipeline_started,
        origin=origin,
        source=source,
    )
