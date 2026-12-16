"""`bloggy doctor`: check the environment and configuration."""

from __future__ import annotations

import json
import shutil
import sys
from typing import Any

from sqlalchemy import text

from bloggy.cli import client
from bloggy.core.config import bloggy_home, load_config
from bloggy.core.db import make_engine
from bloggy.core.secrets import get_key


def _check(name: str, ok: bool, detail: str, *, warn: bool = False) -> dict[str, Any]:
    status = "ok" if ok else ("warn" if warn else "fail")
    return {"check": name, "status": status, "detail": detail}


def collect() -> list[dict[str, Any]]:
    config = load_config()
    checks: list[dict[str, Any]] = []

    py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    checks.append(_check("python", sys.version_info >= (3, 12), py))

    key = get_key(config.provider)
    checks.append(
        _check(
            "provider key",
            key is not None,
            f"{config.provider}: stored" if key else f"{config.provider}: missing",
        )
    )

    try:
        engine = make_engine(config.resolved_database_url())
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks.append(_check("database", True, f"{engine.dialect.name} reachable"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("database", False, str(exc).splitlines()[0]))

    logfire = get_key("logfire")
    checks.append(
        _check(
            "logfire",
            logfire is not None,
            "tracing enabled" if logfire else "off (optional; set LOGFIRE_TOKEN or run init)",
            warn=True,
        )
    )

    ffmpeg = shutil.which("ffmpeg")
    checks.append(
        _check(
            "ffmpeg",
            ffmpeg is not None,
            ffmpeg or "missing (video rendering disabled; brew install ffmpeg)",
            warn=True,
        )
    )
    from bloggy.video.renderer import tex_available

    tex_ok = tex_available()
    checks.append(
        _check(
            "latex",
            tex_ok,
            "available" if tex_ok else "missing (Manim equations disabled; install TeX)",
            warn=True,
        )
    )
    from bloggy.video.renderer import render_available

    render_ok, render_detail = render_available()
    checks.append(
        _check(
            "render env",
            render_ok,
            render_detail,
            warn=True,
        )
    )

    daemon = client.health(timeout=1.0)
    checks.append(
        _check(
            "daemon",
            daemon is not None,
            f"running on {client.base_url()}" if daemon else "not running",
            warn=True,
        )
    )

    home = bloggy_home()
    try:
        usage = shutil.disk_usage(home)
        free_gb = usage.free / (1024**3)
        checks.append(_check("disk", free_gb >= 1, f"{free_gb:.1f} GB free at {home}"))
    except OSError as exc:
        checks.append(_check("disk", False, str(exc)))

    return checks


def render(checks: list[dict[str, Any]], as_json: bool) -> None:
    if as_json:
        print(json.dumps({"checks": checks}, indent=2))
        return

    from rich.console import Console
    from rich.table import Table

    console = Console()
    table = Table(title="Bloggy doctor", show_lines=False)
    table.add_column("check")
    table.add_column("status")
    table.add_column("detail")
    colours = {"ok": "green", "warn": "yellow", "fail": "red"}
    for item in checks:
        status = item["status"]
        table.add_row(
            item["check"], f"[{colours[status]}]{status}[/]", str(item["detail"])
        )
    console.print(table)
    if any(item["status"] == "fail" for item in checks):
        raise SystemExit(1)
