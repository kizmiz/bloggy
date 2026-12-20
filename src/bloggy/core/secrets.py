"""Provider credential storage: OS keychain first, local file fallback."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import dotenv_values

from bloggy.core.config import bloggy_home, ensure_home

SERVICE = "bloggy"
ENV_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "elevenlabs": "ELEVENLABS_API_KEY",
    "fish": "FISH_AUDIO_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "logfire": "LOGFIRE_TOKEN",
    "telegram": "TELEGRAM_BOT_TOKEN",
    "wordpress": "WORDPRESS_APP_PASSWORD",
}
PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _dotenv_candidates() -> list[Path]:
    seen: list[Path] = []
    for candidate in (Path.cwd() / ".env", PROJECT_ROOT / ".env", bloggy_home() / ".env"):
        if candidate not in seen:
            seen.append(candidate)
    return seen


def get_dotenv_key(provider: str) -> tuple[str, Path] | None:
    """Find a provider key in a .env file. Returns (value, path) when found."""
    env_name = ENV_KEYS.get(provider)
    if not env_name:
        return None
    if os.environ.get("BLOGGY_IGNORE_DOTENV"):
        return None
    for path in _dotenv_candidates():
        if not path.is_file():
            continue
        try:
            values = dotenv_values(path)
        except OSError:
            continue
        value = values.get(env_name)
        if value and value.strip():
            return value.strip(), path
    return None


def get_env_setting(name: str) -> str | None:
    """A plain setting (not a secret) from the environment or a .env file, e.g. a voice id."""
    if os.environ.get(name, "").strip():
        return os.environ[name].strip()
    if os.environ.get("BLOGGY_IGNORE_DOTENV"):
        return None
    for path in _dotenv_candidates():
        if not path.is_file():
            continue
        try:
            values = dotenv_values(path)
        except OSError:
            continue
        value = values.get(name)
        if value and value.strip():
            return value.strip()
    return None


ELEVENLABS_VOICE_ENV = "ELEVENLABS_VOICE_ID"


def default_tts_voice(provider: str | None, configured: str | None = None) -> str:
    """The voice to use when none is picked: the configured one, else ELEVENLABS_VOICE_ID.

    ElevenLabs users often keep the voice id in `.env` next to the API key; for any other
    provider only the configured voice counts.
    """
    if configured and configured.strip():
        return configured.strip()
    if (provider or "elevenlabs").strip().lower() == "elevenlabs":
        return get_env_setting(ELEVENLABS_VOICE_ENV) or ""
    return ""


def _fallback_path() -> Path:
    return bloggy_home() / "secrets.json"


def _read_fallback() -> dict[str, str]:
    path = _fallback_path()
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError, OSError):
        return {}


def _write_fallback(data: dict[str, str]) -> None:
    ensure_home()
    path = _fallback_path()
    path.write_text(json.dumps(data, indent=2) + "\n")
    path.chmod(0o600)


def store_key(provider: str, key: str) -> str:
    """Store a key. Returns 'keychain' or 'file' so callers can warn."""
    try:
        import keyring

        keyring.set_password(SERVICE, provider, key)
        return "keychain"
    except Exception:
        data = _read_fallback()
        data[provider] = key
        _write_fallback(data)
        return "file"


def get_stored_key(provider: str) -> str | None:
    """Key from environment, keychain or Bloggy's own secret file (no .env)."""
    env_name = ENV_KEYS.get(provider)
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    try:
        import keyring

        value = keyring.get_password(SERVICE, provider)
        if value:
            return value
    except Exception:
        pass
    return _read_fallback().get(provider)


def get_key(provider: str) -> str | None:
    """Resolve a key at runtime: env, keychain, Bloggy secrets, then .env."""
    stored = get_stored_key(provider)
    if stored:
        return stored
    found = get_dotenv_key(provider)
    return found[0] if found else None


def write_dotenv_key(
    env_name: str, value: str, directory: Path | None = None
) -> Path:
    """Write or update KEY=value in a local .env file (0600 when possible)."""
    path = (directory or Path.cwd()) / ".env"
    lines = path.read_text().splitlines() if path.exists() else []
    prefix = f"{env_name}="
    replaced = False
    out: list[str] = []
    for line in lines:
        if line.strip().startswith(prefix):
            out.append(f"{env_name}={value}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"{env_name}={value}")
    path.write_text("\n".join(out) + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return path


def delete_key(provider: str) -> None:
    try:
        import keyring

        keyring.delete_password(SERVICE, provider)
    except Exception:
        pass
    data = _read_fallback()
    if provider in data:
        del data[provider]
        _write_fallback(data)
