from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient


def test_health_is_open(app_client: TestClient) -> None:
    response = app_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "sqlite"


def test_profile_requires_token(app_client: TestClient) -> None:
    assert app_client.get("/api/v1/profile").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert app_client.get("/api/v1/profile", headers=bad).status_code == 401


def test_profile_with_bearer(app_client: TestClient, auth: dict[str, str]) -> None:
    response = app_client.get("/api/v1/profile", headers=auth)
    assert response.status_code == 200
    assert response.json()["name"] == ""


def test_web_shell_sets_cookie_for_api(app_client: TestClient) -> None:
    page = app_client.get("/")
    assert page.status_code == 200
    assert "bloggy_token" in app_client.cookies
    response = app_client.get("/api/v1/profile")
    assert response.status_code == 200


def test_profile_roundtrip_and_event(app_client: TestClient, auth: dict[str, str]) -> None:
    updated = app_client.put(
        "/api/v1/profile",
        headers=auth,
        json={
            "name": "Kriti",
            "about": "ML systems and developer tools",
            "interests": ["machine learning", "publishing"],
            "audience": "engineers",
            "website": "https://blog.example",
            "publisher": "wordpress",
            "tone": "direct",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Kriti"

    profile = app_client.get("/api/v1/profile", headers=auth).json()
    assert profile["interests"] == ["machine learning", "publishing"]
    assert profile["website"] == "https://blog.example"
    assert profile["publisher"] == "wordpress"

    events = app_client.get("/api/v1/events/recent", headers=auth).json()["events"]
    assert [event["type"] for event in events] == ["profile.updated"]


def test_unknown_api_route_returns_json_404_not_html(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    response = app_client.get("/api/v1/does-not-exist", headers=auth)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert "not found" in response.json()["detail"].lower()


def test_tts_voices_endpoint_returns_json(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    response = app_client.get("/api/v1/connectors/tts/voices", headers=auth)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert "connected" in body
    assert "voices" in body


def test_tts_voice_preview_endpoint_returns_audio(
    app_client: TestClient, auth: dict[str, str], tmp_path: Path
) -> None:
    from bloggy.agents.schemas import NarrationScript
    from bloggy.core.assets import LocalAssetStore
    from bloggy.core.config import Config, Defaults
    from bloggy.providers.tts import TTSResult, Voice, capabilities_for
    from bloggy.services.audio import AudioService

    class _PreviewTTS:
        name = "elevenlabs"
        capabilities = capabilities_for("elevenlabs")

        def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
            return TTSResult(
                audio=b"preview-bytes", chars=len(script), cost_usd=0.0, format=fmt
            )

        def list_voices(self):
            return [Voice(id="ben", name="Ben")]

    app_client.app.state.audio_service = AudioService(
        config=Config(
            provider="anthropic", model="test-model", decision_model="",
            defaults=Defaults(),
        ),
        narrator=lambda **kwargs: (NarrationScript(script="x"), {}),
        provider_factory=lambda name, cfg: _PreviewTTS(),
        assets=LocalAssetStore(tmp_path / "assets"),
    )
    response = app_client.post(
        "/api/v1/connectors/tts/preview", headers=auth, json={"voice": "ben"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("audio/mpeg")
    assert response.content == b"preview-bytes"
    # A voice the provider does not have is a 400, not a crash.
    bad = app_client.post(
        "/api/v1/connectors/tts/preview", headers=auth, json={"voice": "nobody"}
    )
    assert bad.status_code == 400


def test_set_tts_voice_endpoint_remembers_the_default(
    app_client: TestClient, auth: dict[str, str]
) -> None:
    saved = app_client.post(
        "/api/v1/connectors/tts/voice", headers=auth, json={"voice": "ben"}
    )
    assert saved.status_code == 200
    assert saved.json()["voice"] == "ben"
    # Voice lists report the saved voice as the default new runs start with.
    voices = app_client.get("/api/v1/connectors/tts/voices", headers=auth).json()
    assert voices["default_voice"] == "ben"
    # Blanking the voice clears the default instead of storing whitespace.
    cleared = app_client.post(
        "/api/v1/connectors/tts/voice", headers=auth, json={"voice": "  "}
    )
    assert cleared.status_code == 200
    assert cleared.json()["voice"] == ""
