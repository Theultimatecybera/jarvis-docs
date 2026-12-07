"""Secret and sensitive-content redaction utilities (S-36)."""

from __future__ import annotations

import re
from typing import Any

SENSITIVE_KEYS = {
    "password",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "authorization",
    "api_key",
    "ai_api_key",
    "jwt_secret",
    "private_key",
    "cookie",
    "set-cookie",
    "ticket",
    "ws_ticket",
    "raw_audio",
    "audio",
    "content",
    "message_content",
}

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{12,}\b"), "[REDACTED_API_KEY]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "[REDACTED_JWT]",
    ),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"([?&](?:token|access_token|ticket)=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"-----BEGIN [^-]+-----.*?-----END [^-]+-----", re.DOTALL), "[REDACTED_KEY_BLOCK]"),
]


def redact_text(value: str) -> str:
    """Scrub secret-looking tokens from free-form text."""
    out = value
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def redact_mapping(data: dict[str, Any], *, redact_content: bool = True) -> dict[str, Any]:
    """Recursively redact sensitive fields and secret patterns in dictionaries."""
    cleaned: dict[str, Any] = {}
    for key, val in data.items():
        norm = key.lower().strip()
        if norm in SENSITIVE_KEYS and (
            redact_content or norm not in {"content", "message_content"}
        ):
            cleaned[key] = "[REDACTED]"
            continue
        if isinstance(val, dict):
            cleaned[key] = redact_mapping(val, redact_content=redact_content)
        elif isinstance(val, list):
            cleaned[key] = [
                redact_mapping(item, redact_content=redact_content)
                if isinstance(item, dict)
                else (redact_text(item) if isinstance(item, str) else item)
                for item in val
            ]
        elif isinstance(val, str):
            cleaned[key] = redact_text(val)
        else:
            cleaned[key] = val
    return cleaned
