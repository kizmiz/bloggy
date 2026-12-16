"""`bloggy init`: guided, resumable setup."""

from __future__ import annotations

import sys
from typing import Any

import httpx
import typer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from bloggy.core.config import (
    database_path,
    ensure_home,
    load_config,
    save_config,
)
from bloggy.core.db import init_engine, make_engine, session_scope
from bloggy.core.migrate import upgrade
from bloggy.core.repositories import ProfileRepository, profile_to_dict
from bloggy.core.secrets import (
    ENV_KEYS,
    get_dotenv_key,
    get_key,
    get_stored_key,
    store_key,
)
from bloggy.core.security import ensure_token


def _split(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [part.strip() for part in value.split(",") if part.strip()]


def _existing_profile() -> dict[str, Any] | None:
    try:
        config = load_config()
        upgrade(config.resolved_database_url())
        init_engine(config.resolved_database_url())
        with session_scope() as session:
            profile = ProfileRepository(session).get()
            return profile_to_dict(profile) if profile else None
    except Exception:
        return None


def validate_provider_key(provider: str, key: str) -> bool | None:
    """True valid, False rejected, None could not tell (network)."""
    if provider != "anthropic":
        return None
    try:
        response = httpx.get(
            "https://api.anthropic.com/v1/models",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            timeout=10.0,
        )
    except httpx.HTTPError:
        return None
    if response.status_code == 200:
        return True
    if response.status_code in (401, 403):
        return False
    return None


def validate_database(url: str) -> tuple[bool, str]:
    try:
        engine = make_engine(url)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True, engine.dialect.name
    except ModuleNotFoundError as exc:
        return False, f"missing driver: {exc}. Try `uv sync --extra postgres`."
    except SQLAlchemyError as exc:
        return False, str(exc).splitlines()[0]
    except Exception as exc:
        return False, str(exc)


def run_init(
    *,
    name: str | None = None,
    about: str | None = None,
    interests: str | None = None,
    audience: str | None = None,
    tone: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    logfire_token: str | None = None,
    search_provider: str | None = None,
    database_url: str | None = None,
    yes: bool = False,
    skip_validation: bool = False,
    no_start: bool = False,
) -> None:
    ensure_home()
    config = load_config()
    existing = _existing_profile() or {}
    interactive = not yes and sys.stdin.isatty()

    if interactive:
        name = name or typer.prompt("Your name", default=existing.get("name") or "Editor")
        about = about or typer.prompt(
            "What do you write about?", default=existing.get("about") or ""
        )
        interests = interests or typer.prompt(
            "Areas of interest (comma separated)",
            default=", ".join(existing.get("interests") or []),
        )
        audience = audience or typer.prompt(
            "Who is it for?", default=existing.get("audience") or ""
        )
        tone = tone or typer.prompt(
            "Desired tone", default=existing.get("tone") or "clear, curious, practical"
        )
        provider = provider or typer.prompt("Model provider", default=config.provider)
        model = model or typer.prompt("Model", default=config.model)
        search_provider = search_provider or typer.prompt(
            "Search provider (claude, or a plugin name)", default=config.search_provider
        )
    else:
        provider = provider or config.provider
        model = model or config.model
        search_provider = search_provider or config.search_provider

    # API key: explicit flag, then existing storage, then .env, then prompt.
    key_to_store = api_key.strip() if api_key and api_key.strip() else None
    if key_to_store is None:
        if get_stored_key(provider) is None:
            found = get_dotenv_key(provider)
            if found:
                key_to_store, source = found
                env_name = ENV_KEYS.get(provider, "API key")
                typer.echo(f"Using {env_name} from {source}")
            elif interactive:
                entered = typer.prompt(
                    f"{provider} API key (leave blank to skip)", hide_input=True, default=""
                )
                key_to_store = entered.strip() or None

    if key_to_store:
        where = store_key(provider, key_to_store)
        if where == "file":
            typer.echo(
                "Warning: keychain unavailable; stored the key in ~/.bloggy/secrets.json (0600)."
            )

    # Logfire tracing is optional: explicit flag, existing storage, .env, then prompt.
    logfire_to_store = logfire_token.strip() if logfire_token and logfire_token.strip() else None
    if logfire_to_store is None and get_stored_key("logfire") is None:
        found_logfire = get_dotenv_key("logfire")
        if found_logfire:
            typer.echo(f"Using LOGFIRE_TOKEN from {found_logfire[1]}")
        elif interactive:
            entered = typer.prompt(
                "Logfire token for trace tracking (leave blank to skip)",
                hide_input=True,
                default="",
            )
            logfire_to_store = entered.strip() or None
    if logfire_to_store:
        store_key("logfire", logfire_to_store)

    effective_key = get_key(provider)
    if effective_key and not skip_validation:
        result = validate_provider_key(provider, effective_key)
        if result is False:
            typer.echo("The provider rejected this API key. Fix it and run `bloggy init` again.")
            raise typer.Exit(code=2)
        if result is None:
            typer.echo("Could not validate the API key (network unavailable). Continuing.")

    # Database
    if database_url is None and interactive:
        choice = typer.prompt("Database (sqlite or postgres)", default="sqlite")
        if choice.strip().lower().startswith("postgres"):
            database_url = typer.prompt("Postgres connection URL")

    if database_url:
        ok, detail = validate_database(database_url)
        if not ok:
            typer.echo(f"Cannot connect to that database: {detail}")
            raise typer.Exit(code=2)
        config.database_url = database_url
    elif config.database_url is None:
        config.database_url = None

    config.provider = provider
    config.model = model
    config.search_provider = search_provider
    save_config(config)

    try:
        upgrade(config.resolved_database_url())
        init_engine(config.resolved_database_url())
    except Exception as exc:  # noqa: BLE001 - surface a readable setup failure
        typer.echo(f"Database setup failed: {exc}")
        raise typer.Exit(code=4) from exc

    updates: dict[str, Any] = {}
    if interactive:
        updates = {
            "name": name,
            "about": about,
            "interests": _split(interests) or [],
            "audience": audience,
            "tone": tone,
        }
    else:
        if name is not None:
            updates["name"] = name
        if about is not None:
            updates["about"] = about
        if interests is not None:
            updates["interests"] = _split(interests) or []
        if audience is not None:
            updates["audience"] = audience
        if tone is not None:
            updates["tone"] = tone

    with session_scope() as session:
        ProfileRepository(session).upsert(**updates)

    ensure_token()

    typer.echo("")
    typer.echo("Bloggy is set up.")
    typer.echo(f"  provider   {config.provider} / {config.model}")
    typer.echo(f"  search     {config.search_provider}")
    typer.echo(
        "  tracing    logfire" if get_key("logfire") else "  tracing    off (no Logfire token)"
    )
    typer.echo(
        f"  database   {config.database_url or 'sqlite (' + str(database_path()) + ')'}"
    )
    typer.echo(f"  home       {ensure_home()}")
    from bloggy.video.renderer import render_available

    render_ok, render_detail = render_available()
    typer.echo(f"  video      {'ready' if render_ok else render_detail}")
    if not render_ok:
        typer.echo(
            "             Run `bloggy video setup` and install ffmpeg to enable Manim videos."
        )

    if no_start:
        typer.echo("Daemon not started (--no-start). Run `bloggy serve`.")
        return

    from bloggy.cli.client import DaemonUnavailable, ensure_daemon

    try:
        ensure_daemon()
    except DaemonUnavailable as exc:
        typer.echo(f"Could not start the daemon: {exc}")
        raise typer.Exit(code=4) from exc

    from bloggy.cli.client import base_url

    typer.echo(f"  daemon     {base_url()}")
    typer.echo("")
    typer.echo(f"Open {base_url()} to start working.")
