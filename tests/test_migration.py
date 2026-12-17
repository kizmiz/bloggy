from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select

from bloggy.core.assets import S3AssetStore
from bloggy.core.config import assets_path, load_config


class FakeS3Error(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def head_bucket(self, Bucket: str) -> None:  # noqa: N803
        return None

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> None:  # noqa: N803
        self.objects[(Bucket, Key)] = bytes(Body)

    def get_object(self, Bucket: str, Key: str):  # noqa: N803
        if (Bucket, Key) not in self.objects:
            raise FakeS3Error("NoSuchKey")
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def head_object(self, Bucket: str, Key: str):  # noqa: N803
        if (Bucket, Key) not in self.objects:
            raise FakeS3Error("404")
        return {}

    def delete_object(self, Bucket: str, Key: str) -> None:  # noqa: N803
        self.objects.pop((Bucket, Key), None)


def test_s3_asset_store_roundtrip() -> None:
    fake = FakeS3()
    store = S3AssetStore("bucket", prefix="bloggy", client=fake)
    location = store.put("a/b.txt", b"hello")
    assert location == "s3://bucket/bloggy/a/b.txt"
    assert store.exists("a/b.txt")
    assert store.open("a/b.txt").read() == b"hello"
    store.delete("a/b.txt")
    assert not store.exists("a/b.txt")


def test_migration_copy_verify_cutover_and_rollback(
    db: str, home: Path, tmp_path, monkeypatch
) -> None:
    from bloggy.core import migration
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import RunRepository

    with session_scope() as session:
        RunRepository(session).create("cloud topic", config={"a": 1})
    assets_path().mkdir(parents=True, exist_ok=True)
    (assets_path() / "note.bin").write_bytes(b"asset-bytes")

    target_url = f"sqlite+pysqlite:///{tmp_path / 'target.db'}"
    monkeypatch.setattr(migration, "normalize_postgres_url", lambda url: target_url)
    monkeypatch.setattr(
        migration,
        "_require_engine",
        lambda url, *, target=False: create_engine(url, future=True),
    )

    plan = migration.plan_migration()
    assert plan["tables"]["runs"] == 1
    assert plan["assets"] == 1

    fake = FakeS3()
    result = migration.run_migration(
        "postgresql://host/db",
        "s3://bucket/prefix",
        region="us-east-1",
        s3_client=fake,
        stop_running_daemon=False,
    )
    assert result["verification"]["ok"] is True
    assert result["cutover"] is True
    assert result["kept_local"] is True
    assert ("bucket", "prefix/note.bin") in fake.objects

    config = load_config()
    assert config.database_url == target_url
    assert config.asset_bucket == "s3://bucket/prefix"
    assert config.asset_region == "us-east-1"
    assert migration._backup_path().exists()

    target = create_engine(target_url, future=True)
    runs_table = next(table for table in migration._tables() if table.name == "runs")
    with target.connect() as conn:
        assert conn.execute(select(func.count()).select_from(runs_table)).scalar() == 1

    again = migration.run_migration(
        "postgresql://host/db",
        "s3://bucket/prefix",
        region="us-east-1",
        resume=True,
        s3_client=fake,
        stop_running_daemon=False,
    )
    assert again["verification"]["ok"] is True
    assert again["copied"]["assets"]["uploaded"] == 0
    assert again["copied"]["assets"]["skipped"] == 1

    rolled = migration.rollback_migration()
    assert rolled["rolled_back"] is True
    restored = load_config()
    assert restored.database_url is None
    assert restored.asset_bucket is None


def test_migration_verify_detects_mismatch(db: str, home: Path, tmp_path, monkeypatch) -> None:
    from bloggy.core import migration
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import RunRepository

    with session_scope() as session:
        RunRepository(session).create("topic")
    assets_path().mkdir(parents=True, exist_ok=True)
    (assets_path() / "note.bin").write_bytes(b"asset-bytes")
    target_url = f"sqlite+pysqlite:///{tmp_path / 'target.db'}"
    monkeypatch.setattr(migration, "normalize_postgres_url", lambda url: target_url)
    monkeypatch.setattr(
        migration,
        "_require_engine",
        lambda url, *, target=False: create_engine(url, future=True),
    )
    fake = FakeS3()
    migration.run_migration(
        "postgresql://host/d",
        "s3://bucket",
        s3_client=fake,
        stop_running_daemon=False,
    )
    fake.objects[("bucket", "note.bin")] = b"tampered"
    report = migration.verify_migration("postgresql://host/d", "s3://bucket", s3_client=fake)
    assert report["ok"] is False
    assert report["assets"]["mismatched"] == ["note.bin"]


def test_migration_rejects_non_postgres_target() -> None:
    from bloggy.core import migration

    with pytest.raises(migration.MigrationError):
        migration.normalize_postgres_url("mysql://x/y")


def test_rollback_refuses_when_local_database_removed(
    db: str, home: Path, tmp_path, monkeypatch
) -> None:
    from bloggy.core import migration
    from bloggy.core.config import database_path

    target_url = f"sqlite+pysqlite:///{tmp_path / 'target.db'}"
    monkeypatch.setattr(migration, "normalize_postgres_url", lambda url: target_url)
    monkeypatch.setattr(
        migration,
        "_require_engine",
        lambda url, *, target=False: create_engine(url, future=True),
    )
    migration.run_migration(
        "postgresql://host/db",
        "s3://bucket",
        s3_client=FakeS3(),
        stop_running_daemon=False,
    )
    database_path().unlink()
    with pytest.raises(migration.MigrationError, match="removed"):
        migration.rollback_migration()


def test_migration_refuses_nonempty_target_and_detects_content_mismatch(
    db: str, home: Path, tmp_path, monkeypatch
) -> None:
    from bloggy.core import migration
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import RunRepository

    with session_scope() as session:
        RunRepository(session).create("source topic")
    target_url = f"sqlite+pysqlite:///{tmp_path / 'target.db'}"
    monkeypatch.setattr(migration, "normalize_postgres_url", lambda url: target_url)
    monkeypatch.setattr(
        migration,
        "_require_engine",
        lambda url, *, target=False: create_engine(url, future=True),
    )
    # Pre-populate target with unrelated data.
    from bloggy.core.migrate import upgrade

    upgrade(target_url)
    target = create_engine(target_url, future=True)
    runs_table = next(table for table in migration._tables() if table.name == "runs")
    with target.begin() as conn:
        conn.execute(
            runs_table.insert(),
            [
                {
                    "tenant_id": "local",
                    "topic": "unrelated",
                    "status": "queued",
                    "config": {},
                    "usage": {},
                    "agent_usage": {},
                    "created_at": datetime.now(UTC),
                    "updated_at": datetime.now(UTC),
                }
            ],
        )
    with pytest.raises(migration.MigrationError, match="not empty"):
        migration.run_migration(
            "postgresql://host/db",
            "s3://bucket",
            s3_client=FakeS3(),
            stop_running_daemon=False,
        )
    # With --resume, verification must catch the content mismatch.
    report = migration.verify_migration(
        "postgresql://host/db", "s3://bucket", s3_client=FakeS3()
    )
    assert report["ok"] is False
    assert "runs" in report["mismatched_tables"]


def test_row_signature_treats_naive_and_aware_datetimes_as_equal() -> None:
    from datetime import datetime

    from bloggy.core.migration import _row_signature

    naive = datetime(2026, 1, 1, 10, 0, 0)
    aware = datetime(2026, 1, 1, 10, 0, 0, tzinfo=UTC)
    assert _row_signature(naive) == _row_signature(aware)
    shifted = datetime(2026, 1, 1, 15, 30, 0, tzinfo=UTC)
    assert _row_signature(naive) != _row_signature(shifted)


def test_resume_repairs_tampered_rows_and_assets(
    db: str, home: Path, tmp_path, monkeypatch
) -> None:
    from bloggy.core import migration
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import RunRepository

    with session_scope() as session:
        RunRepository(session).create("original topic")
    assets_path().mkdir(parents=True, exist_ok=True)
    (assets_path() / "note.bin").write_bytes(b"good-bytes")
    target_url = f"sqlite+pysqlite:///{tmp_path / 'target.db'}"
    monkeypatch.setattr(migration, "normalize_postgres_url", lambda url: target_url)
    monkeypatch.setattr(
        migration,
        "_require_engine",
        lambda url, *, target=False: create_engine(url, future=True),
    )
    fake = FakeS3()
    first = migration.run_migration(
        "postgresql://host/db", "s3://bucket", s3_client=fake, stop_running_daemon=False
    )
    assert first["verification"]["ok"] is True
    # Tamper target row and remote asset.
    target = create_engine(target_url, future=True)
    runs_table = next(table for table in migration._tables() if table.name == "runs")
    with target.begin() as conn:
        conn.execute(runs_table.update().values(topic="tampered"))
    fake.objects[("bucket", "note.bin")] = b"bad"
    resumed = migration.run_migration(
        "postgresql://host/db",
        "s3://bucket",
        resume=True,
        s3_client=fake,
        stop_running_daemon=False,
    )
    assert resumed["verification"]["ok"] is True
    assert fake.objects[("bucket", "note.bin")] == b"good-bytes"
    with target.connect() as conn:
        topic = conn.execute(select(runs_table.c.topic)).scalar_one()
    assert topic == "original topic"
