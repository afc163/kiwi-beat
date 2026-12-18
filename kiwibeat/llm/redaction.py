"""Which configured values are secrets (shared by the model client and the CLI).

Only values that authenticate are secrets: the API keys, request headers with
a sensitive name, the ``api_key`` / ``token`` keys of a request body, and the
userinfo and credential-like query values of the endpoint URL. A ``Bearer``
prefix is stripped (case-insensitively) so the bare key is caught too, and a
``Cookie`` header is split into its values. Ordinary header values
(``X-Title: kiwibeat``) are never secrets, and neither is any value shorter
than ``MIN_SECRET_CHARS`` (redacting it would blank ordinary text; keys are
never that short).

``redact_url`` is the form of an endpoint URL that may be logged or reported.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, List, Mapping
from urllib.parse import unquote, urlsplit, urlunsplit

# Header names (lower case) whose values are secrets, plus any header whose
# name contains one of the markers.
SECRET_HEADERS = frozenset({"authorization", "cookie", "x-api-key", "api-key"})
SECRET_HEADER_MARKERS = ("key", "token", "secret", "auth")
# Request-body keys whose string values are secrets.
SECRET_BODY_KEYS = ("api_key", "token")
# URL query parameter names (lower case) whose values are secrets, plus any
# name containing one of the markers.
SECRET_QUERY_KEYS = frozenset({"sig", "signature", "password", "pwd"})
SECRET_QUERY_MARKERS = (*SECRET_HEADER_MARKERS, "signature", "password", "credential")
# Shorter values are never secrets.
MIN_SECRET_CHARS = 8

REDACTED = "[REDACTED]"

_BEARER_PREFIX = re.compile(r"(?i)^\s*bearer\s+")


def strip_bearer(value: str) -> str:
    """``value`` without a leading ``Bearer `` (any case), stripped."""
    return _BEARER_PREFIX.sub("", value).strip()


def usable_secrets(values: Iterable[Any]) -> List[str]:
    """The string values of at least ``MIN_SECRET_CHARS`` characters."""
    return [value for value in values if isinstance(value, str) and len(value) >= MIN_SECRET_CHARS]


def is_secret_header(name: Any) -> bool:
    lowered = str(name).lower()
    return lowered in SECRET_HEADERS or any(marker in lowered for marker in SECRET_HEADER_MARKERS)


def is_secret_query_key(name: Any) -> bool:
    lowered = str(name).lower()
    return lowered in SECRET_QUERY_KEYS or any(marker in lowered for marker in SECRET_QUERY_MARKERS)


def key_secrets(keys: Iterable[Any]) -> List[str]:
    """Each API key as given and without a ``Bearer`` prefix."""
    out: List[str] = []
    for key in keys or ():
        if isinstance(key, str) and key.strip():
            out.extend([key.strip(), strip_bearer(key)])
    return usable_secrets(out)


def header_secrets(headers: Mapping[str, Any]) -> List[str]:
    """Values of sensitive headers (``Bearer`` stripped too; cookies split)."""
    out: List[str] = []
    for name, value in (headers or {}).items():
        if not isinstance(value, str) or not is_secret_header(name):
            continue
        out.extend([value, strip_bearer(value)])
        if str(name).lower() == "cookie":
            out.extend(part.partition("=")[2].strip() for part in value.split(";"))
    return usable_secrets(out)


def body_secrets(body: Any) -> List[str]:
    """``api_key`` / ``token`` string values of a request body (top level)."""
    if not isinstance(body, Mapping):
        return []
    return key_secrets(body.get(key) for key in SECRET_BODY_KEYS)


def url_secrets(url: Any) -> List[str]:
    """The userinfo (user name and password) and the values of credential-like
    query parameters of ``url``, as written and percent-decoded."""
    if not isinstance(url, str) or not url.strip():
        return []
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return []
    out: List[str] = []
    userinfo = parts.netloc.rpartition("@")[0]
    for value in userinfo.split(":", 1) if userinfo else ():
        out.extend([value, unquote(value)])
    for item in parts.query.split("&"):
        name, _, value = item.partition("=")
        if value and is_secret_query_key(unquote(name)):
            out.extend([value, unquote(value)])
    return usable_secrets(out)


def _redacted_query(query: str) -> str:
    """Each ``name=value`` as ``name=[REDACTED]``; a bare item (it may be a
    key) as ``[REDACTED]``; empty values stay empty."""
    items = []
    for item in query.split("&"):
        name, sep, value = item.partition("=")
        if sep:
            items.append(f"{name}={REDACTED}" if value else item)
        else:
            items.append(REDACTED if item else item)
    return "&".join(items)


def redact_url(url: str) -> str:
    """``url`` as it may be logged: scheme, host, port, path and query
    parameter names kept; userinfo and every query value replaced by
    ``[REDACTED]``; the fragment dropped."""
    try:
        parts = urlsplit(url)
    except ValueError:
        # Not parseable: keep only what precedes the authority.
        scheme = url.partition("://")[0] if "://" in url else ""
        return f"{scheme}://[REDACTED URL]" if scheme else "[REDACTED URL]"
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"{REDACTED}@{netloc.rpartition('@')[2]}"
    return urlunsplit((parts.scheme, netloc, parts.path, _redacted_query(parts.query), ""))


def redact_url_in_text(text: str, url: str) -> str:
    """``text`` (a transport error message) with the query string and the
    userinfo of ``url`` masked as ``redact_url`` masks them."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return text
    if parts.query:
        text = text.replace(f"?{parts.query}", f"?{_redacted_query(parts.query)}")
    userinfo = parts.netloc.rpartition("@")[0]
    if userinfo:
        text = text.replace(f"{userinfo}@", f"{REDACTED}@")
    return text
