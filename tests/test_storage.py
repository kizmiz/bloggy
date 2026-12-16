from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect, text

from bloggy.core.config import (
    Config,
    Runtime,
    clear_runtime,
    config_path,
    load_config,
    read_runtime,
    save_config,
    write_runtime,
)
from bloggy.core.db import init_engine, make_engine, session_scope
from bloggy.core.migrate import downgrade, upgrade
from bloggy.core.repositories import EventRepository


def test_config_roundtrip(home: Path) -> None:
    config = Config(provider="openai", model="gpt-x", port=8000)
    save_config(config)
    assert config_path().exists()
    assert load_config().provider == "openai"
    assert load_config().port == 8000


def test_runtime_roundtrip(home: Path) -> None:
    write_runtime(Runtime(host="127.0.0.1", port=7373, pid=123))
    runtime = read_runtime()
    assert runtime is not None
    assert runtime.pid == 123
    clear_runtime()
    assert read_runtime() is None


def test_migrations_create_tenant_scoped_tables(home: Path) -> None:
    url = f"sqlite+pysqlite:///{home / 'bloggy.db'}"
    upgrade(url)
    engine = make_engine(url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert {"profiles", "events", "jobs", "alembic_version"} <= tables
    for table in ("profiles", "events", "jobs"):
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert "tenant_id" in columns


def test_migrations_downgrade_and_upgrade(home: Path) -> None:
    url = f"sqlite+pysqlite:///{home / 'bloggy.db'}"
    upgrade(url)
    downgrade(url, "base")
    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert "profiles" not in tables
    upgrade(url)
    assert "profiles" in set(inspect(make_engine(url)).get_table_names())


def test_event_repository_is_tenant_scoped(home: Path) -> None:
    url = f"sqlite+pysqlite:///{home / 'bloggy.db'}"
    upgrade(url)
    init_engine(url)
    with session_scope() as session:
        EventRepository(session, "local").append("test", payload={"n": 1})
        EventRepository(session, "other").append("test", payload={"n": 2})
    with session_scope() as session:
        events = EventRepository(session, "local").since(0)
        assert len(events) == 1
        assert events[0].payload == {"n": 1}


def test_daemon_lock_is_exclusive(home: Path) -> None:
    from bloggy.daemon import acquire_lock

    first = acquire_lock()
    assert first is not None
    second = acquire_lock()
    assert second is None
    first.close()


def test_sqlite_wal_enabled(home: Path) -> None:
    url = f"sqlite+pysqlite:///{home / 'bloggy.db'}"
    engine = make_engine(url)
    with engine.connect() as connection:
        mode = connection.execute(text("PRAGMA journal_mode")).scalar()
    assert str(mode).lower() == "wal"
