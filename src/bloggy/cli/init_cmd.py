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
    tts_provider: str | None = None,
    tts_voice: str | None = None,
    voice_consent: bool = False,
    elevenlabs_cli: bool = False,
    telegram_token: str | None = None,
    telegram_bot: str | None = None,
    wordpress_mode: str | None = None,
    wordpress_url: str | None = None,
    wordpress_username: str | None = None,
    wordpress_app_password: str | None = None,
    wordpress_path: str | None = None,
    wordpress_ssh: str | None = None,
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

    # Optional voice narration (TTS) and consent attestation.
    if tts_provider is None and interactive:
        choice = typer.prompt(
            "Voice narration provider (none, elevenlabs, fish)",
            default=config.tts_provider or "none",
        )
        tts_provider = choice.strip().lower()
    if tts_provider in ("", "none", None):
        tts_provider = None
    if tts_provider:
        if tts_provider == "elevenlabs":
            from bloggy.cli.voice_setup import setup_elevenlabs

            setup_elevenlabs(interactive=interactive, use_cli=elevenlabs_cli)
        elif get_stored_key(tts_provider) is None:
            found_tts = get_dotenv_key(tts_provider)
            if found_tts:
                typer.echo(f"Using {ENV_KEYS.get(tts_provider, 'TTS key')} from {found_tts[1]}")
            elif interactive:
                entered = typer.prompt(
                    f"{tts_provider} API key (leave blank to skip)", hide_input=True, default=""
                )
                if entered.strip():
                    store_key(tts_provider, entered.strip())
        if tts_voice is None and interactive:
            tts_voice = typer.prompt(
                "Voice / reference id (leave blank to choose later)",
                default=config.tts_voice or "",
            )
        if not voice_consent and interactive:
            voice_consent = typer.confirm(
                "I confirm any cloned voice is my own or properly licensed",
                default=config.voice_consent,
            )

    # Optional Telegram channel.
    if telegram_token is None and get_stored_key("telegram") is None and interactive:
        entered = typer.prompt(
            "Telegram bot token (optional, leave blank to skip)", hide_input=True, default=""
        )
        telegram_token = entered.strip() or None
    if telegram_token:
        store_key("telegram", telegram_token)
    if telegram_bot is None and interactive and get_key("telegram"):
        telegram_bot = typer.prompt(
            "Telegram bot username (optional, without @)",
            default=config.telegram_bot_username or "",
        )

    # Optional WordPress publishing (REST application password or WP-CLI).
    if wordpress_mode is None and interactive:
        default_mode = "rest" if config.wordpress_url else "none"
        choice = typer.prompt(
            "Connect WordPress? (none, rest, cli)", default=default_mode
        ).strip().lower()
        wordpress_mode = choice if choice in ("rest", "cli") else None
    if wordpress_mode in ("", "none", None):
        wordpress_mode = None
    if wordpress_mode == "rest":
        if wordpress_url is None and interactive:
            wordpress_url = typer.prompt("WordPress site URL", default=config.wordpress_url or "")
        if wordpress_username is None and interactive:
            wordpress_username = typer.prompt(
                "WordPress username", default=config.wordpress_username or ""
            )
        if wordpress_app_password is None and interactive:
            entered = typer.prompt(
                "WordPress application password", hide_input=True, default=""
            )
            wordpress_app_password = entered.strip() or None
        if wordpress_app_password:
            store_key("wordpress", wordpress_app_password)
    elif wordpress_mode == "cli":
        if wordpress_path is None and interactive:
            wordpress_path = typer.prompt(
                "WordPress files path for WP-CLI (leave blank if wp is configured)",
                default=config.wordpress_path or "",
            )
        if wordpress_ssh is None and interactive:
            wordpress_ssh = typer.prompt(
                "WP-CLI --ssh target (optional)", default=config.wordpress_ssh or ""
            )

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
    config.tts_provider = tts_provider or config.tts_provider
    if tts_voice is not None:
        config.tts_voice = tts_voice or None
    config.voice_consent = bool(voice_consent or config.voice_consent)
    if telegram_bot is not None:
        config.telegram_bot_username = telegram_bot.lstrip("@").strip() or None
    if wordpress_mode:
        config.wordpress_mode = wordpress_mode
        config.wordpress_url = (wordpress_url or "").strip().rstrip("/") or config.wordpress_url
        config.wordpress_username = (
            (wordpress_username or "").strip() or config.wordpress_username
        )
        config.wordpress_path = (wordpress_path or "").strip() or config.wordpress_path
        config.wordpress_ssh = (wordpress_ssh or "").strip() or config.wordpress_ssh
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
        f"  voice      {config.tts_provider or 'off'}"
        + (f" ({config.tts_voice})" if config.tts_voice else "")
    )
    typer.echo(
        f"  telegram   {'configured' if get_key('telegram') else 'off'}"
    )
    wp_target = config.wordpress_url or config.wordpress_path or ""
    if wp_target or config.wordpress_mode == "cli":
        typer.echo(f"  wordpress  {config.wordpress_mode} {wp_target}".rstrip())
    else:
        typer.echo("  wordpress  off")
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
