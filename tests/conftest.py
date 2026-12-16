from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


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
