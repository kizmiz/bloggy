"""Voice provider setup helpers (ElevenLabs CLI / API key naming)."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

import typer

from bloggy.core.secrets import get_dotenv_key, get_stored_key, store_key

ELEVENLABS_ENV = "ELEVENLABS_API_KEY"
ELEVENLABS_CLI_INSTALL = (
    "Install the official ElevenLabs CLI with:\n"
    "  brew install elevenlabs/tap/elevenlabs   (macOS)\n"
    "  npm install -g @elevenlabs/cli           (Node)\n"
    "Then run: elevenlabs auth login"
)


def elevenlabs_cli_path() -> str | None:
    return shutil.which("elevenlabs")


def elevenlabs_cli_authenticated(cli: str) -> bool:
    try:
        result = subprocess.run(
            [cli, "auth", "status"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _login_with_cli(cli: str) -> bool:
    try:
        result = subprocess.run([cli, "auth", "login"], check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def setup_elevenlabs(
    *,
    interactive: bool = True,
    use_cli: bool | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Set up ElevenLabs: check the CLI login, then resolve ELEVENLABS_API_KEY.

    ElevenLabs names the environment variable `ELEVENLABS_API_KEY` and stores
    CLI logins in the OS keyring. Bloggy's TTS adapter calls the API directly,
    so the CLI path logs in first and then asks for (or finds in `.env`) the
    same `ELEVENLABS_API_KEY`.
    """
    if api_key and api_key.strip():
        store_key("elevenlabs", api_key.strip())
        return {"configured": True, "source": "key", "env_var": ELEVENLABS_ENV}

    if get_stored_key("elevenlabs"):
        return {"configured": True, "source": "stored", "env_var": ELEVENLABS_ENV}

    found = get_dotenv_key("elevenlabs")
    if found:
        typer.echo(f"Using {ELEVENLABS_ENV} from {found[1]}")
        return {"configured": True, "source": "env", "env_var": ELEVENLABS_ENV}

    cli = elevenlabs_cli_path()
    check_cli = use_cli if use_cli is not None else bool(interactive and cli)
    cli_authenticated = False
    if check_cli:
        if not cli:
            typer.echo("ElevenLabs CLI (`elevenlabs`) was not found.")
            typer.echo(ELEVENLABS_CLI_INSTALL)
            if not interactive:
                return {
                    "configured": False,
                    "source": "cli_missing",
                    "env_var": ELEVENLABS_ENV,
                }
        else:
            cli_authenticated = elevenlabs_cli_authenticated(cli)
            if not cli_authenticated:
                typer.echo("ElevenLabs CLI is installed but not logged in.")
                if interactive and typer.confirm(
                    "Run `elevenlabs auth login` now?", default=True
                ):
                    cli_authenticated = _login_with_cli(cli)
                if not cli_authenticated:
                    typer.echo(
                        "ElevenLabs CLI is not logged in. Run `elevenlabs auth login`, "
                        "then re-run setup."
                    )
            if cli_authenticated:
                typer.echo("ElevenLabs CLI is authenticated.")

    if interactive:
        entered = typer.prompt(
            f"{ELEVENLABS_ENV} (paste from elevenlabs.io/app/settings/api-keys; "
            "leave blank to skip)",
            hide_input=True,
            default="",
        )
        if entered.strip():
            store_key("elevenlabs", entered.strip())
            return {
                "configured": True,
                "source": "key",
                "env_var": ELEVENLABS_ENV,
                "cli_authenticated": cli_authenticated,
            }
    return {
        "configured": False,
        "source": "cli_no_key" if cli_authenticated else "none",
        "env_var": ELEVENLABS_ENV,
        "cli_authenticated": cli_authenticated,
    }
