"""Bounded, allowlisted diagnostics for failed HTTP responses, not raw bodies."""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from .redaction import usable_secrets

_MAX_BODY = 16384
_MACHINE_VALUE = re.compile(r"[A-Za-z0-9_.:/@+-]{1,192}\Z")
_FIELDS = {
    "code", "status", "type", "reason", "domain", "traceId", "requestId",
    "trace_id", "request_id", "error_code", "errorCode", "retryDelay",
    "quota_metric", "quota_limit", "quota_location", "quota_limit_value",
}
_HEADERS = {
    "x-request-id", "x-trace-id", "request-id", "trace-id", "traceid", "requestid",
    "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests", "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-tokens", "x-ratelimit-reset-tokens",
}


def _safe_value(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # JSON constants such as Infinity should not escape into logs.
        return value if str(value) not in {"nan", "inf", "-inf"} else None
    if not isinstance(value, str) or not _MACHINE_VALUE.fullmatch(value):
        return None
    if any(secret and secret in value for secret in secrets) or re.search(r"(?i)(?:sk-|bearer|cookie|data:)", value):
        return "[REDACTED]"
    return value


def collect_http_error(resp: Any, *, secrets: Iterable[str] = ()) -> dict:
    """Preserve machine codes/IDs even when the upstream error body is unreadable.

    Free-form messages and arbitrary metadata can echo credentials or prompts;
    intentionally omit them. Follow only known error-envelope containers.
    ``secrets`` shorter than ``redaction.MIN_SECRET_CHARS`` are ignored.
    """
    secret_values = tuple(usable_secrets(secrets))
    result: dict = {"headers": {}}
    for key, value in resp.headers.items():
        name = key.lower()
        if name not in _HEADERS:
            continue
        safe = _safe_value(value, secret_values)
        # Retry-After may be an HTTP date, not only a number of seconds.
        if name == "retry-after" and isinstance(value, str) and re.fullmatch(
            r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} [A-Z][a-z]{2} \d{4} \d{2}:\d{2}:\d{2} GMT", value
        ):
            safe = value
        if safe is not None:
            result["headers"][name] = safe

    body = bytearray()
    try:
        for chunk in resp.iter_content(chunk_size=1024):
            if not chunk:
                continue
            body.extend(chunk[:_MAX_BODY + 1 - len(body)])
            if len(body) > _MAX_BODY:
                result.update(body_bytes_sampled=len(body), body_truncated=True)
                return result
    except Exception:
        result.update(body_bytes_sampled=len(body), body_read_failed=True)
        return result
    result.update(body_bytes_sampled=len(body), body_truncated=False)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError):
        result["body_format"] = "non_json"
        return result
    result["body_format"] = "json"
    records: list[dict] = []

    def visit(node: Any, depth: int = 0) -> None:
        if depth > 6 or len(records) >= 12:
            return
        if isinstance(node, list):
            for child in node[:12]:
                visit(child, depth + 1)
        elif isinstance(node, dict):
            record = {}
            for key in sorted(_FIELDS & node.keys()):
                safe = _safe_value(node[key], secret_values)
                if safe is not None:
                    record[key] = safe
            if record:
                records.append(record)
            for key in ("error", "errors", "details", "metadata", "data"):
                if key in node:
                    visit(node[key], depth + 1)

    visit(payload)
    result["records"] = records
    return result
