from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _isolated_keychain(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    """Never read or write the developer's real OS keychain from tests."""
    import keyring

    store: dict[tuple[str, str], str] = {}

    def set_password(service: str, name: str, value: str) -> None:
        store[(service, name)] = value

    def get_password(service: str, name: str) -> str | None:
        return store.get((service, name))

    def delete_password(service: str, name: str) -> None:
        store.pop((service, name), None)

    monkeypatch.setattr(keyring, "set_password", set_password)
    monkeypatch.setattr(keyring, "get_password", get_password)
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    for env_name in (
        "WORDPRESS_APP_PASSWORD",
        "ELEVENLABS_API_KEY",
        "FISH_AUDIO_API_KEY",
        "OPENROUTER_API_KEY",
        "TELEGRAM_BOT_TOKEN",
    ):
        monkeypatch.delenv(env_name, raising=False)
    yield store


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    target = tmp_path / "home"
    target.mkdir(parents=True)
    monkeypatch.setenv("BLOGGY_HOME", str(target))
    from bloggy.core import db, telemetry

    monkeypatch.setattr(telemetry, "get_token", lambda: None)
    monkeypatch.setattr(telemetry, "_configured", False)
    monkeypatch.setenv("BLOGGY_DISABLE_TELEGRAM", "1")
    db._engine = None
    db._session_factory = None
    yield target
    if db._engine is not None:
        db._engine.dispose()
    db._engine = None
    db._session_factory = None


@pytest.fixture()
def db(home: Path) -> str:
    from bloggy.core.db import init_engine
    from bloggy.core.migrate import upgrade

    url = f"sqlite+pysqlite:///{home / 'bloggy.db'}"
    upgrade(url)
    init_engine(url)
    return url


@pytest.fixture()
def app_client(home: Path) -> Iterator[TestClient]:
    from bloggy.api.app import create_app

    app = create_app()
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def token(home: Path) -> str:
    from bloggy.core.security import ensure_token

    return ensure_token()


@pytest.fixture()
def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
