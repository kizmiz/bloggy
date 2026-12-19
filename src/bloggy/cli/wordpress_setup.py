"""Interactive WordPress setup for `bloggy init`: check WP-CLI, fall back to REST."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

import typer

from bloggy.core.config import Config
from bloggy.core.secrets import store_key
from bloggy.providers.wordpress import normalize_wordpress_url

WP_CLI_INSTALL = (
    "Install WP-CLI with `brew install wp-cli` (macOS) or follow https://wp-cli.org/#installing"
)
WP_CLI_PHAR_URL = "https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar"


def wp_cli_version(wp_bin: str) -> str | None:
    try:
        result = subprocess.run(
            [wp_bin, "cli", "version"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def wp_cli_site_url(wp_bin: str, path: str | None = None, ssh: str | None = None) -> str | None:
    command = [wp_bin, "option", "get", "siteurl"]
    if path:
        command.append(f"--path={path}")
    if ssh:
        command.append(f"--ssh={ssh}")
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=30, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _find_wp_bin(config: Config | None = None) -> str | None:
    from bloggy.core.config import bloggy_home

    found = shutil.which("wp")
    if found:
        return found
    candidates = [bloggy_home() / "bin" / "wp"]
    if config and config.wp_cli_path:
        from pathlib import Path

        candidates.insert(0, Path(config.wp_cli_path))
    for path in candidates:
        try:
            if path.is_file():
                return str(path)
        except OSError:
            continue
    return None


def ensure_wp_cli() -> str | None:
    """Install WP-CLI automatically: Homebrew first, then the phar via curl."""
    found = _find_wp_bin()
    if found:
        return found
    brew = shutil.which("brew")
    if brew:
        typer.echo("WP-CLI (`wp`) not found; installing with Homebrew…")
        try:
            result = subprocess.run(
                [brew, "install", "wp-cli"],
                capture_output=True,
                text=True,
                timeout=900,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            typer.echo(f"Homebrew install failed: {exc}")
            result = None
        if result is not None and result.returncode == 0 and shutil.which("wp"):
            typer.echo("WP-CLI installed with Homebrew.")
            return shutil.which("wp")
        typer.echo("Homebrew install did not finish; trying the WP-CLI phar with curl…")
    curl = shutil.which("curl")
    if curl:
        from bloggy.core.config import bloggy_home

        target = bloggy_home() / "bin" / "wp"
        target.parent.mkdir(parents=True, exist_ok=True)
        typer.echo("Downloading WP-CLI with curl…")
        try:
            result = subprocess.run(
                [curl, "-fsSL", "-o", str(target), WP_CLI_PHAR_URL],
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            typer.echo(f"curl download failed: {exc}")
            result = None
        if result is not None and result.returncode == 0 and target.exists():
            target.chmod(0o755)
            if wp_cli_version(str(target)):
                typer.echo(f"WP-CLI installed at {target}")
                return str(target)
        typer.echo("Could not download WP-CLI automatically.")
    return None


def setup_wordpress(
    config: Config,
    *,
    interactive: bool,
    mode: str | None = None,
    url: str | None = None,
    username: str | None = None,
    app_password: str | None = None,
    path: str | None = None,
    ssh: str | None = None,
) -> dict[str, Any]:
    """Resolve WordPress connection details.

    Interactive flow: ask the publisher (only WordPress for now), check the WP-CLI
    install and whether it can reach a site; if not logged-in/reachable, prompt for
    the path/SSH target and then offer REST (application password) as a fallback.
    """
    if mode in ("", "none"):
        return {"mode": None}
    if mode is None and interactive:
        default = (
            "wordpress"
            if (config.wordpress_url or config.wordpress_path or config.wordpress_mode == "cli")
            else "none"
        )
        publisher = typer.prompt("Publisher (none, wordpress)", default=default).strip().lower()
        if publisher in ("wordpress", "wp"):
            mode = "cli"
        else:
            return {"mode": None}

    if mode is None:
        return {"mode": None}

    if mode == "rest":
        if interactive:
            url, username, app_password = rest_sign_in(config, url, username, app_password)
        if app_password:
            store_key("wordpress", app_password)
        return {
            "mode": "rest",
            "url": normalize_wordpress_url(url or ""),
            "username": username,
            "app_password": app_password,
            "path": None,
            "ssh": None,
        }

    # mode == "cli" (or interactive publisher choice)
    if not interactive:
        return {
            "mode": "cli",
            "url": url,
            "username": username,
            "app_password": app_password,
            "path": path,
            "ssh": ssh,
            "wp_bin": _find_wp_bin(config),
        }

    wp_bin = _find_wp_bin(config)
    if not wp_bin:
        wp_bin = ensure_wp_cli()
    if wp_bin:
        version = wp_cli_version(wp_bin)
        if version:
            typer.echo(f"WordPress CLI found: {version}")
        else:
            typer.echo("WordPress CLI (`wp`) is installed but did not respond.")
            wp_bin = None
    else:
        typer.echo("WordPress CLI (`wp`) is not installed.")
        typer.echo(WP_CLI_INSTALL)

    connected = False
    detected_url: str | None = None
    if wp_bin:
        detected_url = wp_cli_site_url(wp_bin, config.wordpress_path, config.wordpress_ssh)
        if not detected_url:
            entered_path = typer.prompt(
                "WordPress files path for WP-CLI (leave blank to use REST API)",
                default=config.wordpress_path or "",
            ).strip()
            entered_ssh = typer.prompt(
                "WP-CLI --ssh target (optional)", default=config.wordpress_ssh or ""
            ).strip()
            path = entered_path or path
            ssh = entered_ssh or ssh
            detected_url = wp_cli_site_url(wp_bin, path, ssh)
        if detected_url:
            detected_url = normalize_wordpress_url(detected_url)
            typer.echo(f"WordPress CLI connected: {detected_url}")
            connected = True

    if connected:
        return {
            "mode": "cli",
            "url": url or detected_url,
            "username": username,
            "app_password": app_password,
            "path": path,
            "ssh": ssh,
            "wp_bin": wp_bin,
        }

    typer.echo(
        "WP-CLI is not connected to a WordPress install yet."
        if wp_bin
        else "WP-CLI is unavailable."
    )
    if not typer.confirm(
        "Connect WordPress via the REST API (application password) instead?", default=True
    ):
        return {"mode": None}
    url, username, app_password = rest_sign_in(config, url, username, app_password)
    if app_password:
        store_key("wordpress", app_password)
    return {
        "mode": "rest",
        "url": url,
        "username": username,
        "app_password": app_password,
        "path": None,
        "ssh": None,
    }


def rest_sign_in(
    config: Config,
    url: str | None,
    username: str | None,
    app_password: str | None,
    *,
    attempts: int = 3,
    browser: bool | None = None,
) -> tuple[str, str | None, str | None]:
    """Guide the editor through WordPress's "Authorize Application" sign-in.

    Opens the site's approval page, where the signed-in user approves Bloggy and WordPress
    shows a new Application Password, then checks the password before it is saved.
    """
    import sys
    import webbrowser

    from bloggy.core.secrets import get_key
    from bloggy.providers.wordpress import (
        WordPressClient,
        WordPressError,
        authorize_application_url,
    )

    if url is None:
        url = typer.prompt("WordPress site URL", default=config.wordpress_url or "")
    url = normalize_wordpress_url(url)
    if app_password:
        return url, username, app_password
    stored = get_key("wordpress")
    if stored and not typer.confirm(
        "Replace the saved WordPress Application Password?", default=False
    ):
        return url, username or config.wordpress_username, stored
    open_browser = sys.stdin.isatty() if browser is None else browser
    try:
        info = authorize_application_url(url)
        url = info["site"]
        typer.echo("Approve Bloggy on your WordPress site (sign in there if asked):")
        typer.echo(f"  {info['authorize_url']}")
        if open_browser:
            webbrowser.open(info["authorize_url"])
        typer.echo("WordPress then shows a new Application Password for Bloggy.")
    except WordPressError as exc:
        typer.echo(f"Could not open the approval page: {exc}")
    for _ in range(max(1, attempts)):
        if not username:
            username = typer.prompt(
                "WordPress username or email", default=config.wordpress_username or ""
            )
        entered = typer.prompt("Application Password", hide_input=True, default="").strip()
        if not entered:
            return url, username, None
        try:
            with WordPressClient(url, username, entered) as client:
                identity = client.identity()
        except WordPressError as exc:
            if str(exc).startswith(("WordPress 401", "WordPress 403")):
                typer.echo(
                    "WordPress did not accept that sign-in. Paste the Application Password "
                    f"from the approval page, not your account password. ({exc})"
                )
                username = None
                continue
            # Network or server trouble: the password wasn't tested. Offer to keep it.
            typer.echo(f"Could not verify the sign-in: {exc}")
            if typer.confirm("Save it anyway and test when publishing?", default=False):
                return url, username, entered
            username = None
            continue
        login = identity.get("username") or username
        typer.echo(f"Signed in to WordPress as {login}.")
        if identity.get("can_publish") is False:
            typer.echo(
                "This user can only save drafts; ask for the Author, Editor or Administrator "
                "role to publish live."
            )
        return url, login, entered
    typer.echo("WordPress sign-in not saved; run `bloggy wordpress connect --url ...` later.")
    return url, username, None
