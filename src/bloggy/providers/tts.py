"""Text-to-speech provider interface and adapters (ElevenLabs, Fish Audio)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from bloggy.core.config import Config
from bloggy.core.secrets import get_key


class TTSError(RuntimeError):
    pass


@dataclass(frozen=True)
class Voice:
    id: str
    name: str
    description: str = ""


@dataclass(frozen=True)
class TTSCapabilities:
    cloning: bool = False
    streaming: bool = False
    formats: tuple[str, ...] = ("mp3",)
    per_char_cost: float = 0.0


@dataclass
class TTSResult:
    audio: bytes
    chars: int
    cost_usd: float
    format: str = "mp3"
    duration_s: float | None = None
    meta: dict = field(default_factory=dict)


class TTSProvider(Protocol):
    name: str
    capabilities: TTSCapabilities

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult: ...

    def list_voices(self) -> list[Voice]: ...


class ElevenLabsProvider:
    name = "elevenlabs"
    capabilities = TTSCapabilities(
        cloning=True,
        streaming=True,
        formats=("mp3", "wav"),
        per_char_cost=0.00015,
    )

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "eleven_v4",
        base_url: str = "https://api.elevenlabs.io",
        timeout: float = 180.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = client

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = {"xi-api-key": self.api_key, **kwargs.pop("headers", {})}
        if self._client is not None:
            response = self._client.request(
                method, f"{self.base_url}{path}", headers=headers, **kwargs
            )
        else:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=self.timeout,
                **kwargs,
            )
        if response.status_code >= 400:
            raise TTSError(
                f"ElevenLabs {response.status_code}: {response.text[:300]}"
            )
        return response

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
        if not script.strip():
            raise TTSError("Narration script is empty.")
        if not voice:
            raise TTSError("No ElevenLabs voice id configured.")
        output_format = "mp3_44100_128" if fmt == "mp3" else "wav_44100"
        response = self._request(
            "POST",
            f"/v1/text-to-speech/{voice}",
            params={"output_format": output_format},
            json={"text": script, "model_id": self.model},
        )
        chars = len(script)
        return TTSResult(
            audio=response.content,
            chars=chars,
            cost_usd=round(chars * self.capabilities.per_char_cost, 6),
            format=fmt,
        )

    def list_voices(self) -> list[Voice]:
        response = self._request("GET", "/v1/voices")
        voices = []
        for item in response.json().get("voices", []):
            voices.append(
                Voice(
                    id=str(item.get("voice_id", "")),
                    name=str(item.get("name", "")),
                    description=str(item.get("description") or ""),
                )
            )
        return voices


class FishAudioProvider:
    name = "fish"
    capabilities = TTSCapabilities(
        cloning=True,
        streaming=True,
        formats=("mp3", "wav"),
        per_char_cost=0.000015,
    )

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.fish.audio",
        timeout: float = 180.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = client

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.api_key}", **kwargs.pop("headers", {})}
        if self._client is not None:
            response = self._client.request(
                method, f"{self.base_url}{path}", headers=headers, **kwargs
            )
        else:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                timeout=self.timeout,
                **kwargs,
            )
        if response.status_code >= 400:
            raise TTSError(f"Fish Audio {response.status_code}: {response.text[:300]}")
        return response

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
        if not script.strip():
            raise TTSError("Narration script is empty.")
        if not voice:
            raise TTSError("No Fish Audio reference id configured.")
        response = self._request(
            "POST",
            "/v1/tts",
            json={"text": script, "reference_id": voice, "format": fmt},
        )
        chars = len(script)
        return TTSResult(
            audio=response.content,
            chars=chars,
            cost_usd=round(chars * self.capabilities.per_char_cost, 6),
            format=fmt,
        )

    def list_voices(self) -> list[Voice]:
        response = self._request("GET", "/model", params={"page_size": 50})
        body = response.json()
        items = body.get("items", body if isinstance(body, list) else [])
        return [
            Voice(
                id=str(item.get("_id") or item.get("id") or ""),
                name=str(item.get("title") or item.get("name") or ""),
                description=str(item.get("description") or ""),
            )
            for item in items
        ]


TTS_PROVIDERS = {
    "elevenlabs": ElevenLabsProvider,
    "fish": FishAudioProvider,
}


def capabilities_for(provider: str) -> TTSCapabilities:
    cls = TTS_PROVIDERS.get(provider)
    if cls is None:
        raise ValueError(f"Unknown TTS provider: {provider}")
    return cls.capabilities


def get_tts_provider(name: str, config: Config | None = None) -> TTSProvider:
    cls = TTS_PROVIDERS.get(name)
    if cls is None:
        raise ValueError(f"Unknown TTS provider: {name}")
    key = get_key(name)
    if not key:
        raise TTSError(
            f"No API key for {name}. Add it in `bloggy init` or set the env variable."
        )
    return cls(key)


def resolve_connected_tts_provider(
    config: Config,
    provider: str | None = None,
    *,
    require_key: bool = True,
) -> str:
    """Resolve the active connected TTS provider name, or raise TTSError if none is connected."""
    explicit = (provider or "").strip().lower()
    if explicit:
        if explicit not in TTS_PROVIDERS:
            raise ValueError(f"Unknown TTS provider: {explicit}")
        if require_key and not get_key(explicit):
            raise TTSError(
                f"TTS provider '{explicit}' is not connected. Add its API key in Connectors "
                "or `bloggy tts setup`."
            )
        return explicit
    configured = (config.tts_provider or "").strip().lower()
    if configured and configured in TTS_PROVIDERS:
        if not require_key or get_key(configured):
            return configured
    for candidate in ("elevenlabs", "fish"):
        if get_key(candidate):
            return candidate
    raise TTSError(
        "No TTS voice provider is connected. Connect ElevenLabs or Fish Audio before "
        "attaching audio to video."
    )


def verify_tts_voice(
    provider_name: str,
    voice_id: str | None,
    *,
    config: Config,
    provider_factory: Callable[[str, Config], TTSProvider] | None = None,
) -> tuple[TTSProvider, Voice, list[Voice]]:
    """Verify that a voice id is available from the connected TTS provider."""
    factory = provider_factory or get_tts_provider
    client = factory(provider_name, config)
    voices = [v for v in client.list_voices() if (v.id or "").strip()]
    if not voices:
        raise TTSError(
            f"Connected TTS provider '{provider_name}' returned no available voices."
        )
    wanted = (voice_id or "").strip()
    if not wanted:
        sample = ", ".join(
            f"{v.id} ({v.name})" if v.name else v.id for v in voices[:5]
        )
        raise ValueError(
            f"A voice id from {provider_name} is required when audio is attached to video. "
            f"Available voices: {sample}."
        )
    for voice in voices:
        if voice.id == wanted:
            return client, voice, voices
    sample = ", ".join(f"{v.id} ({v.name})" if v.name else v.id for v in voices[:5])
    raise ValueError(
        f"Voice id '{wanted}' is not available from connected provider '{provider_name}'. "
        f"Available voices: {sample}."
    )
