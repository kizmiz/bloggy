"""Cloud migration: copy the local SQLite database and assets to AWS (Postgres + S3)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

from sqlalchemy import Integer, create_engine, func, select, text
from sqlalchemy.engine import Engine

from bloggy.core.assets import parse_s3_bucket
from bloggy.core.config import (
    assets_path,
    bloggy_home,
    config_path,
    database_path,
    ensure_home,
    load_config,
    runtime_path,
    save_config,
)
from bloggy.core.migrate import upgrade
from bloggy.core.models import Base

BATCH_SIZE = 500
SKIP_TABLES = {"alembic_version"}


class MigrationError(RuntimeError):
    pass


def normalize_postgres_url(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise MigrationError("A target Postgres URL is required (--to postgresql://...).")
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    if raw.startswith("postgresql+"):
        return raw
    raise MigrationError(
        "Migration target must be a Postgres URL (postgresql://<user>:<password>@host/db)."
    )


def _state_path() -> Path:
    return bloggy_home() / "migration.json"


def _backup_path() -> Path:
    return bloggy_home() / "config.pre-migration.json"


def _source_url() -> str:
    return f"sqlite+pysqlite:///{database_path()}"


def _tables():  # type: ignore[no-untyped-def]
    return [
        table
        for table in Base.metadata.sorted_tables
        if table.name not in SKIP_TABLES
    ]


def _asset_files() -> list[tuple[str, Path]]:
    root = assets_path()
    if not root.exists():
        return []
    files = [path for path in root.rglob("*") if path.is_file()]
    return sorted((path.relative_to(root).as_posix(), path) for path in files)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_state(state: dict[str, Any]) -> None:
    ensure_home()
    path = _state_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    tmp.chmod(0o600)
    tmp.replace(path)


def _read_state() -> dict[str, Any] | None:
    path = _state_path()
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _looks_like_bloggy(pid: int) -> bool:
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    command = (result.stdout or "").strip().lower()
    if not command:
        return True
    return "bloggy" in command or "uvicorn" in command


def stop_daemon() -> bool:
    """Stop the local daemon so the copy sees a quiet database.

    Returns True when no daemon is running or it exited; False if it is still alive.
    """
    path = runtime_path()
    if not path.exists():
        return True
    try:
        pid = int(json.loads(path.read_text()).get("pid") or 0)
    except (OSError, ValueError):
        return True
    if pid <= 0 or not _pid_alive(pid):
        return True
    if not _looks_like_bloggy(pid):
        return True
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    for _ in range(60):
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    for _ in range(20):
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    return not _pid_alive(pid)


def _require_engine(url: str, *, target: bool = False) -> Engine:
    try:
        engine = create_engine(url, pool_pre_ping=True, future=True)
        with engine.connect():
            pass
        return engine
    except Exception as exc:  # noqa: BLE001
        hint = ""
        if target and "psycopg" in str(exc).lower():
            hint = " Install it with: uv pip install 'bloggy[aws]'"
        raise MigrationError(f"Could not connect to {url.split('@')[-1]}: {exc}{hint}") from exc


def _s3_client(region: str | None, client: Any = None) -> Any:
    if client is not None:
        return client
    try:
        import boto3
    except ImportError as exc:
        raise MigrationError(
            "AWS migration needs boto3. Install it with: uv pip install 'bloggy[aws]'"
        ) from exc
    return boto3.client("s3", region_name=region)


def _check_bucket(s3: Any, bucket: str) -> None:
    try:
        s3.head_bucket(Bucket=bucket)
    except Exception as exc:  # noqa: BLE001
        raise MigrationError(
            f"Cannot access S3 bucket {bucket!r}: {exc}. Check AWS credentials and region."
        ) from exc


def plan_migration() -> dict[str, Any]:
    """Describe what would be copied without touching the cloud."""
    source = create_engine(_source_url(), future=True)
    tables: dict[str, int] = {}
    total_rows = 0
    with source.connect() as conn:
        for table in _tables():
            count = int(conn.execute(select(func.count()).select_from(table)).scalar_one())
            tables[table.name] = count
            total_rows += count
    files = _asset_files()
    total_bytes = sum(path.stat().st_size for _, path in files)
    estimate = round(total_rows / 2000 + total_bytes / (5 * 1024 * 1024), 1)
    return {
        "provider": "aws",
        "source_database": str(database_path()),
        "tables": tables,
        "rows": total_rows,
        "assets": len(files),
        "asset_bytes": total_bytes,
        "estimated_seconds": max(1.0, estimate),
    }


def _copy_tables(
    source: Engine, target: Engine, state: dict[str, Any], *, batch_size: int = BATCH_SIZE
) -> dict[str, int]:
    copied: dict[str, int] = {}
    state_tables = state.setdefault("tables", {})
    with source.connect() as src:
        for table in _tables():
            pk_cols = list(table.primary_key.columns)
            if len(pk_cols) != 1:
                raise MigrationError(f"Table {table.name} needs a single-column primary key")
            pk = pk_cols[0]
            last_pk = state_tables.get(table.name)
            count = 0
            while True:
                stmt = select(table).order_by(pk).limit(batch_size)
                if last_pk is not None:
                    stmt = stmt.where(pk > last_pk)
                rows = [dict(row._mapping) for row in src.execute(stmt)]
                if not rows:
                    break
                ids = [row[pk.name] for row in rows]
                with target.begin() as conn:
                    existing = {
                        row._mapping[pk.name]: dict(row._mapping)
                        for row in conn.execute(select(table).where(pk.in_(ids)))
                    }
                    missing = []
                    changed = []
                    for row in rows:
                        current = existing.get(row[pk.name])
                        if current is None:
                            missing.append(row)
                        elif any(
                            _row_signature(current.get(column.name))
                            != _row_signature(row[column.name])
                            for column in table.columns
                        ):
                            changed.append(row)
                    if missing:
                        conn.execute(table.insert(), missing)
                    for row in changed:
                        conn.execute(
                            table.update()
                            .where(pk == row[pk.name])
                            .values(
                                {k: v for k, v in row.items() if k != pk.name}
                            )
                        )
                count += len(missing) + len(changed)
                last_pk = ids[-1]
                state_tables[table.name] = last_pk
                _write_state(state)
                if len(rows) < batch_size:
                    break
            copied[table.name] = count
    return copied


def _sync_postgres_sequences(target: Engine) -> None:
    """Advance SERIAL/identity sequences past copied ids so the next insert works."""
    if target.dialect.name != "postgresql":
        return
    with target.begin() as conn:
        for table in _tables():
            pk_cols = list(table.primary_key.columns)
            if len(pk_cols) != 1 or not isinstance(pk_cols[0].type, Integer):
                continue
            column = pk_cols[0]
            max_id = conn.execute(select(func.max(column)).select_from(table)).scalar()
            sequence = conn.execute(
                text("SELECT pg_get_serial_sequence(:table_name, :column_name)"),
                {"table_name": table.name, "column_name": column.name},
            ).scalar()
            if not sequence:
                continue
            if max_id is None:
                conn.execute(
                    text("SELECT setval(CAST(:seq AS regclass), 1, false)"),
                    {"seq": sequence},
                )
            else:
                conn.execute(
                    text("SELECT setval(CAST(:seq AS regclass), :value, true)"),
                    {"seq": sequence, "value": int(max_id)},
                )


def _copy_assets(
    s3: Any,
    bucket: str,
    prefix: str,
    state: dict[str, Any],
) -> dict[str, int]:
    assets_state = state.setdefault("assets", {})
    uploaded = 0
    skipped = 0
    for key, path in _asset_files():
        object_key = f"{prefix}/{key}" if prefix else key
        data = path.read_bytes()
        local_hash = _sha256(data)
        if key in assets_state:
            try:
                body = s3.get_object(Bucket=bucket, Key=object_key)["Body"]
                remote = body.read() if hasattr(body, "read") else body
                if _sha256(remote) == local_hash:
                    assets_state[key] = {"sha256": local_hash, "size": len(data)}
                    skipped += 1
                    continue
            except Exception:  # noqa: BLE001 - missing/corrupt remote is re-uploaded
                pass
        s3.put_object(Bucket=bucket, Key=object_key, Body=data)
        assets_state[key] = {"sha256": local_hash, "size": len(data)}
        uploaded += 1
        _write_state(state)
    return {"uploaded": uploaded, "skipped": skipped}


def _row_signature(value: Any) -> str:
    import datetime as dt
    from decimal import Decimal

    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str)
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt.UTC)
        return value.astimezone(dt.UTC).isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return repr(value)


def _table_digest(engine: Engine, table: Any) -> str:
    pk_cols = list(table.primary_key.columns)
    order = pk_cols[0] if len(pk_cols) == 1 else table.c.id
    digest = hashlib.sha256()
    with engine.connect() as conn:
        for row in conn.execute(select(table).order_by(order)):
            for value in row:
                digest.update(_row_signature(value).encode("utf-8", errors="replace"))
                digest.update(b"\x1f")
            digest.update(b"\x1e")
    return digest.hexdigest()


def _target_is_empty(target: Engine) -> bool:
    with target.connect() as conn:
        for table in _tables():
            if conn.execute(select(func.count()).select_from(table)).scalar_one():
                return False
    return True


def verify_migration(
    target_url: str,
    bucket: str,
    *,
    region: str | None = None,
    s3_client: Any = None,
) -> dict[str, Any]:
    """Compare row counts and asset checksums between local and cloud."""
    normalized = normalize_postgres_url(target_url)
    name, prefix = parse_s3_bucket(bucket)
    source = create_engine(_source_url(), future=True)
    target = _require_engine(normalized, target=True)
    s3 = _s3_client(region, s3_client)
    _check_bucket(s3, name)
    table_report: dict[str, Any] = {}
    mismatched_tables: list[str] = []
    ok = True
    with source.connect() as src, target.connect() as dst:
        for table in _tables():
            source_count = int(
                src.execute(select(func.count()).select_from(table)).scalar_one()
            )
            target_count = int(
                dst.execute(select(func.count()).select_from(table)).scalar_one()
            )
            digest_match = None
            if source_count or target_count:
                digest_match = (
                    _table_digest(source, table) == _table_digest(target, table)
                )
                if not digest_match:
                    mismatched_tables.append(table.name)
                    ok = False
            table_report[table.name] = {
                "source": source_count,
                "target": target_count,
                "content_match": digest_match,
            }
            if source_count != target_count:
                ok = False
    state = _read_state() or {}
    recorded = state.get("assets") or {}
    local_files = dict(_asset_files())
    expected_keys = sorted(set(local_files) | set(recorded))
    missing: list[str] = []
    mismatched: list[str] = []
    for key in expected_keys:
        object_key = f"{prefix}/{key}" if prefix else key
        try:
            body = s3.get_object(Bucket=name, Key=object_key)["Body"]
            remote = body.read() if hasattr(body, "read") else body
        except Exception:  # noqa: BLE001
            missing.append(key)
            ok = False
            continue
        local_path = local_files.get(key)
        if local_path is not None:
            expected_hash = _sha256(local_path.read_bytes())
        else:
            expected_hash = (recorded.get(key) or {}).get("sha256")
        if expected_hash and _sha256(remote) != expected_hash:
            mismatched.append(key)
            ok = False
    report = {
        "ok": ok,
        "tables": table_report,
        "mismatched_tables": mismatched_tables,
        "assets": {
            "expected": len(expected_keys),
            "checked": len(expected_keys) - len(missing),
            "missing": missing,
            "mismatched": mismatched,
        },
    }
    return report


def _cutover(target_url: str, bucket: str, region: str | None) -> None:
    ensure_home()
    backup = _backup_path()
    current = config_path()
    if not backup.exists():
        if current.exists():
            shutil.copyfile(current, backup)
            backup.chmod(0o600)
        else:
            backup.write_text("{}\n")
            backup.chmod(0o600)
    config = load_config()
    config.database_url = target_url
    config.asset_bucket = bucket
    config.asset_region = region
    save_config(config)


def _remove_local() -> None:
    root = assets_path()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    uploads = bloggy_home() / "uploads"
    if uploads.exists():
        shutil.rmtree(uploads, ignore_errors=True)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{database_path()}{suffix}")
        try:
            candidate.unlink()
        except FileNotFoundError:
            pass


def run_migration(
    target_url: str,
    bucket: str,
    *,
    region: str | None = None,
    resume: bool = False,
    keep_local: bool = True,
    s3_client: Any = None,
    batch_size: int = BATCH_SIZE,
    stop_running_daemon: bool = True,
) -> dict[str, Any]:
    """Copy local data to AWS, verify it, and cut the daemon over on success."""
    normalized = normalize_postgres_url(target_url)
    name, prefix = parse_s3_bucket(bucket)
    if not database_path().exists():
        raise MigrationError(f"Local database not found at {database_path()}")
    plan = plan_migration()
    s3 = _s3_client(region, s3_client)
    _check_bucket(s3, name)

    existing = _read_state()
    if resume and existing:
        if existing.get("target_url") != normalized or existing.get("bucket") != bucket:
            raise MigrationError(
                "Saved migration state is for a different target; "
                "run without --resume to start over."
            )
        state = existing
        # Re-scan tables on resume so existing rows are verified and repaired.
        state["tables"] = {}
    else:
        state = {
            "provider": "aws",
            "target_url": normalized,
            "bucket": bucket,
            "region": region,
            "tables": {},
            "assets": {},
        }
    state["region"] = region

    try:
        upgrade(normalized)
    except Exception as exc:  # noqa: BLE001
        raise MigrationError(f"Could not prepare the Postgres schema: {exc}") from exc
    target_precheck = _require_engine(normalized, target=True)
    if not resume and not _target_is_empty(target_precheck):
        raise MigrationError(
            "The target database is not empty. Use an empty Postgres database, or pass "
            "--resume to continue an interrupted migration."
        )
    if stop_running_daemon and not stop_daemon():
        raise MigrationError(
            "Could not stop the running daemon; close the web UI and retry the migration."
        )
    source = create_engine(_source_url(), future=True)
    target = _require_engine(normalized, target=True)
    _write_state(state)
    copied_tables = _copy_tables(source, target, state, batch_size=batch_size)
    _sync_postgres_sequences(target)
    copied_assets = _copy_assets(s3, name, prefix, state)
    report = verify_migration(normalized, bucket, region=region, s3_client=s3)
    result = {
        "plan": plan,
        "copied": {"tables": copied_tables, "assets": copied_assets},
        "verification": report,
        "cutover": False,
        "kept_local": True,
    }
    if not report["ok"]:
        return result
    _cutover(normalized, bucket, region)
    result["cutover"] = True
    stop_daemon()
    if not keep_local:
        _remove_local()
        try:
            _backup_path().unlink()
        except FileNotFoundError:
            pass
        result["kept_local"] = False
    return result


def rollback_migration() -> dict[str, Any]:
    """Restore the config saved before the last migration."""
    backup = _backup_path()
    if not backup.exists():
        raise MigrationError("No pre-migration config backup found; nothing to roll back.")
    try:
        backup_data = json.loads(backup.read_text())
    except (OSError, ValueError):
        backup_data = {}
    if not backup_data.get("database_url") and not database_path().exists():
        raise MigrationError(
            "The local database was removed by --no-keep-local; cannot roll back."
        )
    ensure_home()
    target = config_path()
    shutil.copyfile(backup, target)
    target.chmod(0o600)
    stop_daemon()
    config = load_config()
    return {
        "rolled_back": True,
        "database_url": config.database_url,
        "asset_bucket": config.asset_bucket,
    }
