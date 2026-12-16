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
    use_cli: bool = False,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Resolve an ElevenLabs key via CLI login, ELEVENLABS_API_KEY, or a prompt.

    ElevenLabs names the environment variable `ELEVENLABS_API_KEY` and stores
    CLI logins in the OS keyring. Bloggy's TTS adapter still needs the API key
    itself, so the CLI path logs in and then asks for (or finds in `.env`) the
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
    method = "key"
    if use_cli:
        method = "cli"
    elif interactive:
        choice = typer.prompt(
            "ElevenLabs setup: [1] CLI login, [2] ELEVENLABS_API_KEY, [3] skip",
            default="1" if cli else "2",
        ).strip()
        method = {"1": "cli", "2": "key", "3": "skip"}.get(choice, "key")

    if method == "skip":
        return {"configured": False, "source": "skipped", "env_var": ELEVENLABS_ENV}

    cli_authenticated = False
    if method == "cli":
        if not cli:
            typer.echo("ElevenLabs CLI (`elevenlabs`) was not found.")
            typer.echo(ELEVENLABS_CLI_INSTALL)
            if not interactive:
                return {"configured": False, "source": "cli_missing", "env_var": ELEVENLABS_ENV}
            typer.echo("Falling back to the API key.")
            method = "key"
        else:
            cli_authenticated = elevenlabs_cli_authenticated(cli)
            if not cli_authenticated and interactive:
                typer.echo("Opening ElevenLabs CLI login (browser)…")
                cli_authenticated = _login_with_cli(cli)
            if cli_authenticated:
                typer.echo("ElevenLabs CLI is authenticated.")
                typer.echo(
                    "Bloggy's TTS adapter also needs ELEVENLABS_API_KEY. "
                    "Add it to .env or paste it below."
                )
            else:
                typer.echo(
                    "ElevenLabs CLI is not authenticated. Run `elevenlabs auth login`, "
                    "then re-run `bloggy tts setup`."
                )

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
        "configured": cli_authenticated,
        "source": "cli" if cli_authenticated else "none",
        "env_var": ELEVENLABS_ENV,
        "cli_authenticated": cli_authenticated,
    }
