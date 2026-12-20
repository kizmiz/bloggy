from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Subprocesses started by tests (CLI, fake daemon) inherit this and can never reach the
# developer's OS keychain: keyring raises and Bloggy falls back to its file store under
# the test's temporary BLOGGY_HOME.
ISOLATED_KEYRING_BACKEND = "keyring.backends.fail.Keyring"


@pytest.fixture(autouse=True)
def _isolated_keychain(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict]:
    """Never read or write the developer's real keychain, home or .env from tests.

    In-process code gets an in-memory keychain; every test also gets a throwaway
    BLOGGY_HOME (so `~/.bloggy/secrets.json` and the real config are never read) and
    ignores `.env` files unless a test opts back in.
    """
    import keyring

    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", ISOLATED_KEYRING_BACKEND)
    monkeypatch.setenv("BLOGGY_HOME", str(tmp_path_factory.mktemp("isolated-home")))
    monkeypatch.setenv("BLOGGY_IGNORE_DOTENV", "1")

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
    monkeypatch.setenv("BLOGGY_DISABLE_SCHEDULER", "1")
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
