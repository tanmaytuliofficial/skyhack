"""Constant-time token authentication for SKYDIVE WebSocket and HTTP endpoints."""

from __future__ import annotations

import hmac


def verify_token(provided: str | None, expected: str) -> bool:
    """Validate token using constant-time comparison; rejects empty or mismatched tokens."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.strip().encode("utf-8"), expected.strip().encode("utf-8"))


def redact_secret(text: str, secret: str) -> str:
    """Ensure auth tokens never leak into logs or error messages."""
    if secret and secret in text:
        return text.replace(secret, "[REDACTED]")
    return text
