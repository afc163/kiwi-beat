"""LLM response parsing utilities: OpenAI-compatible and Gemini-style response shapes."""

from __future__ import annotations

import json
import re
from typing import Any, Iterator, List, Optional, Tuple


def extract_json_text(raw_text: str) -> str:
    """Extract a JSON string from a possibly fenced / mixed-content response."""
    text = (raw_text or "").strip()
    if not text:
        error = ValueError("empty model response")
        # What a retry tells the model (wrapped by LLMClient._parse_model_json).
        error.model_feedback = "模型返回为空"
        raise error

    # Strict: whole-string match for properly-paired ```...``` fence.
    fenced_match = re.match(
        r"^```(?:json|javascript|js)?\s*(.*?)\s*```\s*$",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if fenced_match:
        return fenced_match.group(1).strip()

    # Lenient: strip a leading fence even if the closing one is missing or has
    # trailing junk.  Happens when the model omits the closing fence or the
    # stream is truncated mid-output.
    leading_fence = re.match(
        r"^```(?:json|javascript|js)?\s*",
        text,
        flags=re.IGNORECASE,
    )
    if leading_fence:
        text = text[leading_fence.end():]
        text = re.sub(r"\s*```\s*$", "", text)

    for open_char, close_char in (("{", "}"), ("[", "]")):
        start = text.find(open_char)
        end = text.rfind(close_char)
        if start != -1 and end != -1 and end > start:
            candidate = text[start : end + 1]
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                continue

    return text


def strip_trailing_commas(text: str) -> str:
    """Drop commas that directly precede ``}`` or ``]`` outside JSON strings.

    A trailing comma is the one model JSON slip whose repair cannot change any
    value: the caller still parses the result with ``json.loads``, so any
    other defect keeps failing as before. Returns the input unchanged when
    there is nothing to drop.
    """
    out: List[str] = []
    in_string = escaped = False
    pending_comma = -1  # index in ``out`` of a comma seen since the last token
    for ch in text:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch in "}]" and pending_comma >= 0:
            del out[pending_comma]
        if ch == ",":
            pending_comma = len(out)
        elif not ch.isspace():
            pending_comma = -1
        if ch == '"':
            in_string = True
        out.append(ch)
    return "".join(out)


def parse_json_response(raw_text: str) -> Any:
    return json.loads(extract_json_text(raw_text))


def _extract_choices_text(node: Any) -> str:
    """Extract assistant text from OpenAI-compatible ``choices`` response."""
    if not isinstance(node, dict):
        return ""
    choices = node.get("choices")
    if not isinstance(choices, list):
        return ""
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message")
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
            if isinstance(content, list):
                parts = [
                    item.get("text", "").strip()
                    for item in content
                    if isinstance(item, dict) and isinstance(item.get("text"), str)
                ]
                text = "\n".join(part for part in parts if part).strip()
                if text:
                    return text
        text = choice.get("text")
        if isinstance(text, str) and text.strip():
            return text.strip()
    return ""


def _is_chat_envelope(node: Any) -> bool:
    """True for an OpenAI-compatible response object: ``choices`` is a non-empty
    list of objects that each carry ``message``, ``delta`` or ``text``."""
    if not isinstance(node, dict):
        return False
    choices = node.get("choices")
    return (
        isinstance(choices, list) and bool(choices)
        and all(isinstance(choice, dict) and any(key in choice for key in ("message", "delta", "text"))
                for choice in choices)
    )


def _collect_text_candidates(node: Any, candidates: List[str]) -> None:
    if isinstance(node, str):
        text = node.strip()
        if text:
            candidates.append(text)
        return
    if isinstance(node, list):
        for item in node:
            _collect_text_candidates(item, candidates)
        return
    if isinstance(node, dict):
        preferred_keys = (
            "text",
            "content",
            "output_text",
            "result",
            "response",
            "answer",
            "message",
        )
        for key in preferred_keys:
            if key in node:
                _collect_text_candidates(node[key], candidates)


def find_model_text(response_text: str) -> str:
    """Walk the gateway response (which may wrap the model text) and pick the
    candidate string most likely to be the model output."""
    candidates: List[str] = []
    try:
        response_json = json.loads(response_text)
    except json.JSONDecodeError:
        response_json = None

    if response_json is not None:
        choices_text = _extract_choices_text(response_json)
        if choices_text:
            return choices_text
        if _is_chat_envelope(response_json):
            # An OpenAI-style envelope whose answer is empty: report it as empty
            # instead of taking the envelope (or a reasoning field) for the answer.
            return ""

        _collect_text_candidates(response_json, candidates)
        unique: List[str] = []
        seen = set()
        for item in candidates:
            if item not in seen:
                unique.append(item)
                seen.add(item)
        for cand in unique:
            try:
                parse_json_response(cand)
                return cand
            except Exception:
                continue
        if unique:
            return max(unique, key=len)

    return response_text


def is_environment_connection_error(exc: Exception) -> bool:
    """True for local/network connectivity failures unrelated to the prompt."""
    try:
        import requests  # type: ignore
        if isinstance(exc, (requests.exceptions.ConnectTimeout, requests.exceptions.ProxyError)):
            return True
    except Exception:
        pass

    text = str(exc).lower()
    markers = (
        "network is down",
        "network is unreachable",
        "failed to establish a new connection",
        "newconnectionerror",
        "name or service not known",
        "temporary failure in name resolution",
        "nodename nor servname",
        "no route to host",
        "connection refused",
        "eai_again",
    )
    return any(marker in text for marker in markers)


# ---------------------------------------------------------------------------
# SSE streaming helpers
# ---------------------------------------------------------------------------

def decode_sse_line(line: Any) -> str:
    """Decode a raw SSE line (bytes or str) to str."""
    if isinstance(line, bytes):
        return line.decode("utf-8", errors="replace")
    return line


def decode_stream_payload(chunk_text: str) -> Tuple[Optional[dict], bool]:
    """Decode one SSE data payload, including gateways that nest a JSON string
    (or another ``data:`` line) inside the data payload.

    Returns (parsed_dict_or_None, is_done).
    """
    text = (chunk_text or "").strip()

    for _ in range(6):
        if not text:
            return None, False
        if text == "[DONE]":
            return None, True
        if text.startswith("data:"):
            text = text.split(":", 1)[1].strip()
            continue

        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return None, False

        if isinstance(payload, str):
            inner = payload.strip()
            if inner == text:
                return None, False
            text = inner
            continue

        return payload, False

    return None, False


def _extract_text_from_content(content: Any) -> List[str]:
    """Extract text from OpenAI-style content blocks or Gemini content parts."""
    texts: List[str] = []

    if isinstance(content, str):
        if content:
            texts.append(content)
        return texts

    if isinstance(content, list):
        for item in content:
            texts.extend(_extract_text_from_content(item))
        return texts

    if not isinstance(content, dict):
        return texts

    # Gemini thinking parts should not be appended to the final DSL text.
    if content.get("thought") is True:
        return texts

    text = content.get("text")
    if isinstance(text, str) and text:
        texts.append(text)

    nested_content = content.get("content")
    if nested_content is not None:
        texts.extend(_extract_text_from_content(nested_content))

    parts = content.get("parts")
    if parts is not None:
        texts.extend(_extract_text_from_content(parts))

    return texts


def extract_stream_chunk_texts(chunk: dict) -> List[str]:
    """Return incremental model text from common OpenAI / Gemini-style SSE shapes."""
    texts: List[str] = []
    if not isinstance(chunk, dict):
        return texts

    # OpenAI-compatible streaming:
    #   {"choices":[{"delta":{"content":"..."}}]}
    choices = chunk.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            for key in ("delta", "message"):
                slot = choice.get(key)
                if isinstance(slot, dict):
                    texts.extend(_extract_text_from_content(slot.get("content")))

    # Gemini-native streaming:
    #   {"candidates":[{"content":{"parts":[{"text":"..."}]}}]}
    candidates = chunk.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            texts.extend(_extract_text_from_content(candidate.get("content")))

    # Lightweight fallbacks for gateways that flatten the stream payload.
    if not texts:
        for key in ("text", "output_text", "response", "result", "answer"):
            value = chunk.get(key)
            if isinstance(value, str) and value:
                texts.append(value)

    return texts


def iter_finish_reasons(payload: Any) -> Iterator[Optional[str]]:
    """Yield finish_reason values from OpenAI or Gemini response shapes."""
    if not isinstance(payload, dict):
        return

    choices = payload.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if isinstance(choice, dict):
                yield choice.get("finish_reason") or choice.get("finishReason")

    candidates = payload.get("candidates")
    if isinstance(candidates, list):
        for candidate in candidates:
            if isinstance(candidate, dict):
                yield candidate.get("finish_reason") or candidate.get("finishReason")


def raise_if_content_filter(payload: Any) -> None:
    """Raise ValueError if the response was blocked by a content filter. The
    error carries ``content_filter = True`` (``core.error_codes`` reads it)."""
    for reason in iter_finish_reasons(payload):
        if reason == "content_filter":
            error = ValueError(
                "Request blocked by content filter (finish_reason=content_filter). "
                "The prompt or response was flagged by safety systems."
            )
            error.content_filter = True  # type: ignore[attr-defined]
            raise error


def parse_response_json_or_none(response_text: str) -> Optional[dict]:
    """Safely parse a JSON response; return None on failure."""
    try:
        payload = json.loads(response_text)
    except (json.JSONDecodeError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None
