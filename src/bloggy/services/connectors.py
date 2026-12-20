"""Connector status and local sign-in helpers (ElevenLabs, WordPress)."""

from __future__ import annotations

from typing import Any

from bloggy.core.config import load_config, save_config
from bloggy.core.secrets import (
    default_tts_voice,
    delete_key,
    get_dotenv_key,
    get_key,
    get_stored_key,
    store_key,
)

ELEVENLABS_ENV = "ELEVENLABS_API_KEY"


def _elevenlabs_source() -> tuple[str | None, str | None]:
    """Where the ElevenLabs key comes from: (source, .env path when from a file)."""
    if get_stored_key("elevenlabs"):
        return "stored", None
    found = get_dotenv_key("elevenlabs")
    if found:
        return "dotenv", str(found[1])
    return None, None


def elevenlabs_status() -> dict[str, Any]:
    config = load_config()
    key = get_key("elevenlabs")
    source, dotenv_path = _elevenlabs_source() if key else (None, None)
    provider = config.tts_provider or "elevenlabs"
    voice = default_tts_voice(provider, config.tts_voice)
    return {
        "configured": bool(key),
        "has_key": bool(key),
        "provider": provider,
        "voice": voice,
        "voice_source": (
            "config"
            if (config.tts_voice or "").strip()
            else "ELEVENLABS_VOICE_ID"
            if voice
            else None
        ),
        "env_var": ELEVENLABS_ENV,
        "source": source,
        "dotenv_path": dotenv_path,
    }


def connect_elevenlabs(
    api_key: str = "", voice: str | None = None, *, from_dotenv: bool = False
) -> dict[str, Any]:
    if from_dotenv:
        # Use the key already sitting in .env as it is: nothing is copied into the keychain,
        # so rotating the .env value takes effect without reconnecting.
        found = get_dotenv_key("elevenlabs")
        if not found:
            raise ValueError(
                f"No {ELEVENLABS_ENV} found in a .env file. Put {ELEVENLABS_ENV}=... in "
                ".env in this folder or in ~/.bloggy/.env, or paste the key here."
            )
    else:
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


def set_tts_voice(voice: str) -> dict[str, Any]:
    """Remember the voice new narrations and video voice-overs start with."""
    config = load_config()
    config.tts_voice = (voice or "").strip() or None
    save_config(config)
    return elevenlabs_status()


def list_tts_voices(provider: str | None = None) -> dict[str, Any]:
    """List available voice ids from the currently connected TTS provider."""
    from bloggy.providers.tts import (
        TTSError,
        get_tts_provider,
        resolve_connected_tts_provider,
    )

    config = load_config()
    try:
        provider_name = resolve_connected_tts_provider(config, provider)
    except TTSError as exc:
        return {
            "connected": False,
            "provider": provider or config.tts_provider or "",
            "default_voice": default_tts_voice(
                provider or config.tts_provider, config.tts_voice
            ),
            "voices": [],
            "error": str(exc),
        }
    try:
        client = get_tts_provider(provider_name, config)
        voices = [
            {"id": v.id, "name": v.name, "description": v.description}
            for v in client.list_voices()
            if (v.id or "").strip()
        ]
    except TTSError as exc:
        return {
            "connected": True,
            "provider": provider_name,
            "default_voice": default_tts_voice(provider_name, config.tts_voice),
            "voices": [],
            "error": str(exc),
        }
    return {
        "connected": True,
        "provider": provider_name,
        "default_voice": default_tts_voice(provider_name, config.tts_voice),
        "voices": voices,
        "error": None,
    }
