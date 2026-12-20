"""`bloggy doctor`: check the environment and configuration."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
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

    decision_model = (config.decision_model or "").strip()
    openrouter_key = get_key("openrouter")
    if not decision_model:
        checks.append(
            _check(
                "decision model",
                False,
                "off (using heuristic decision weights)",
                warn=True,
            )
        )
    elif openrouter_key:
        checks.append(
            _check("decision model", True, f"openrouter: {decision_model}")
        )
    else:
        checks.append(
            _check(
                "decision model",
                False,
                f"{decision_model} key missing (heuristic weights; set OPENROUTER_API_KEY)",
                warn=True,
            )
        )
    image_model = (config.image_model or "").strip() or "meta/muse-image-2"
    checks.append(
        _check("image figures", True, f"openrouter: {image_model}")
        if openrouter_key
        else _check(
            "image figures",
            False,
            f"{image_model} key missing (set OPENROUTER_API_KEY; Manim figures still work)",
            warn=True,
        )
    )
    try:
        engine = make_engine(config.resolved_database_url())
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        checks.append(_check("database", True, f"{engine.dialect.name} reachable"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("database", False, str(exc).splitlines()[0]))

    if config.tts_provider:
        voice_key = get_key(config.tts_provider)
        checks.append(
            _check(
                "voice",
                voice_key is not None,
                f"{config.tts_provider} key {'stored' if voice_key else 'missing'}"
                + (f", voice {config.tts_voice}" if config.tts_voice else ""),
                warn=True,
            )
        )
    else:
        checks.append(_check("voice", False, "off (optional; run `bloggy tts setup`)", warn=True))

    wp_mode = config.wordpress_mode or "rest"
    if wp_mode == "cli":
        wp_bin = shutil.which("wp") or (
            config.wp_cli_path if config.wp_cli_path and Path(config.wp_cli_path).exists() else None
        )
        checks.append(
            _check(
                "wordpress",
                wp_bin is not None,
                f"WP-CLI {wp_bin}" if wp_bin else "WP-CLI not found",
                warn=True,
            )
        )
    elif config.wordpress_url and config.wordpress_username:
        from bloggy.providers.wordpress import normalize_wordpress_url

        checks.append(
            _check(
                "wordpress",
                get_key("wordpress") is not None,
                f"REST {normalize_wordpress_url(config.wordpress_url)}"
                + ("" if get_key("wordpress") else " (application password missing)"),
                warn=True,
            )
        )
    else:
        checks.append(_check("wordpress", False, "not connected (optional)", warn=True))

    checks.append(
        _check(
            "telegram",
            get_key("telegram") is not None,
            "bot token stored" if get_key("telegram") else "off (optional)",
            warn=True,
        )
    )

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
