"""Connector status and local sign-in helpers (ElevenLabs, WordPress)."""

from __future__ import annotations

from typing import Any

from bloggy.core.config import load_config, save_config
from bloggy.core.secrets import delete_key, get_key, store_key

ELEVENLABS_ENV = "ELEVENLABS_API_KEY"


def elevenlabs_status() -> dict[str, Any]:
    config = load_config()
    key = get_key("elevenlabs")
    return {
        "configured": bool(key),
        "has_key": bool(key),
        "provider": config.tts_provider or "elevenlabs",
        "voice": config.tts_voice or "",
        "env_var": ELEVENLABS_ENV,
    }


def connect_elevenlabs(api_key: str, voice: str | None = None) -> dict[str, Any]:
    api_key = (api_key or "").strip()
    if not api_key:
        raise ValueError("Paste an ELEVENLABS_API_KEY to connect ElevenLabs.")
    store_key("elevenlabs", api_key)
    config = load_config()
    config.tts_provider = "elevenlabs"
    if voice is not None:
        config.tts_voice = voice.strip() or None
    save_config(config)
    return elevenlabs_status()


def disconnect_elevenlabs() -> dict[str, Any]:
    delete_key("elevenlabs")
    config = load_config()
    config.tts_provider = None
    save_config(config)
    return elevenlabs_status()
