"""Settings of the public layer splitters, read from the environment only.

- ``KIWIBEAT_SPLITTER``: the provider ``kiwibeat generate`` uses for a
  reference image with ``use_ref_splitter: true`` (``mock``, ``gemini`` or
  ``ming``), and the default of ``kiwibeat split --provider``;
- ``KIWIBEAT_SPLIT_API_KEY``: the provider's API key (required for
  ``gemini`` and ``ming``). It is kept in memory only: never written to disk,
  never logged, and redacted from every error message;
- ``KIWIBEAT_SPLIT_BASE_URL``: the API base URL (default per provider, see
  ``DEFAULT_BASE_URLS``; a full endpoint URL is accepted too);
- ``KIWIBEAT_SPLIT_MODEL``: the model id (default per provider);
- ``KIWIBEAT_SPLIT_TIMEOUT``: seconds to wait for the provider's answer
  (default 300; layer decomposition can take minutes);
- ``KIWIBEAT_SPLIT_SIZE`` (``ming`` only): the ``size`` form field, ``WxH``
  or ``auto``; unset, the field is not sent and the provider chooses.

An invalid value is a ``CONFIG_INVALID`` error; a missing key is
``SPLITTER_NOT_CONFIGURED``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import urlsplit, urlunsplit

from ..config import _config_invalid, _parse_positive_float, _splitter_impl_value
from ..core.errors import SplitterError
from ..llm.redaction import key_secrets, url_secrets

# The public adapters (``mock`` is the test stub, not a provider).
PROVIDERS = ("gemini", "ming")

DEFAULT_BASE_URLS = {
    # Gemini API (Interactions endpoint is <base>/interactions).
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    # OpenAI image-edits protocol (<base>/images/edits). Ant Digital MaaS:
    # KIWIBEAT_SPLIT_BASE_URL=https://maas-api.antdigital.com/v1
    "ming": "https://api.novita.ai/openai/v1",
}
DEFAULT_MODELS = {
    "gemini": "gemini-nano-banana-3",
    "ming": "ming-image-0.1-design-layer",
}
DEFAULT_TIMEOUT_SECONDS = 300.0
CONNECT_TIMEOUT_SECONDS = 30.0
SPLIT_STAGE = "split_reference_image"

_SIZE = re.compile(r"^(auto|[1-9][0-9]{1,4}[x*][1-9][0-9]{1,4})$")


@dataclass(frozen=True)
class SplitterSettings:
    """One public splitter's settings. ``api_key`` is left out of ``repr``."""

    provider: str
    api_key: str = field(repr=False)
    base_url: str = ""
    model: str = ""
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    size: Optional[str] = None

    def __post_init__(self) -> None:
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown splitter provider {self.provider!r}; expected one of {list(PROVIDERS)}")
        if not self.base_url:
            object.__setattr__(self, "base_url", DEFAULT_BASE_URLS[self.provider])
        if not self.model:
            object.__setattr__(self, "model", DEFAULT_MODELS[self.provider])

    def secrets(self) -> List[str]:
        """Values to redact from any text: the key, and the userinfo and
        credential-like query values of the base URL."""
        return _longest_first(key_secrets([self.api_key]) + url_secrets(self.base_url))


def provider_from_env() -> Optional[str]:
    """``KIWIBEAT_SPLITTER`` (None when unset; CONFIG_INVALID when unknown)."""
    return _splitter_impl_value(os.environ.get("KIWIBEAT_SPLITTER"), "KIWIBEAT_SPLITTER")


def load_splitter_settings(provider: str) -> SplitterSettings:
    """The settings of public splitter ``provider`` from the environment."""
    if provider not in PROVIDERS:
        raise _config_invalid(f"splitter provider {provider!r}: expected one of {list(PROVIDERS)}")
    key = os.environ.get("KIWIBEAT_SPLIT_API_KEY", "").strip()
    if not key:
        error = SplitterError(
            f"KIWIBEAT_SPLIT_API_KEY is not set: the {provider} splitter needs the provider's API key "
            "in the environment"
        )
        error.not_configured = True
        error.stage = SPLIT_STAGE
        raise error
    base_url = os.environ.get("KIWIBEAT_SPLIT_BASE_URL", "").strip()
    if base_url:
        _check_base_url(base_url)
    size = os.environ.get("KIWIBEAT_SPLIT_SIZE", "").strip().lower() or None
    if size is not None and not _SIZE.match(size):
        raise _config_invalid(f"KIWIBEAT_SPLIT_SIZE={size!r}: expected WxH (for example 1024x1024) or auto")
    return SplitterSettings(
        provider=provider,
        api_key=key,
        base_url=base_url,
        model=os.environ.get("KIWIBEAT_SPLIT_MODEL", "").strip(),
        timeout_seconds=_parse_positive_float(os.environ.get("KIWIBEAT_SPLIT_TIMEOUT"), DEFAULT_TIMEOUT_SECONDS),
        size=size,
    )


def env_secrets() -> List[str]:
    """Secrets in the splitter environment, read without validating anything
    (for redacting command output even when the settings are invalid)."""
    return _longest_first(
        key_secrets([os.environ.get("KIWIBEAT_SPLIT_API_KEY", "")])
        + url_secrets(os.environ.get("KIWIBEAT_SPLIT_BASE_URL", ""))
    )


def endpoint_url(base_url: str, path: str) -> str:
    """``base_url`` with ``path`` appended to its path (kept when it already
    ends with it); a query string stays at the end."""
    parts = urlsplit(base_url)
    current = parts.path.rstrip("/")
    if not current.endswith(path):
        current += path
    return urlunsplit((parts.scheme, parts.netloc, current, parts.query, ""))


def _check_base_url(url: str) -> None:
    try:
        parts = urlsplit(url)
    except ValueError:
        parts = None
    if parts is None or parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        # The value itself is not echoed: it may carry a credential.
        raise _config_invalid("KIWIBEAT_SPLIT_BASE_URL must be an http(s) URL with a host")


def _longest_first(values: List[str]) -> List[str]:
    return sorted(set(values), key=len, reverse=True)
