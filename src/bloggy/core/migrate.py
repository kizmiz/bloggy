"""Programmatic Alembic migrations, shared by the daemon, init and tests."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _resource(*names: str) -> Path:
    """Prefer the packaged resource (installed wheel), fall back to the source checkout."""
    packaged = PACKAGE_ROOT.joinpath(*("_" + name for name in names))
    if packaged.exists():
        return packaged
    return PROJECT_ROOT.joinpath(*names)


def alembic_config(database_url: str) -> AlembicConfig:
    cfg = AlembicConfig(str(_resource("alembic.ini")))
    cfg.set_main_option("script_location", str(_resource("migrations")))
    cfg.attributes["sqlalchemy_url"] = database_url
    return cfg


def upgrade(database_url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(database_url), revision)


def downgrade(database_url: str, revision: str = "-1") -> None:
    command.downgrade(alembic_config(database_url), revision)
