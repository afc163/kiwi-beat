"""HTTP for the public splitters: one POST with timeouts, one retry on
network errors (and on HTTP 429 / 5xx gateway answers), and errors whose
messages never carry the API key, a signed URL's query or a response body
with image data.

Every failure is a ``SplitterError`` (``SPLITTER_FAILED``) or a
``SplitterTimeoutError`` (``SPLITTER_TIMEOUT``) with ``stage`` set; an HTTP
failure also carries ``http_status``. No new exception classes.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Iterable, Optional

import requests

from ..core.errors import SplitterError, SplitterTimeoutError
from ..llm.redaction import REDACTED, redact_url, redact_url_in_text
from .settings import CONNECT_TIMEOUT_SECONDS, SPLIT_STAGE

logger = logging.getLogger(__name__)

# Answers worth one more try: rate limited, or a gateway that did not answer.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RETRY_DELAY_SECONDS = 2.0
MAX_RETRY_AFTER_SECONDS = 30.0
MAX_ERROR_TEXT = 300
# Images a provider returns as links (not inline) are fetched with these.
DOWNLOAD_TIMEOUT = (CONNECT_TIMEOUT_SECONDS, 120.0)
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024

_sleep = time.sleep  # replaced in tests


def redact(text: str, secrets: Iterable[str]) -> str:
    """``text`` with every secret replaced by ``[REDACTED]``."""
    for secret in secrets:
        if secret and secret in text:
            text = text.replace(secret, REDACTED)
    return text


def splitter_error(message: str, secrets: Iterable[str], *, timeout: bool = False,
                   http_status: Optional[int] = None) -> SplitterError:
    """A ``SplitterError`` (``SplitterTimeoutError`` with ``timeout``) with the
    splitter stage and a redacted message."""
    error = (SplitterTimeoutError if timeout else SplitterError)(redact(message, list(secrets)))
    error.stage = SPLIT_STAGE
    if http_status is not None:
        error.http_status = http_status
    return error


def post(
    url: str,
    *,
    provider: str,
    secrets: Iterable[str],
    headers: Dict[str, str],
    timeout_seconds: float,
    json_body: Optional[dict] = None,
    data: Optional[dict] = None,
    files: Optional[list] = None,
    retries: int = 1,
) -> Any:
    """POST and return the decoded JSON answer.

    ``files`` entries must hold bytes (not open files) so a retry can resend
    them. Connection failures (connect timeout included) and HTTP 429 / 5xx
    gateway answers are retried ``retries`` times; a read timeout is not (the
    provider may still be working, and a second call would cost twice).
    Transport exceptions are not chained onto the error: their text can hold
    the full URL, and the message already says what happened.
    """
    secrets = list(secrets)
    shown = redact(redact_url(url), secrets)
    timeout = (CONNECT_TIMEOUT_SECONDS, float(timeout_seconds))
    attempt = 0
    while True:
        started = time.monotonic()
        try:
            response = requests.post(url, headers=headers, json=json_body, data=data, files=files,
                                     timeout=timeout)
        except requests.exceptions.ConnectTimeout as exc:
            if attempt < retries:
                attempt += 1
                _log_retry(provider, shown, "connect timeout", attempt)
                _sleep(RETRY_DELAY_SECONDS)
                continue
            raise splitter_error(
                f"{provider} layer split: could not connect to {shown} within "
                f"{CONNECT_TIMEOUT_SECONDS:.0f}s", secrets, timeout=True) from None
        except requests.exceptions.ReadTimeout as exc:
            raise splitter_error(
                f"{provider} layer split: no answer from {shown} within {timeout_seconds:.0f}s "
                "(raise KIWIBEAT_SPLIT_TIMEOUT for large images)", secrets, timeout=True) from None
        except requests.exceptions.ConnectionError as exc:
            if attempt < retries:
                attempt += 1
                _log_retry(provider, shown, "connection error", attempt)
                _sleep(RETRY_DELAY_SECONDS)
                continue
            raise splitter_error(
                f"{provider} layer split: network error calling {shown}: "
                f"{_transport_text(exc, url, secrets)}", secrets) from None
        except requests.exceptions.RequestException as exc:
            raise splitter_error(
                f"{provider} layer split: request to {shown} failed: {_transport_text(exc, url, secrets)}",
                secrets) from None

        status = int(getattr(response, "status_code", 0) or 0)
        if status in RETRY_STATUSES and attempt < retries:
            attempt += 1
            delay = _retry_after(response)
            _log_retry(provider, shown, f"HTTP {status}", attempt)
            _close(response)
            _sleep(delay)
            continue
        if status >= 400:
            detail = _error_text(response)
            hint = " (check KIWIBEAT_SPLIT_API_KEY)" if status in (401, 403) else ""
            _close(response)
            raise splitter_error(
                f"{provider} layer split: {shown} answered HTTP {status}{hint}"
                + (f": {detail}" if detail else ""), secrets, http_status=status)
        try:
            body = response.json()
        except ValueError:
            raise splitter_error(
                f"{provider} layer split: {shown} answered HTTP {status} with a body that is not JSON",
                secrets, http_status=status) from None
        finally:
            _close(response)
        logger.info("splitter_call_finished provider=%s url=%s status=%s elapsed_ms=%.0f attempts=%d",
                    provider, shown, status, (time.monotonic() - started) * 1000, attempt + 1)
        return body


def download(url: str, *, provider: str, secrets: Iterable[str]) -> bytes:
    """Bytes of an image a provider returned as a link (one try; capped)."""
    secrets = list(secrets)
    shown = redact(redact_url(url), secrets)
    try:
        response = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
    except requests.exceptions.Timeout as exc:
        raise splitter_error(f"{provider} layer split: downloading layer image {shown} timed out",
                             secrets, timeout=True) from None
    except requests.exceptions.RequestException as exc:
        raise splitter_error(
            f"{provider} layer split: downloading layer image {shown} failed: "
            f"{_transport_text(exc, url, secrets)}", secrets) from None
    try:
        status = int(getattr(response, "status_code", 0) or 0)
        if status >= 400:
            raise splitter_error(f"{provider} layer split: layer image {shown} answered HTTP {status}",
                                 secrets, http_status=status)
        content = response.content
    finally:
        _close(response)
    if len(content) > MAX_DOWNLOAD_BYTES:
        raise splitter_error(f"{provider} layer split: layer image {shown} is larger than "
                             f"{MAX_DOWNLOAD_BYTES} bytes", secrets)
    return content


def _retry_after(response: Any) -> float:
    try:
        value = float((getattr(response, "headers", None) or {}).get("Retry-After", ""))
    except (TypeError, ValueError):
        return RETRY_DELAY_SECONDS
    return min(MAX_RETRY_AFTER_SECONDS, max(0.0, value))


def _error_text(response: Any) -> str:
    """The provider's own error message (JSON ``error.message``, ``message``
    or ``errors[].message``), else the start of the text body; one line,
    at most ``MAX_ERROR_TEXT`` characters."""
    text = ""
    try:
        body = response.json()
    except Exception:
        body = None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            text = error["message"]
        elif isinstance(error, str):
            text = error
        elif isinstance(body.get("message"), str):
            text = body["message"]
        elif isinstance(body.get("errors"), list):
            text = "; ".join(str(row.get("message")) for row in body["errors"]
                             if isinstance(row, dict) and row.get("message"))
        else:
            text = json.dumps(body)[:MAX_ERROR_TEXT]
    if not text:
        try:
            text = str(getattr(response, "text", "") or "")
        except Exception:
            text = ""
    text = " ".join(text.split())
    return text[:MAX_ERROR_TEXT] + ("..." if len(text) > MAX_ERROR_TEXT else "")


def _transport_text(exc: BaseException, url: str, secrets: Iterable[str]) -> str:
    text = redact_url_in_text(f"{type(exc).__name__}: {exc}", url)
    return redact(text, list(secrets))[:MAX_ERROR_TEXT]


def _close(response: Any) -> None:
    close = getattr(response, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def _log_retry(provider: str, shown: str, reason: str, attempt: int) -> None:
    logger.warning("splitter_call_retry provider=%s url=%s reason=%s retry=%d", provider, shown, reason, attempt)
