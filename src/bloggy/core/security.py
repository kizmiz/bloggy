"""Local bearer-token security. The daemon binds loopback and requires this token."""

from __future__ import annotations

import hmac
import secrets

from bloggy.core.config import ensure_home, token_path


def ensure_token() -> str:
    path = token_path()
    if path.exists():
        token = path.read_text().strip()
        if token:
            return token
    ensure_home()
    token = secrets.token_urlsafe(32)
    write_token(token)
    return token


def write_token(token: str) -> None:
    ensure_home()
    path = token_path()
    path.write_text(token + "\n")
    path.chmod(0o600)


def read_token() -> str | None:
    path = token_path()
    if not path.exists():
        return None
    token = path.read_text().strip()
    return token or None


def verify_token(provided: str | None) -> bool:
    expected = read_token()
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided, expected)
