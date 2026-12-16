"""Turn provider exceptions into short, human-readable messages."""

from __future__ import annotations

import ast
import re
from typing import Any

_STATUS_RE = re.compile(r"status_code:\s*(\d{3})")
_BODY_RE = re.compile(r"body:\s*(\{.*\})\s*$", re.DOTALL)
_MESSAGE_RE = re.compile(r"['\"]message['\"]:\s*['\"](.*?)['\"]")


def _extract_message(text: str) -> tuple[int | None, str | None, str | None]:
    status = None
    match = _STATUS_RE.search(text)
    if match:
        status = int(match.group(1))
    body: Any = None
    body_match = _BODY_RE.search(text)
    if body_match:
        try:
            body = ast.literal_eval(body_match.group(1))
        except (ValueError, SyntaxError):
            body = None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            code = error.get("code") or error.get("type")
            if isinstance(message, str):
                return status, message, str(code) if code else None
    if "'type': 'error'" in text or '"type": "error"' in text or body_match:
        message_match = _MESSAGE_RE.search(text)
        if message_match:
            return status, message_match.group(1), None
    return status, None, None


def clean_error_text(text: str) -> str:
    """Strip raw JSON provider bodies and return a concise message."""
    if not text:
        return text
    status, message, _code = _extract_message(text)
    if message is None:
        return text
    lowered = text.lower()
    is_anthropic = any(word in lowered for word in ("anthropic", "claude", "model_name"))
    provider = "Anthropic" if is_anthropic else "Provider"
    if status == 401:
        return f"{provider} rejected the API key (401). Check the key with `bloggy init`."
    if status == 403:
        return f"{provider} denied access (403). Check the key and model permissions."
    if status == 429:
        return f"{provider} rate limit reached (429). Try again in a moment."
    if status is not None and status >= 500:
        return f"{provider} had a server error ({status}). Try again in a moment."
    if status is not None:
        return f"{provider} rejected the request ({status}): {message}"
    return f"{provider} request failed: {message}"


def clean_provider_error(exc: Exception) -> str:
    return clean_error_text(str(exc))
