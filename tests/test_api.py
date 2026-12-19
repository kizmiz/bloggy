from __future__ import annotations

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
