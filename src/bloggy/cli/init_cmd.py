"""`bloggy init`: guided, resumable setup."""

from __future__ import annotations

import os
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
    if provider == "openrouter":
        try:
            response = httpx.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {key}"},
                timeout=10.0,
            )
        except httpx.HTTPError:
            return None
        if response.status_code == 200:
            return True
        if response.status_code in (401, 403):
            return False
        return None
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
    website: str | None = None,
    publisher: str | None = None,
    tone: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    decision_model: str | None = None,
    image_model: str | None = None,
    openrouter_api_key: str | None = None,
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
        website = website or typer.prompt(
            "Blog website",
            default=existing.get("website") or config.wordpress_url or "",
        )
        default_publisher = existing.get("publisher") or (
            "wordpress"
            if (config.wordpress_mode == "cli" or config.wordpress_url)
            else "none"
        )
        publisher = publisher or typer.prompt(
            "Blog publisher (none, wordpress)", default=default_publisher
        )
        audience = audience or existing.get("audience") or ""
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

    if provider != "anthropic":
        typer.echo(
            f"Provider {provider!r} is not supported yet; only 'anthropic' is wired.",
            err=True,
        )
        raise typer.Exit(code=2)
    if search_provider != "claude":
        typer.echo(
            f"Search provider {search_provider!r} is not supported yet; only 'claude' is wired.",
            err=True,
        )
        raise typer.Exit(code=2)

    # API key: validate before storing, and allow recovering from a rejected key.
    env_name = ENV_KEYS.get(provider, "API key")
    env_value = os.environ.get(env_name) if env_name else None

    def _key_status(candidate: str) -> bool | None:
        if skip_validation:
            return True
        result = validate_provider_key(provider, candidate)
        if result is None:
            typer.echo("Could not validate the API key (network unavailable). Continuing.")
        return result

    def _store_key(candidate: str) -> None:
        where = store_key(provider, candidate)
        if where == "file":
            typer.echo(
                "Warning: keychain unavailable; stored the key in ~/.bloggy/secrets.json (0600)."
            )

    def _prompt_new_key(label: str) -> bool:
        for _ in range(3):
            entered = typer.prompt(label, hide_input=True, default="")
            candidate = entered.strip()
            if not candidate:
                return False
            if _key_status(candidate) is not False:
                _store_key(candidate)
                return True
            typer.echo("The provider rejected that API key.")
        return False

    explicit_key = api_key.strip() if api_key and api_key.strip() else None
    if explicit_key:
        if _key_status(explicit_key) is False:
            typer.echo("The provider rejected that API key. Fix it and run `bloggy init` again.")
            raise typer.Exit(code=2)
        _store_key(explicit_key)
    else:
        stored_key = get_stored_key(provider)
        found = get_dotenv_key(provider) if not env_value else None
        dotenv_key: str | None = None
        dotenv_source = None
        validated = False
        if found:
            dotenv_key, dotenv_source = found
            if dotenv_key != stored_key:
                status = _key_status(dotenv_key)
                if status is True or (status is None and stored_key is None):
                    _store_key(dotenv_key)
                    stored_key = dotenv_key
                    validated = True
                    typer.echo(f"Using {env_name} from {dotenv_source}")
                elif status is False:
                    typer.echo(
                        f"{env_name} in {dotenv_source} was rejected. Update it or pass --api-key."
                    )
                    if stored_key is None and not interactive:
                        raise typer.Exit(code=2)
                else:
                    typer.echo(
                        f"Could not validate {env_name} from {dotenv_source}; "
                        "keeping the stored key."
                    )
        if stored_key is not None and not validated:
            status = _key_status(stored_key)
            if status is False:
                if env_value:
                    typer.echo(
                        f"{env_name} in the environment was rejected and takes priority over "
                        "the keychain. Update or unset it, or pass --api-key."
                    )
                    raise typer.Exit(code=2)
                if not interactive:
                    typer.echo(
                        "The stored API key was rejected. Pass a new key with `--api-key`."
                    )
                    raise typer.Exit(code=2)
                if not _prompt_new_key(
                    f"{provider} API key was rejected. Enter a new key (blank to skip)"
                ):
                    raise typer.Exit(code=2)
        elif stored_key is None and interactive:
            _prompt_new_key(f"{provider} API key (leave blank to skip)")

    # OpenRouter key is optional: it powers decision-model weighting of editorial decisions.
    openrouter_to_store = (
        openrouter_api_key.strip()
        if openrouter_api_key and openrouter_api_key.strip()
        else None
    )
    if openrouter_to_store:
        if (
            not skip_validation
            and validate_provider_key("openrouter", openrouter_to_store) is False
        ):
            typer.echo("OpenRouter rejected that API key. Fix it and run `bloggy init` again.")
            raise typer.Exit(code=2)
        where = store_key("openrouter", openrouter_to_store)
        if where == "file":
            typer.echo(
                "Warning: keychain unavailable; stored OPENROUTER_API_KEY in "
                "~/.bloggy/secrets.json (0600)."
            )
    elif get_stored_key("openrouter") is None:
        found_openrouter = get_dotenv_key("openrouter")
        if found_openrouter:
            typer.echo(f"Using OPENROUTER_API_KEY from {found_openrouter[1]}")
        elif interactive:
            entered = typer.prompt(
                "OpenRouter API key for decision-model weighting (optional, leave blank to skip)",
                hide_input=True,
                default="",
            ).strip()
            if entered:
                status = (
                    True
                    if skip_validation
                    else validate_provider_key("openrouter", entered)
                )
                if status is False:
                    typer.echo(
                        "OpenRouter rejected that API key; skipping decision-model weighting."
                    )
                else:
                    if status is None:
                        typer.echo(
                            "Could not validate the OpenRouter key (network unavailable). "
                            "Continuing."
                        )
                    where = store_key("openrouter", entered)
                    if where == "file":
                        typer.echo(
                            "Warning: keychain unavailable; stored OPENROUTER_API_KEY in "
                            "~/.bloggy/secrets.json (0600)."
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

    # Optional publisher: only WordPress is supported for now.
    from bloggy.cli.wordpress_setup import setup_wordpress

    if wordpress_mode is None and publisher is not None:
        chosen = publisher.strip().lower()
        wordpress_mode = "cli" if chosen in ("wordpress", "wp") else "none"
    wp = setup_wordpress(
        config,
        interactive=interactive,
        mode=wordpress_mode,
        url=wordpress_url,
        username=wordpress_username,
        app_password=wordpress_app_password,
        path=wordpress_path,
        ssh=wordpress_ssh,
    )
    if wp.get("mode"):
        wordpress_mode = wp["mode"]
        wordpress_url = wp.get("url")
        wordpress_username = wp.get("username")
        wordpress_app_password = wp.get("app_password")
        wordpress_path = wp.get("path")
        wordpress_ssh = wp.get("ssh")
        if wp.get("wp_bin"):
            config.wp_cli_path = wp["wp_bin"]
    else:
        wordpress_mode = None

    # Optional voice narration: only ElevenLabs is supported for now.
    if tts_provider is None and interactive:
        choice = typer.prompt(
            "Voice TTS platform (none, elevenlabs, fish)",
            default=config.tts_provider or "none",
        )
        tts_provider = choice.strip().lower()
    if tts_provider in ("", "none", None):
        tts_provider = None
    if tts_provider and tts_provider not in ("elevenlabs", "fish"):
        typer.echo("Voice TTS platform must be elevenlabs or fish.")
        tts_provider = None
    if tts_provider == "fish":
        if get_key("fish") is None and interactive:
            entered = typer.prompt(
                "FISH_AUDIO_API_KEY (leave blank to skip)", hide_input=True, default=""
            )
            if entered.strip():
                store_key("fish", entered.strip())
        if tts_voice is None and interactive:
            tts_voice = typer.prompt(
                "Fish Audio voice / reference id (leave blank to choose later)",
                default=config.tts_voice or "",
            )
        if not voice_consent and interactive:
            voice_consent = typer.confirm(
                "I confirm any cloned voice is my own or properly licensed",
                default=config.voice_consent,
            )
    if tts_provider == "elevenlabs":
        from bloggy.cli.voice_setup import setup_elevenlabs
        from bloggy.core.secrets import write_dotenv_key

        setup_elevenlabs(
            interactive=interactive,
            use_cli=True if elevenlabs_cli else None,
        )
        eleven_key = get_key("elevenlabs")
        if eleven_key and get_dotenv_key("elevenlabs") is None:
            copy_to_env = not interactive or typer.confirm(
                "Also write ELEVENLABS_API_KEY to .env?", default=True
            )
            if copy_to_env:
                env_path = write_dotenv_key("ELEVENLABS_API_KEY", eleven_key)
                typer.echo(f"Wrote ELEVENLABS_API_KEY to {env_path}")
        if tts_voice is None and interactive:
            from bloggy.core.secrets import get_env_setting

            tts_voice = typer.prompt(
                "ElevenLabs voice id (leave blank to choose later)",
                default=config.tts_voice or get_env_setting("ELEVENLABS_VOICE_ID") or "",
            )
        if not voice_consent and interactive:
            voice_consent = typer.confirm(
                "I confirm any cloned voice is my own or properly licensed",
                default=config.voice_consent,
            )
    if yes and tts_provider is None:
        from bloggy.core.secrets import write_dotenv_key

        eleven_key = get_key("elevenlabs")
        if eleven_key and get_dotenv_key("elevenlabs") is None:
            env_path = write_dotenv_key("ELEVENLABS_API_KEY", eleven_key)
            typer.echo(f"Wrote ELEVENLABS_API_KEY to {env_path}")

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
    if decision_model is not None:
        config.decision_model = decision_model.strip()
    if image_model is not None and image_model.strip():
        config.image_model = image_model.strip()
    config.tts_provider = tts_provider or config.tts_provider
    if tts_voice is not None:
        config.tts_voice = tts_voice or None
        if tts_voice and tts_provider == "elevenlabs" and yes:
            # Keep the voice id in .env next to the key so it travels with the project.
            from bloggy.core.secrets import get_env_setting, write_dotenv_key

            if get_env_setting("ELEVENLABS_VOICE_ID") is None:
                write_dotenv_key("ELEVENLABS_VOICE_ID", tts_voice)
    config.voice_consent = bool(voice_consent or config.voice_consent)
    if telegram_bot is not None:
        config.telegram_bot_username = telegram_bot.lstrip("@").strip() or None
    if wordpress_mode:
        config.wordpress_mode = wordpress_mode
        from bloggy.providers.wordpress import normalize_wordpress_url

        config.wordpress_url = normalize_wordpress_url(wordpress_url or "") or config.wordpress_url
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
            "website": website or "",
            "publisher": publisher or "",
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
        if website is not None:
            updates["website"] = website
        if publisher is not None:
            updates["publisher"] = publisher
        if tone is not None:
            updates["tone"] = tone

    with session_scope() as session:
        ProfileRepository(session).upsert(**updates)

    ensure_token()

    typer.echo("")
    typer.echo("Bloggy is set up.")
    typer.echo(f"  provider   {config.provider} / {config.model}")
    typer.echo(f"  search     {config.search_provider}")
    if not config.decision_model:
        learning = "heuristic weights (decision model disabled)"
    elif get_key("openrouter"):
        learning = f"{config.decision_model} via OpenRouter"
    else:
        learning = "heuristic weights (set OPENROUTER_API_KEY for decision model)"
    typer.echo(f"  learning   {learning}")
    typer.echo(
        f"  figures    {config.image_model} via OpenRouter, or Manim"
        if get_key("openrouter")
        else "  figures    Manim only (set OPENROUTER_API_KEY for image generation)"
    )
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
            "             Run `bloggy video-setup` and install ffmpeg to enable Manim videos."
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
