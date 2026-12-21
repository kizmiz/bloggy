"""Bloggy CLI. Every command is a thin client of the local daemon."""

from __future__ import annotations

import io
import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import typer

from bloggy import __version__
from bloggy.cli import client
from bloggy.cli.doctor_cmd import collect as doctor_checks
from bloggy.cli.doctor_cmd import render as render_doctor
from bloggy.cli.init_cmd import run_init
from bloggy.services.export import display_markdown

app = typer.Typer(
    name="bloggy",
    help="Ship SLOP — Self-Learning Orchestrated Publishing.",
    no_args_is_help=True,
)
profile_app = typer.Typer(help="Show or update your editor profile.")
app.add_typer(profile_app, name="profile")

EXIT_DAEMON = 4


def _json(ctx: typer.Context) -> bool:
    return bool((ctx.obj or {}).get("json"))


def _scope_note(weight_meta: dict[str, Any] | None) -> str:
    scope = (weight_meta or {}).get("scope") or "global"
    labels = {
        "global": "global lesson",
        "category": "category lesson",
        "tag": "tag lesson",
        "run_only": "this run only",
    }
    return labels.get(scope, str(scope))


def _guard(fn):  # type: ignore[no-untyped-def]
    try:
        return fn()
    except client.DaemonUnavailable as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=EXIT_DAEMON) from exc
    except client.ApiError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    except Exception as exc:  # noqa: BLE001 - known CLI errors should not dump tracebacks
        from bloggy.core.migration import MigrationError

        if isinstance(exc, MigrationError):
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        raise


@app.callback()
def main(
    ctx: typer.Context,
    json_output: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    ctx.obj = {"json": json_output}


@app.command()
def version() -> None:
    """Print the Bloggy version."""
    typer.echo(__version__)


@app.command()
def init(
    name: str | None = typer.Option(None, help="Your name."),
    about: str | None = typer.Option(None, help="What you write about."),
    interests: str | None = typer.Option(None, help="Comma-separated interests."),
    audience: str | None = typer.Option(None, help="Who the writing is for."),
    website: str | None = typer.Option(None, help="Blog website URL."),
    publisher: str | None = typer.Option(None, help="Blog publisher (e.g. wordpress)."),
    tone: str | None = typer.Option(None, help="Desired tone."),
    provider: str | None = typer.Option(None, help="Model provider."),
    model: str | None = typer.Option(None, help="Model name."),
    api_key: str | None = typer.Option(None, help="Provider API key (stored in keychain)."),
    decision_model: str | None = typer.Option(
        None, "--decision-model", help="OpenRouter decision model id (default liquid/d1.3)."
    ),
    image_model: str | None = typer.Option(
        None,
        "--image-model",
        help="OpenRouter image model for article figures (default meta/muse-image-2).",
    ),
    openrouter_api_key: str | None = typer.Option(
        None,
        "--openrouter-api-key",
        help="OpenRouter API key for decision-model weighting and image generation (optional).",
    ),
    logfire_token: str | None = typer.Option(
        None, "--logfire-token", help="Logfire token for optional trace tracking."
    ),
    tts_provider: str | None = typer.Option(
        None, "--tts-provider", help="Voice provider: none, elevenlabs or fish."
    ),
    tts_voice: str | None = typer.Option(None, "--tts-voice", help="Voice / reference id."),
    voice_consent: bool = typer.Option(
        False, "--voice-consent", help="Confirm any cloned voice is yours or licensed."
    ),
    elevenlabs_cli: bool = typer.Option(
        False, "--elevenlabs-cli", help="Use the official ElevenLabs CLI login for voice setup."
    ),
    telegram_token: str | None = typer.Option(
        None, "--telegram-token", help="Telegram bot token (optional)."
    ),
    telegram_bot: str | None = typer.Option(
        None, "--telegram-bot", help="Telegram bot username (optional)."
    ),
    wordpress_mode: str | None = typer.Option(
        None, "--wordpress-mode", help="WordPress connection: none, rest or cli."
    ),
    wordpress_url: str | None = typer.Option(None, "--wordpress-url", help="WordPress site URL."),
    wordpress_username: str | None = typer.Option(
        None, "--wordpress-username", help="WordPress username (REST)."
    ),
    wordpress_app_password: str | None = typer.Option(
        None, "--wordpress-app-password", help="WordPress application password (REST)."
    ),
    wordpress_path: str | None = typer.Option(
        None, "--wordpress-path", help="WordPress files path (WP-CLI)."
    ),
    wordpress_ssh: str | None = typer.Option(
        None, "--wordpress-ssh", help="WP-CLI --ssh target."
    ),
    search_provider: str | None = typer.Option(None, help="Search provider."),
    database_url: str | None = typer.Option(None, help="Postgres URL (default: local SQLite)."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Non-interactive; say yes to all prompts."
    ),
    skip_validation: bool = typer.Option(
        False, "--skip-validation", help="Do not call the provider to check the key."
    ),
    no_start: bool = typer.Option(False, "--no-start", help="Do not start the daemon."),
) -> None:
    """Set up Bloggy step by step."""
    run_init(
        name=name,
        about=about,
        interests=interests,
        audience=audience,
        website=website,
        publisher=publisher,
        tone=tone,
        provider=provider,
        model=model,
        api_key=api_key,
        decision_model=decision_model,
        image_model=image_model,
        openrouter_api_key=openrouter_api_key,
        logfire_token=logfire_token,
        tts_provider=tts_provider,
        tts_voice=tts_voice,
        voice_consent=voice_consent,
        elevenlabs_cli=elevenlabs_cli,
        telegram_token=telegram_token,
        telegram_bot=telegram_bot,
        wordpress_mode=wordpress_mode,
        wordpress_url=wordpress_url,
        wordpress_username=wordpress_username,
        wordpress_app_password=wordpress_app_password,
        wordpress_path=wordpress_path,
        wordpress_ssh=wordpress_ssh,
        search_provider=search_provider,
        database_url=database_url,
        yes=yes,
        skip_validation=skip_validation,
        no_start=no_start,
    )


@app.command()
def serve(
    host: str | None = typer.Option(None, help="Bind host (default 127.0.0.1)."),
    port: int | None = typer.Option(None, help="Bind port (default 7373)."),
) -> None:
    """Run the daemon in the foreground."""
    from bloggy.daemon import serve as run

    raise typer.Exit(code=run(host=host, port=port))


@app.command()
def start(
    open_browser: bool = typer.Option(
        False, "--open", help="Open the web UI in your browser once it is up."
    ),
) -> None:
    """Start the local daemon in the background (no setup), or say it is already running."""
    already = client.health() is not None
    _guard(client.ensure_daemon)
    url = client.base_url()
    typer.echo(f"Bloggy is {'already ' if already else ''}running at {url}")
    if open_browser:
        import webbrowser

        webbrowser.open(url)


@app.command()
def stop() -> None:
    """Stop the local daemon. Runs and queued jobs pick up where they left off on start."""
    outcome = _guard(client.stop_daemon)
    if outcome == "not running":
        typer.echo("Bloggy is not running.")
    elif outcome == "killed":
        typer.echo("Bloggy did not stop in time and was killed.")
    else:
        typer.echo("Bloggy stopped.")


@app.command()
def restart(
    open_browser: bool = typer.Option(
        False, "--open", help="Open the web UI in your browser once it is up."
    ),
) -> None:
    """Stop the daemon if it runs, then start it again (picks up new code and settings)."""
    outcome = _guard(client.stop_daemon)
    if outcome == "killed":
        typer.echo("The old daemon did not stop in time and was killed.")
    _guard(client.ensure_daemon)
    url = client.base_url()
    typer.echo(f"Bloggy restarted at {url}")
    if open_browser:
        import webbrowser

        webbrowser.open(url)


@app.command()
def migrate(
    ctx: typer.Context,
    aws: bool = typer.Option(False, "--aws", help="Migrate to AWS (Postgres + S3)."),
    gcp: bool = typer.Option(False, "--gcp", help="Not supported yet."),
    azure: bool = typer.Option(False, "--azure", help="Not supported yet."),
    to: str | None = typer.Option(None, "--to", help="Target Postgres URL."),
    bucket: str | None = typer.Option(None, "--bucket", help="Target S3 bucket (s3://name)."),
    region: str | None = typer.Option(None, "--region", help="AWS region for the bucket."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only; copy nothing."),
    resume: bool = typer.Option(False, "--resume", help="Continue an interrupted migration."),
    verify_only: bool = typer.Option(False, "--verify-only", help="Re-run verification only."),
    keep_local: bool = typer.Option(
        True, "--keep-local/--no-keep-local", help="Keep the local copy after cutover."
    ),
    rollback: bool = typer.Option(False, "--rollback", help="Restore the pre-migration config."),
) -> None:
    """Move local Bloggy data to AWS (RDS Postgres + S3) with verification and rollback."""
    import os

    from bloggy.core import migration
    from bloggy.core.config import load_config

    if rollback:
        data = _guard(migration.rollback_migration)
        if _json(ctx):
            typer.echo(json.dumps(data, indent=2))
        else:
            typer.echo("Rolled back to local storage. The daemon will restart on next command.")
        return
    if gcp or azure:
        typer.echo("Only --aws is supported right now (--gcp/--azure are planned).", err=True)
        raise typer.Exit(code=2)
    if not aws:
        typer.echo(
            "Choose a cloud: bloggy migrate --aws --to postgresql://... --bucket s3://...",
            err=True,
        )
        raise typer.Exit(code=2)

    config = load_config()
    target = (
        to
        or os.environ.get("BLOGGY_CLOUD_DATABASE_URL")
        or (config.database_url if str(config.database_url or "").startswith("postgres") else None)
    )
    bucket_value = bucket or os.environ.get("BLOGGY_AWS_BUCKET") or config.asset_bucket
    region_value = region or config.asset_region
    if dry_run:
        plan = _guard(migration.plan_migration)
        if _json(ctx):
            typer.echo(json.dumps(plan, indent=2))
        else:
            typer.echo(
                f"Plan: {plan['rows']} rows across {len(plan['tables'])} tables, "
                f"{plan['assets']} assets ({plan['asset_bytes']} bytes), "
                f"estimated ~{plan['estimated_seconds']}s"
            )
            for name, count in plan["tables"].items():
                typer.echo(f"  {name}: {count}")
        return
    if not target:
        typer.echo(
            "Pass --to postgresql://<user>:<password>@host/db (or set BLOGGY_CLOUD_DATABASE_URL).",
            err=True,
        )
        raise typer.Exit(code=2)
    if not bucket_value:
        typer.echo("Pass --bucket s3://your-bucket (or set BLOGGY_AWS_BUCKET).", err=True)
        raise typer.Exit(code=2)
    if verify_only:
        report = _guard(
            lambda: migration.verify_migration(target, bucket_value, region=region_value)
        )
        if _json(ctx):
            typer.echo(json.dumps(report, indent=2))
        else:
            typer.echo("Verification passed." if report["ok"] else "Verification failed.")
            for name, counts in report["tables"].items():
                typer.echo(f"  {name}: local {counts['source']} / cloud {counts['target']}")
            assets = report["assets"]
            typer.echo(
                f"  assets: {assets['checked']}/{assets['expected']} checked"
                + (f", missing {len(assets['missing'])}" if assets["missing"] else "")
                + (f", mismatched {len(assets['mismatched'])}" if assets["mismatched"] else "")
            )
        raise typer.Exit(code=0 if report["ok"] else 1)

    def run() -> dict[str, Any]:
        typer.echo("Stopping the daemon and copying data to AWS…", err=True)
        return migration.run_migration(
            target,
            bucket_value,
            region=region_value,
            resume=resume,
            keep_local=keep_local,
        )

    result = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(result, indent=2))
    else:
        verification = result["verification"]
        if not verification["ok"]:
            typer.echo("Migration copied data but verification failed; config not changed.")
            typer.echo(
                "Run `bloggy migrate --aws --verify-only ...` after fixing the issue, or --resume."
            )
        else:
            typer.echo("Migration verified and cut over to AWS.")
            if result["cutover"] and not result["kept_local"]:
                typer.echo("Local database and assets were removed (--no-keep-local).")
            else:
                typer.echo("Local copy kept. Use `bloggy migrate --rollback` to return to it.")
        for name, counts in verification["tables"].items():
            typer.echo(f"  {name}: local {counts['source']} / cloud {counts['target']}")
    raise typer.Exit(code=0 if result["verification"]["ok"] else 1)


@app.command()
def doctor(ctx: typer.Context) -> None:
    """Check keys, database, dependencies and the daemon."""
    render_doctor(doctor_checks(), _json(ctx))


@app.command()
def status(ctx: typer.Context) -> None:
    """Show daemon, profile and recent activity."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return {
            "health": client.request("GET", "/health"),
            "config": client.request("GET", "/api/v1/config"),
            "profile": client.request("GET", "/api/v1/profile"),
            "events": client.request("GET", "/api/v1/events/recent?after=0&limit=5"),
            "url": client.base_url(),
        }

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return

    health = data["health"]
    profile = data["profile"]
    typer.echo(f"Bloggy {health['version']} — daemon {data['url']} ({health['database']})")
    typer.echo(f"  editor   {profile.get('name') or 'not set'}")
    if profile.get("about"):
        typer.echo(f"  writes   {profile['about']}")
    if profile.get("interests"):
        typer.echo(f"  topics   {', '.join(profile['interests'])}")
    events = data["events"].get("events", [])
    typer.echo(f"  activity {len(events)} recent event(s)")
    for event in events[-5:]:
        typer.echo(f"    #{event['id']:<4} {event['type']:<18} {event.get('payload') or ''}")


@app.command()
def ping(
    ctx: typer.Context,
    message: str = typer.Argument("hello", help="Message to record."),
) -> None:
    """Append a test event (useful to see live sync)."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", "/api/v1/ping", json_body={"message": message})

    event = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(event, indent=2))
    else:
        typer.echo(f"event #{event['id']} recorded")


@app.command()
def events(
    ctx: typer.Context,
    after: int = typer.Option(0, help="Start after this event id."),
    follow: bool = typer.Option(False, "--follow", "-f", help="Stream new events."),
    limit: int = typer.Option(20, help="How many recent events to show."),
) -> None:
    """Show the event stream."""
    if follow:
        _guard(client.ensure_daemon)
        try:
            for event in client.stream_events(after=after):
                if _json(ctx):
                    typer.echo(json.dumps(event))
                else:
                    typer.echo(
                        f"#{event['id']:<5} {event['type']:<20} {event.get('payload') or ''}"
                    )
        except KeyboardInterrupt:
            return
        return

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/events/recent?after={after}&limit={limit}")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for event in data.get("events", []):
        typer.echo(f"#{event['id']:<5} {event['type']:<20} {event.get('payload') or ''}")


@app.command()
def new(
    ctx: typer.Context,
    topic: str = typer.Argument(..., help="What to research."),
    ref: list[str] | None = typer.Option(None, "--ref", help="Reference file (repeatable)."),
    direct_draft: bool = typer.Option(
        False, "--direct-draft", help="Skip the research review and draft immediately."
    ),
    wait: bool = typer.Option(False, "--wait", help="Wait for the research brief."),
) -> None:
    """Start a research run."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/runs",
            json_body={
                "topic": topic,
                "references": ref or [],
                "direct_draft": direct_draft,
            },
        )

    data = _guard(run)
    if not (wait and _json(ctx)):
        if _json(ctx):
            typer.echo(json.dumps(data, indent=2))
        else:
            typer.echo(f"Run #{data['id']} started: {data['topic']}")
            typer.echo(f"  status {data['status']}")

    if wait:
        _watch_run(ctx, data["id"])


def _watch_run(ctx: typer.Context, run_id: int) -> dict[str, Any]:
    import time

    terminal = {
        "research_ready",
        "research_rejected",
        "article_ready",
        "article_rejected",
        "failed",
    }
    last = None
    while True:
        data = _guard(lambda: client.request("GET", f"/api/v1/runs/{run_id}"))
        if data["status"] != last:
            if not _json(ctx):
                typer.echo(f"  status {data['status']}")
            last = data["status"]
        if data["status"] in terminal:
            if _json(ctx):
                typer.echo(json.dumps(data, indent=2))
            else:
                _print_run(data)
            return data
        if data["status"] == "research_accepted" and data.get("error"):
            if not _json(ctx):
                typer.echo(f"  draft failed: {data['error']}")
            return data
        time.sleep(1.0)


@app.command("list")
def list_runs(
    ctx: typer.Context,
    status: str | None = typer.Option(None, help="Filter by status."),
    category: str | None = typer.Option(None, help="Filter by category."),
    tag: str | None = typer.Option(None, help="Filter by tag."),
    verdict: str | None = typer.Option(
        None, help="Filter by verdict: active (not rejected), accept, reject, published."
    ),
    limit: int = typer.Option(20),
) -> None:
    """List runs."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        from urllib.parse import urlencode

        params = {"limit": limit}
        for key, value in (
            ("status", status),
            ("category", category),
            ("tag", tag),
            ("verdict", verdict),
        ):
            if value:
                params[key] = value
        return client.request("GET", f"/api/v1/runs?{urlencode(params)}")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    runs = data.get("runs", [])
    if not runs:
        typer.echo("No runs yet. Start one with `bloggy new \"<topic>\"`.")
        return
    for item in runs:
        scope = item.get("category") or ""
        if item.get("tags"):
            scope += (" · " if scope else "") + ", ".join(item["tags"])
        suffix = f"  [{scope}]" if scope else ""
        typer.echo(f"#{item['id']:<4} {item['status']:<18} {item['topic']}{suffix}")


@app.command()
def taxonomy(ctx: typer.Context) -> None:
    """List known categories and tags."""
    data = _guard(
        lambda: (client.ensure_daemon(), client.request("GET", "/api/v1/taxonomy"))[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for category in data.get("categories", []):
        tags = ", ".join(category.get("tags") or [])
        typer_line = f"{category['name']} ({category['count']})"
        typer.echo(typer_line + (f": {tags}" if tags else ""))
    if not data.get("categories"):
        typer.echo("No categories yet.")


@app.command()
def scope(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    category: str | None = typer.Option(None, "--category", help="Brief category."),
    tag: list[str] | None = typer.Option(None, "--tag", help="Repeatable tag."),
) -> None:
    """Edit the category and tags on a research brief."""
    if category is None and tag is None:
        typer.echo("Pass --category and/or --tag.", err=True)
        raise typer.Exit(code=2)

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        body: dict[str, Any] = {}
        if category is not None:
            body["category"] = category
        if tag is not None:
            body["tags"] = tag
        return client.request("PATCH", f"/api/v1/runs/{run_id}/brief", json_body=body)

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        tags = ", ".join(data.get("tags") or [])
        typer.echo(f"Run #{run_id} scope: {data.get('category') or '-'} · {tags}")


@app.command()
def show(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    watch: bool = typer.Option(False, "--watch", help="Wait for the research brief."),
) -> None:
    """Show a run, its brief and sources."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}")

    if watch:
        data = _watch_run(ctx, run_id)
        if _json(ctx):
            return
        return

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        _print_run(data)


@app.command()
def export(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    out: Path | None = typer.Option(None, "--out", help="Write to a file instead of stdout."),
    bundle: bool = typer.Option(
        False, "--bundle", help="Export a zip bundle: article, storyboard, metadata and assets."
    ),
) -> None:
    """Export the drafted article as Markdown with YAML frontmatter, or a full bundle."""

    def run() -> str:
        client.ensure_daemon()
        return client.request_text("GET", f"/api/v1/runs/{run_id}/export")

    def run_bundle() -> bytes:
        client.ensure_daemon()
        return client.request_bytes("GET", f"/api/v1/runs/{run_id}/export/bundle")

    if bundle:
        try:
            data = run_bundle()
        except client.DaemonUnavailable as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=EXIT_DAEMON) from exc
        except Exception as exc:  # noqa: BLE001 - user-facing error
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        target = out or Path(f"bloggy-run-{run_id}-bundle")
        if _json(ctx):
            typer.echo(json.dumps({"run_id": run_id, "out": str(target), "bytes": len(data)}))
            return
        if target.suffix.lower() == ".zip":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            typer.echo(f"Wrote {target}")
            return
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(target)
            names = archive.namelist()
        typer.echo(f"Exported {len(names)} files to {target}")
        for name in names:
            typer.echo(f"  {name}")
        return

    try:
        document = run()
    except client.DaemonUnavailable as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=EXIT_DAEMON) from exc
    except Exception as exc:  # noqa: BLE001 - user-facing error
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if _json(ctx):
        typer.echo(json.dumps({"run_id": run_id, "document": document}))
        return
    if out is not None:
        out.write_text(document, encoding="utf-8")
        typer.echo(f"Wrote {out}")
        return
    typer.echo(document, nl=False)


@app.command()
def video(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    quality: str = typer.Option("final", "--quality", help="draft or final."),
    with_audio: bool | None = typer.Option(
        None,
        "--with-audio/--no-audio",
        help=(
            "Synthesize synced scene narration and mux it into the video. Default: auto, "
            "which pairs the video with the run's narration voice when one is ready."
        ),
    ),
    voice: str | None = typer.Option(
        None,
        "--voice",
        help="Voice id from the connected TTS provider (required with --with-audio if no default).",
    ),
    tts_provider: str | None = typer.Option(
        None, "--tts-provider", help="Connected TTS provider: elevenlabs or fish."
    ),
    wait: bool = typer.Option(False, "--wait", help="Wait for the render to finish."),
) -> None:
    """Render the article's storyboard as a Manim explainer video."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/video",
            json_body={
                "quality": quality,
                "include_audio": with_audio,
                "tts_provider": tts_provider,
                "voice_id": voice,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    audio_note = (
        f", voice-over {data['voice_id']}"
        if data.get("include_audio")
        else ", silent"
    )
    typer.echo(f"Video #{data['id']} queued for run #{run_id} ({quality}{audio_note}).")
    if data.get("audio_skipped_reason"):
        typer.echo(f"  Narration not paired: {data['audio_skipped_reason']}")
    if not wait:
        return
    last_progress = -1
    while True:
        current = _guard(
            lambda: client.request("GET", f"/api/v1/runs/{run_id}/video")
        )["video"]
        if current is None:
            typer.echo("No video found for this run.", err=True)
            raise typer.Exit(code=1)
        progress = int(current.get("progress") or 0)
        if progress != last_progress:
            typer.echo(f"  {current['status']} {progress}%")
            last_progress = progress
        if current["status"] in ("ready", "failed", "cancelled"):
            if current["status"] == "failed":
                typer.echo(current.get("error") or "Render failed.", err=True)
                raise typer.Exit(code=1)
            typer.echo(f"Video {current['status']}.")
            return
        time.sleep(1.0)


@app.command("video-cancel")
def video_cancel(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """Cancel an active video render."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/video/cancel")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Cancelling video #{data.get('video_id')}.")


@app.command("video-setup")
def video_setup(ctx: typer.Context) -> None:
    """Create the isolated Manim render environment."""

    from bloggy.video.renderer import RenderError, ensure_render_env

    try:
        python = ensure_render_env()
    except RenderError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if _json(ctx):
        typer.echo(json.dumps({"python": str(python)}))
    else:
        typer.echo(f"Render environment ready: {python}")
        from bloggy.video.renderer import render_available, tex_available

        ok, detail = render_available()
        typer.echo(f"  manim + ffmpeg  {detail if not ok else 'ok'}")
        latex = "ok" if tex_available() else "not found (equations render as plain text)"
        typer.echo(f"  latex           {latex}")


def _print_run(data: dict[str, Any]) -> None:
    typer.echo(f"Run #{data['id']} [{data['status']}] {data['topic']}")
    for agent, usage in (data.get("agent_usage") or {}).items():
        typer.echo(
            f"  {agent:<10} ${usage.get('cost_usd') or 0:.4f} · "
            f"{usage.get('total_tokens') or 0} tokens"
        )
    if data.get("error"):
        typer.echo(f"  error: {data['error']}")
    brief = data.get("brief")
    if brief:
        typer.echo("")
        typer.echo(f"Angle: {brief['angle']}")
        typer.echo(f"Thesis: {brief['thesis']}")
        if brief.get("outline"):
            typer.echo("Outline:")
            for index, item in enumerate(brief["outline"], start=1):
                typer.echo(f"  {index}. {item}")
        if brief.get("key_claims"):
            typer.echo("Key claims:")
            for claim in brief["key_claims"]:
                urls = ", ".join(claim.get("source_urls") or [])
                typer.echo(f"  - {claim['claim']}" + (f" ({urls})" if urls else ""))
        if brief.get("uncertainties"):
            typer.echo("Uncertainties:")
            for item in brief["uncertainties"]:
                typer.echo(f"  - {item}")
        if brief.get("suggested_feedback"):
            typer.echo("Suggested feedback:")
            for item in brief["suggested_feedback"]:
                typer.echo(f"  - [{item.get('target')}] {item.get('label')}")
    sources = data.get("sources") or []
    if sources:
        typer.echo("")
        typer.echo("Sources:")
        for source in sources:
            typer.echo(
                f"  [{source['id']}] {source['title'] or '(untitled)'} — {source['url']} "
                f"({source['status']})"
            )
    article = data.get("article")
    if article:
        typer.echo("")
        typer.echo(f"Draft: {article['title']}")
        if article.get("category") or article.get("tags"):
            typer.echo(
                f"  category {article.get('category') or '-'} · "
                f"tags {', '.join(article.get('tags') or []) or '-'}"
            )
        reviews = (article.get("seo_review") or {}).get("reviews") or []
        if reviews and reviews[0].get("score") is not None:
            typer.echo(f"  SEO score {reviews[0]['score']}/10")
        typer.echo("")
        typer.echo(display_markdown(article["markdown"]))
    feedback = data.get("feedback") or []
    if feedback:
        typer.echo("")
        typer.echo("Feedback:")
        for item in feedback:
            target = item.get("target_type") or ""
            if item.get("target_id"):
                target = f"{target}:{item['target_id']}"
            weight = float(item.get("weight", 1.0))
            origin = item.get("weight_source") or "default"
            if item.get("weight_model"):
                origin = f"{origin}: {item['weight_model']}"
            reason_text = "; ".join(item.get("reasons") or [])
            comment = item.get("comment") or ""
            note = " — ".join(part for part in (reason_text, comment) if part)
            stage = item.get("stage") or ""
            stage_tag = f"[{stage}] " if stage else ""
            run_ids = item.get("run_ids") or []
            combined_tag = (
                f" [combined runs {', '.join(f'#{rid}' for rid in run_ids)}]"
                if len(run_ids) > 1
                else ""
            )
            section_heading = item.get("section_heading") or ""
            section_tag = f" § {section_heading}" if section_heading else ""
            cats = item.get("category_labels") or item.get("categories") or []
            cat_tag = f" [{', '.join(cats)}]" if cats else ""
            quote = (item.get("quote") or "").strip()
            quote_tag = f' "{quote[:90]}"' if quote else ""
            typer.echo(
                f"  [{item.get('id')}] {stage_tag}{target} {item.get('verdict')}"
                f"{section_tag}{combined_tag}{cat_tag} "
                f"(weight {weight:.2f}, {origin} · {_scope_note(item.get('weight_meta'))})"
                + quote_tag
                + (f": {note}" if note else "")
            )
    if data.get("usage"):
        typer.echo("")
        typer.echo(f"Usage: {data['usage']}")


@app.command()
def draft(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """Start or restart drafting for an accepted run."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", f"/api/v1/runs/{run_id}/draft")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Drafting run #{run_id}.")


@app.command()
def delete(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    yes: bool = typer.Option(False, "--yes", help="Do not ask for confirmation."),
) -> None:
    """Delete a run from the workspace. Its learning data is kept."""
    if not yes:
        typer.confirm(
            f"Delete run #{run_id} from the workspace? Its brief and article stay as memory.",
            abort=True,
        )

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("DELETE", f"/api/v1/runs/{run_id}")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} deleted. Its learning data is kept.")


@app.command()
def redraft(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id of a rejected or accepted article."),
    note: str | None = typer.Option(
        None,
        "--note",
        help="What to add or change (required to redraft an article you accepted).",
    ),
) -> None:
    """Redraft an article: a rejected one from its notes, an accepted one with --note."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request(
                "POST", f"/api/v1/runs/{run_id}/article/redo", json_body={"note": note}
            ),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} redrafting with your notes.")


@app.command()
def refs(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    open_id: int | None = typer.Option(None, "--open", help="Reference id to open."),
) -> None:
    """List a run's reference files, or open one."""
    detail = _guard(
        lambda: (client.ensure_daemon(), client.request("GET", f"/api/v1/runs/{run_id}"))[1]
    )
    references = detail.get("references") or []
    if open_id is None:
        if _json(ctx):
            typer.echo(json.dumps(references, indent=2))
            return
        if not references:
            typer.echo("No references attached.")
        for ref in references:
            typer.echo(f"{ref['id']}  {ref['filename']}  ({ref['content_type']}, {ref['size']} B)")
        return
    ref = next((row for row in references if row["id"] == open_id), None)
    if ref is None:
        typer.echo(f"Reference {open_id} not found on run #{run_id}.", err=True)
        raise typer.Exit(code=1)
    data = _guard(
        lambda: client.request_bytes(
            "GET", f"/api/v1/runs/{run_id}/references/{open_id}/file"
        )
    )
    from bloggy.core.config import bloggy_home

    out_dir = bloggy_home() / "tmp" / "references"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{run_id}-{open_id}-{Path(ref['filename']).name}"
    target.write_bytes(data)
    typer.echo(str(target))
    import subprocess
    import sys

    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.Popen([opener, str(target)])  # noqa: S603
    except OSError:
        typer.echo("Could not launch a viewer; open the path above.", err=True)


@app.command()
def redo(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id of a rejected brief."),
) -> None:
    """Research a rejected brief again, carrying the rejection notes."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("POST", f"/api/v1/runs/{run_id}/research/redo"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{data['id']} researching again with notes from #{run_id}.")


@app.command("retry-research")
def retry_research(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """Retry a failed research run."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("POST", f"/api/v1/runs/{run_id}/research/retry"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} research retried.")


@app.command()
def accept(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    category: list[str] | None = typer.Option(
        None, "--category", "-c", help="Feedback category (repeatable)."
    ),
    reason: list[str] | None = typer.Option(None, "--reason", help="Repeatable reason."),
    comment: str | None = typer.Option(None, "--comment"),
) -> None:
    """Accept the research brief."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/research/accept",
            json_body={
                "categories": category or [],
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} research accepted.")


@app.command()
def reject(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    category: list[str] | None = typer.Option(
        None, "--category", "-c", help="Feedback category (repeatable)."
    ),
    reason: list[str] | None = typer.Option(None, "--reason", help="Repeatable reason."),
    comment: str | None = typer.Option(None, "--comment"),
) -> None:
    """Reject the research brief with reasons and a comment."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/research/reject",
            json_body={
                "categories": category or [],
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} research rejected.")


@app.command("article-accept")
def article_accept(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    category: list[str] | None = typer.Option(
        None, "--category", "-c", help="Feedback category (repeatable)."
    ),
    reason: list[str] | None = typer.Option(None, "--reason", help="Repeatable reason."),
    comment: str | None = typer.Option(None, "--comment"),
) -> None:
    """Accept the drafted article."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/article/accept",
            json_body={
                "categories": category or [],
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} article accepted.")


@app.command("article-reject")
def article_reject(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    category: list[str] | None = typer.Option(
        None, "--category", "-c", help="Feedback category (repeatable)."
    ),
    reason: list[str] | None = typer.Option(None, "--reason", help="Repeatable reason."),
    comment: str | None = typer.Option(None, "--comment"),
) -> None:
    """Reject the drafted article with reasons and a comment."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/article/reject",
            json_body={
                "categories": category or [],
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Run #{run_id} article rejected.")


@app.command("article-edit")
def article_edit(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    file: Path | None = typer.Option(
        None,
        "--file",
        "-f",
        help="Markdown file with the edited article. Without it, $EDITOR opens the current draft.",
    ),
    title: str | None = typer.Option(None, "--title", help="New title."),
    note: str = typer.Option(
        "", "--note", help="What you changed and why; it teaches the drafter."
    ),
) -> None:
    """Edit the drafted article by hand. Saved as a new version the drafter learns from."""

    def current() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}")

    if file is not None:
        try:
            markdown = file.read_text()
        except OSError as exc:
            typer.echo(f"Could not read {file}: {exc}", err=True)
            raise typer.Exit(code=2) from None
    else:
        detail = _guard(current)
        article = detail.get("article") or {}
        if not article:
            typer.echo(f"Run #{run_id} has no draft to edit yet.", err=True)
            raise typer.Exit(code=1)
        original = article.get("display_markdown") or article.get("markdown") or ""
        edited = typer.edit(original, extension=".md")
        if edited is None or edited.strip() == original.strip():
            if title is None:
                typer.echo("No changes.")
                return
            edited = original
        markdown = edited

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PUT",
            f"/api/v1/runs/{run_id}/article",
            json_body={"markdown": markdown, "title": title, "note": note},
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps({k: v for k, v in data.items() if k != "run"}, indent=2))
    elif not data.get("changed"):
        typer.echo("No changes.")
    else:
        typer.echo(
            f"Run #{run_id}: saved as version {data.get('version')}. "
            "The drafter learns from your edit."
        )


@app.command("feedback-categories")
def feedback_categories_cmd(
    ctx: typer.Context,
    stage: str | None = typer.Option(None, "--stage", help="Filter by research or draft."),
) -> None:
    """List canonical editorial feedback categories."""
    from bloggy.core.feedback_taxonomy import list_feedback_categories

    rows = list_feedback_categories(stage)
    if _json(ctx):
        typer.echo(json.dumps({"categories": rows}, indent=2))
        return
    for row in rows:
        stages = "/".join(row["stages"])
        typer.echo(f"{row['key']:<20} [{stages:<14}] {row['label']} — {row['description']}")


@app.command()
def feedback(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    target: str | None = typer.Option(
        None,
        "--target",
        help="article, section, source, visual, scene, audio or research.",
    ),
    target_id: str | None = typer.Option(None, "--target-id", help="Block, scene or source id."),
    section: str | None = typer.Option(
        None,
        "--section",
        "-s",
        help="Section heading, 1-based section number, or block id for sectional draft feedback.",
    ),
    quote: str = typer.Option(
        "",
        "--quote",
        "-q",
        help="Quoted passage from the draft; auto-matches the section containing it.",
    ),
    category: list[str] | None = typer.Option(
        None,
        "--category",
        "-c",
        help="Feedback category (repeatable, e.g. tone_style, incorrect_info, vagueness, "
        "missed_request, source_unreliable).",
    ),
    verdict: str = typer.Option("note", help="note, accept or reject."),
    reason: list[str] | None = typer.Option(None, "--reason"),
    comment: str = typer.Option("", "--comment"),
) -> None:
    """Record feedback on a run, draft section (by --quote or --section), research, or source."""
    resolved_target = target or ("section" if (quote.strip() or section) else "article")

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/feedback",
            json_body={
                "run_id": run_id,
                "target_type": resolved_target,
                "target_id": target_id,
                "section": section,
                "quote": quote,
                "categories": category or [],
                "verdict": verdict,
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        weight = data.get("weight", 1.0)
        source = data.get("weight_source") or "default"
        model = data.get("weight_model")
        basis = f"{source}: {model}" if model else source
        actual_target = data.get("target_type") or resolved_target
        sec_name = data.get("section_heading")
        loc = f"{actual_target} ({sec_name})" if sec_name else actual_target
        cats = data.get("category_labels") or []
        cat_text = f" [{', '.join(cats)}]" if cats else ""
        typer.echo(
            f"Feedback recorded on {loc}{cat_text} "
            f"(weight {float(weight):.2f}, {basis} · {_scope_note(data.get('weight_meta'))})."
        )


@app.command("research-feedback")
def research_feedback_combined(
    ctx: typer.Context,
    run_ids: list[int] = typer.Argument(..., help="Two or more run ids to review together."),
    verdict: str = typer.Option("note", help="note, accept or reject."),
    category: list[str] | None = typer.Option(
        None, "--category", "-c", help="Feedback category (repeatable)."
    ),
    reason: list[str] | None = typer.Option(None, "--reason", help="Repeatable reason."),
    comment: str = typer.Option("", "--comment", help="Combined feedback across these briefs."),
) -> None:
    """Record one combined research feedback signal across multiple research runs."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/research/feedback",
            json_body={
                "run_ids": run_ids,
                "verdict": verdict,
                "categories": category or [],
                "reasons": reason or [],
                "comment": comment,
            },
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        weight = data.get("weight", 1.0)
        source = data.get("weight_source") or "default"
        model = data.get("weight_model")
        basis = f"{source}: {model}" if model else source
        joined = ", ".join(f"#{rid}" for rid in data.get("run_ids") or run_ids)
        typer.echo(
            f"Combined research {verdict} recorded across {joined} "
            f"(weight {float(weight):.2f}, {basis} · {_scope_note(data.get('weight_meta'))})."
        )


@app.command()
def versions(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """List article versions for a run."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/runs/{run_id}/versions")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for row in data.get("versions", []):
        typer.echo(f"v{row['version']:<3} {row['author']:<8} {row.get('note') or ''}")


@app.command()
def costs(
    ctx: typer.Context,
    days: int = typer.Option(30, help="Window in days."),
) -> None:
    """Show spend by agent and by run."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/costs?days={days}")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    totals = data.get("totals", {})
    typer.echo(
        f"Total ${totals.get('cost_usd') or 0:.4f} · {totals.get('total_tokens') or 0} tokens"
    )
    for agent, usage in data.get("agents", {}).items():
        typer.echo(
            f"  {agent:<10} ${usage.get('cost_usd') or 0:.4f} · "
            f"{usage.get('total_tokens') or 0} tokens"
        )
    typer.echo("Runs:")
    for row in data.get("runs", [])[:20]:
        typer.echo(f"  #{row['id']:<4} ${row['cost_usd']:.4f}  {row['topic']}")


prompts_app = typer.Typer(help="Inspect and move the learned instructions.")
app.add_typer(prompts_app, name="prompts")


@prompts_app.command("list")
def prompts_list(ctx: typer.Context) -> None:
    """List active instruction fragments."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        data = client.request("GET", "/api/v1/prompts")
        data["learning"] = client.request("GET", "/api/v1/prompts/learning")
        return data

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for item in data.get("fragments", []):
        scope = item["scope_type"] + (f":{item['scope_value']}" if item["scope_value"] else "")
        author = " (yours)" if item.get("by_editor") else ""
        typer.echo(f"#{item['id']:<4} [{scope}] {item['agent_role']}{author}: {item['text']}")
    learning = data.get("learning") or {}
    waiting = int(learning.get("waiting") or 0)
    last = learning.get("last") or {}
    if last.get("type") == "failed":
        typer.echo(f"\nThe last update failed: {last.get('error') or 'unknown error'}")
    elif last.get("type") == "refined" and not waiting:
        summary = _change_summary(last)
        since = (last.get("at") or "")[:16].replace("T", " ")
        typer.echo(
            f"\nLast update{f' ({since} UTC)' if since else ''}: "
            f"{last.get('message') or 'Instructions updated'}"
            f" ({summary or 'no instructions changed'})."
        )
    if waiting and learning.get("run_id") is not None:
        since = (last.get("at") or "")[:16].replace("T", " ")
        noun = "decision" if waiting == 1 else "decisions"
        typer.echo(
            f"\n{waiting} {noun} since the last update"
            + (f" ({since} UTC)" if since else "")
            + f". Run `bloggy prompts refine {learning['run_id']}` to learn from them now."
        )
        for item in (learning.get("waiting_decisions") or [])[:5]:
            action = _DECISION_WORDS.get(item.get("verdict") or "", "note")
            comment = (item.get("comment") or "").strip()
            typer.echo(
                f"  - Run #{item.get('run_id')}: {item.get('target_type')} {action}"
                + (f', "{comment[:120]}"' if comment else "")
            )


def _change_summary(last: dict[str, Any]) -> str:
    """'2 added, 1 revised' for the last instruction update, or '' when nothing changed."""
    parts = []
    for key in ("added", "revised", "retired"):
        count = int(last.get(key) or 0)
        if count:
            parts.append(f"{count} {key}")
    return ", ".join(parts)


def _print_instruction_change(ctx: typer.Context, data: dict[str, Any]) -> None:
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    commit = data.get("commit") or {}
    typer.echo(f"{commit.get('message', 'Instructions updated')} (commit #{commit.get('id')}).")
    typer.echo(f"{len(data.get('fragments') or [])} active instruction(s).")


_DECISION_WORDS = {
    "accept": "accepted",
    "reject": "rejected",
    "accepted": "kept",
    "rejected": "dropped",
    "published": "published",
}


@prompts_app.command("why")
def prompts_why(
    ctx: typer.Context,
    fragment_id: int = typer.Argument(..., help="Instruction id from `bloggy prompts list`."),
) -> None:
    """Show why an instruction exists: each revision, its reason and the decisions behind it."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/prompts/fragments/{fragment_id}")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    scope = data["scope_type"] + (f":{data['scope_value']}" if data["scope_value"] else "")
    state = "active" if data.get("active") else "retired"
    typer.echo(f"#{data['id']} [{scope}] {data['agent_role']} ({state})")
    typer.echo(f"  {data['text']}")
    for version in data.get("versions", []):
        when = (version.get("created_at") or "")[:16].replace("T", " ")
        author = "written by you" if version.get("by_editor") else "learned"
        typer.echo("")
        typer.echo(f"Revision {version['version']}, {author} {when} UTC")
        if version.get("rationale"):
            typer.echo(f"  Why: {version['rationale']}")
        for decision in version.get("decisions", []):
            action = _DECISION_WORDS.get(decision.get("verdict") or "", "note")
            note = (decision.get("comment") or "; ".join(decision.get("reasons") or "")).strip()
            title = (decision.get("run_title") or "").strip()
            source = decision.get("source") or {}
            about = (
                f" ({source.get('domain') or '-'}: {(source.get('title') or '')[:60]})"
                if source
                else ""
            )
            typer.echo(
                f"  From run #{decision['run_id']}"
                + (f" ({title[:60]})" if title else "")
                + f": {decision['target_type']} {action}{about}"
                + (f", \"{note[:120]}\"" if note else "")
            )


@prompts_app.command("add")
def prompts_add(
    ctx: typer.Context,
    text: str = typer.Argument(..., help="The instruction, written to the agent."),
    role: str = typer.Option("drafter", "--role", help="researcher, drafter, seo or narrator."),
    category: str | None = typer.Option(
        None, "--category", help="Apply only to this category (drafter and seo)."
    ),
    tag: str | None = typer.Option(None, "--tag", help="Apply only to this tag."),
) -> None:
    """Write a standing instruction yourself; the refiner will not reword or retire it."""
    scope_type, scope_value = (
        ("category", category) if category else (("tag", tag) if tag else ("global", ""))
    )

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            "/api/v1/prompts/fragments",
            json_body={
                "agent_role": role,
                "text": text,
                "scope_type": scope_type,
                "scope_value": scope_value or "",
            },
            timeout=120.0,
        )

    _print_instruction_change(ctx, _guard(run))


@prompts_app.command("edit")
def prompts_edit(
    ctx: typer.Context,
    fragment_id: int = typer.Argument(..., help="Instruction id from `bloggy prompts list`."),
    text: str = typer.Argument(..., help="The new wording."),
) -> None:
    """Reword a learned instruction."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PATCH",
            f"/api/v1/prompts/fragments/{fragment_id}",
            json_body={"text": text},
            timeout=120.0,
        )

    _print_instruction_change(ctx, _guard(run))


@prompts_app.command("retire")
def prompts_retire(
    ctx: typer.Context,
    fragment_id: int = typer.Argument(..., help="Instruction id from `bloggy prompts list`."),
) -> None:
    """Retire a learned instruction so agents stop following it (history is kept)."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "DELETE", f"/api/v1/prompts/fragments/{fragment_id}", timeout=120.0
        )

    _print_instruction_change(ctx, _guard(run))


@prompts_app.command("timeline")
def prompts_timeline(ctx: typer.Context) -> None:
    """Show the commit history."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/prompts/timeline")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for commit in data.get("commits", []):
        tag = f" [{commit['tag']}]" if commit.get("tag") else ""
        delta = []
        if commit.get("added"):
            delta.append(f"+{commit['added']}")
        if commit.get("revised"):
            delta.append(f"~{commit['revised']}")
        if commit.get("retired"):
            delta.append(f"-{commit['retired']}")
        suffix = f" {' '.join(delta)}" if delta else ""
        typer.echo(
            f"#{commit['id']:<4}{tag} {commit['message']} "
            f"({commit['fragments']} fragments{suffix})"
        )
        for change in commit.get("changes", []):
            scope = change["scope_type"] + (
                f":{change['scope_value']}" if change.get("scope_value") else ""
            )
            typer.echo(
                f"       {change['op']} #{change['id']} [{scope}] "
                f"{change['agent_role']}: {change['text']}"
            )
            if change["op"] == "revised" and change.get("previous"):
                typer.echo(f"         was: {change['previous']}")


@prompts_app.command("diff")
def prompts_diff(
    ctx: typer.Context,
    a: int = typer.Argument(...),
    b: int = typer.Argument(...),
) -> None:
    """Diff two commits."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", f"/api/v1/prompts/diff?a={a}&b={b}")

    data = _guard(run)
    typer.echo(data.get("diff") or "(no difference)")


@prompts_app.command("checkout")
def prompts_checkout(
    ctx: typer.Context,
    commit_id: int = typer.Argument(...),
) -> None:
    """Move the instructions to an earlier commit."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", "/api/v1/prompts/checkout", json_body={"commit_id": commit_id}
        )

    data = _guard(run)
    typer.echo(f"Checked out commit {commit_id}; new head #{data['id']}.")


@prompts_app.command("tag")
def prompts_tag(
    ctx: typer.Context,
    commit_id: int = typer.Argument(...),
    name: str = typer.Argument(...),
) -> None:
    """Name a commit."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", "/api/v1/prompts/tag", json_body={"commit_id": commit_id, "name": name}
        )

    data = _guard(run)
    typer.echo(f"Tagged commit {commit_id} as {data['tag']}.")


@prompts_app.command("refine")
def prompts_refine(
    ctx: typer.Context,
    run_id: int = typer.Argument(...),
) -> None:
    """Refine the instructions from a run's feedback now."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("POST", "/api/v1/prompts/refine", json_body={"run_id": run_id})

    _guard(run)
    typer.echo("Refinement queued.")


@prompts_app.command("preview")
def prompts_preview(
    ctx: typer.Context,
    run_id: int = typer.Argument(...),
) -> None:
    """Show what the refiner would change, without applying it."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST", "/api/v1/prompts/refine/preview", json_body={"run_id": run_id}
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    typer.echo(data["message"])
    operations = data.get("operations") or []
    if not operations:
        typer.echo("Nothing to change yet.")
        return
    for item in operations:
        scope = item.get("scope_type") + (
            f":{item['scope_value']}" if item.get("scope_value") else ""
        )
        if item["op"] == "add":
            typer.echo(f"add for {scope} {item['agent_role']}: {item['text']}")
        elif item["op"] == "revise":
            typer.echo(f"revise #{item['fragment_id']}: {item['text']}")
            if item.get("current_text"):
                typer.echo(f"  was: {item['current_text']}")
        else:
            typer.echo(f"retire #{item['fragment_id']}: {item.get('current_text') or ''}")
        if item.get("rationale"):
            typer.echo(f"  why: {item['rationale']}")
        ids = item.get("feedback_ids") or []
        if ids:
            typer.echo(f"  from decisions: {', '.join(str(i) for i in ids)}")
    typer.echo("Run `bloggy prompts refine <run_id>` to apply these changes.")


@app.command()
def source(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    source_id: int = typer.Argument(..., help="Source id."),
    accept: bool = typer.Option(False, "--accept"),
    reject: bool = typer.Option(False, "--reject"),
    category: list[str] | None = typer.Option(
        None,
        "--category",
        "-c",
        help="Feedback category (e.g. source_unreliable, source_outdated).",
    ),
    note: str | None = typer.Option(None, "--note"),
) -> None:
    """Accept or reject one source on a run."""
    if accept == reject:
        typer.echo("Pass exactly one of --accept or --reject.", err=True)
        raise typer.Exit(code=2)
    status = "accepted" if accept else "rejected"

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "PATCH",
            f"/api/v1/runs/{run_id}/sources/{source_id}",
            json_body={"status": status, "note": note, "categories": category or []},
        )

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Source {source_id} {status}.")


@app.command()
def mcp() -> None:
    """Run the MCP server over stdio (for Hermes and other agents)."""
    import asyncio

    from bloggy.mcp_server import build_server

    asyncio.run(build_server().run_stdio_async())


@profile_app.command("show")
def profile_show(ctx: typer.Context) -> None:
    """Show your editor profile."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("GET", "/api/v1/profile")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for key in ("name", "about", "interests", "website", "publisher", "audience", "tone"):
        value = data.get(key)
        if isinstance(value, list):
            value = ", ".join(value)
        typer.echo(f"{key:<10} {value or ''}")


@profile_app.command("set")
def profile_set(
    ctx: typer.Context,
    name: str | None = typer.Option(None),
    about: str | None = typer.Option(None),
    interests: str | None = typer.Option(None, help="Comma-separated."),
    audience: str | None = typer.Option(None),
    website: str | None = typer.Option(None, help="Blog website URL."),
    publisher: str | None = typer.Option(None, help="Blog publisher (e.g. wordpress)."),
    tone: str | None = typer.Option(None),
) -> None:
    """Update your editor profile."""
    body: dict[str, Any] = {}
    if name is not None:
        body["name"] = name
    if about is not None:
        body["about"] = about
    if interests is not None:
        body["interests"] = [part.strip() for part in interests.split(",") if part.strip()]
    if audience is not None:
        body["audience"] = audience
    if website is not None:
        body["website"] = website
    if publisher is not None:
        body["publisher"] = publisher
    if tone is not None:
        body["tone"] = tone
    if not body:
        typer.echo("Nothing to update. Pass at least one option.", err=True)
        raise typer.Exit(code=2)

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request("PUT", "/api/v1/profile", json_body=body)

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo("Profile updated.")


tts_app = typer.Typer(help="Voice provider setup (ElevenLabs CLI or API key).")
app.add_typer(tts_app, name="tts")


@tts_app.command("setup")
def tts_setup(
    ctx: typer.Context,
    provider: str = typer.Option("elevenlabs", "--provider", help="elevenlabs or fish."),
    api_key: str | None = typer.Option(
        None, "--api-key", help="API key (ELEVENLABS_API_KEY for ElevenLabs)."
    ),
    use_cli: bool = typer.Option(
        False, "--use-cli", help="Use the official ElevenLabs CLI login."
    ),
    voice: str | None = typer.Option(None, "--voice", help="Default voice / reference id."),
) -> None:
    """Set up a voice provider key (ElevenLabs CLI login or ELEVENLABS_API_KEY)."""
    from bloggy.cli.voice_setup import setup_elevenlabs
    from bloggy.core.config import load_config, save_config
    from bloggy.core.secrets import store_key

    provider = provider.strip().lower()
    if provider not in ("elevenlabs", "fish"):
        typer.echo("provider must be elevenlabs or fish", err=True)
        raise typer.Exit(code=2)
    if provider == "elevenlabs":
        result = setup_elevenlabs(
            interactive=not _json(ctx), use_cli=use_cli, api_key=api_key
        )
    else:
        key = api_key.strip() if api_key and api_key.strip() else None
        if key is None and sys.stdin.isatty():
            entered = typer.prompt(
                "FISH_AUDIO_API_KEY (leave blank to skip)", hide_input=True, default=""
            )
            key = entered.strip() or None
        if key:
            store_key("fish", key)
        result = {
            "configured": bool(key),
            "source": "key" if key else "none",
            "env_var": "FISH_AUDIO_API_KEY",
        }
    config = load_config()
    config.tts_provider = provider
    if voice is not None:
        config.tts_voice = voice.strip() or None
    save_config(config)
    if _json(ctx):
        typer.echo(json.dumps({**result, "provider": provider}, indent=2))
    elif result.get("configured"):
        typer.echo(
            f"{provider} ready ({result.get('source')}); env var {result.get('env_var')}."
        )
    else:
        env_var = result.get("env_var")
        typer.echo(
            f"{provider} not configured yet. Set {env_var} in .env or run `bloggy tts setup`."
        )


train_app = typer.Typer(help="Training dataset export.")
app.add_typer(train_app, name="train")
wordpress_app = typer.Typer(help="WordPress publishing.")
app.add_typer(wordpress_app, name="wordpress")
proposals_app = typer.Typer(help="Managing-editor edit proposals.")
app.add_typer(proposals_app, name="proposals")
telegram_app = typer.Typer(help="Telegram bot pairing and status.")
app.add_typer(telegram_app, name="telegram")


@app.command()
def audio(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    provider: str | None = typer.Option(None, "--provider", help="elevenlabs or fish."),
    voice: str | None = typer.Option(None, "--voice", help="Voice / reference id."),
    script_file: Path | None = typer.Option(None, "--script-file", help="Narration script file."),
    fmt: str = typer.Option("mp3", "--format", help="mp3 or wav."),
    wait: bool = typer.Option(False, "--wait", help="Wait for synthesis to finish."),
) -> None:
    """Synthesize audio narration for an article."""
    script = script_file.read_text(encoding="utf-8") if script_file else None

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        return client.request(
            "POST",
            f"/api/v1/runs/{run_id}/audio",
            json_body={
                "provider": provider,
                "voice": voice,
                "script": script,
                "format": fmt,
            },
        )

    data = _guard(run)
    if _json(ctx) and not wait:
        typer.echo(json.dumps(data, indent=2))
        return
    if not _json(ctx):
        typer.echo(f"Audio #{data['id']} queued for run #{run_id}.")
    if not wait:
        return
    last = None
    while True:
        current = _guard(lambda: client.request("GET", f"/api/v1/runs/{run_id}/audio"))
        track = current.get("audio") or {}
        status = track.get("status")
        if status != last:
            if not _json(ctx):
                typer.echo(f"  {status}")
            last = status
        if status in ("ready", "failed"):
            if _json(ctx):
                typer.echo(json.dumps(track, indent=2))
            if status == "failed":
                if not _json(ctx):
                    typer.echo(track.get("error") or "Audio failed.", err=True)
                raise typer.Exit(code=1)
            return
        time.sleep(1.0)


@app.command("video-download")
def video_download(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    quality: str = typer.Option("final", "--quality", help="final or preview."),
    subtitles: bool = typer.Option(
        False, "--subtitles", help="Also save the .srt subtitles next to the video."
    ),
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Output path (default: <article-title>.mp4 in the current directory).",
    ),
) -> None:
    """Download the rendered explainer video (and optionally its subtitles)."""
    if quality not in ("final", "preview"):
        typer.echo("--quality must be final or preview.", err=True)
        raise typer.Exit(code=1)

    def fetch_title() -> str:
        client.ensure_daemon()
        run = client.request("GET", f"/api/v1/runs/{run_id}")
        return str((run.get("article") or {}).get("title") or "")

    def fetch_video() -> bytes:
        client.ensure_daemon()
        return client.request_bytes(
            "GET", f"/api/v1/runs/{run_id}/video/file?kind={quality}"
        )

    def fetch_subtitles() -> bytes:
        client.ensure_daemon()
        return client.request_bytes("GET", f"/api/v1/runs/{run_id}/video/file?kind=subtitles")

    title = _guard(fetch_title)
    from bloggy.services.export import file_stem

    stem = file_stem(title, run_id)
    target = out or Path(f"{stem}{'' if quality == 'final' else '-preview'}.mp4")
    data = _guard(fetch_video)
    target.write_bytes(data)
    subtitle_path: str | None = None
    subtitle_bytes = 0
    if subtitles:
        srt = _guard(fetch_subtitles)
        srt_target = target.with_suffix(".srt")
        srt_target.write_bytes(srt)
        subtitle_path, subtitle_bytes = str(srt_target), len(srt)
    if _json(ctx):
        payload: dict[str, Any] = {
            "run_id": run_id,
            "path": str(target),
            "bytes": len(data),
            "quality": quality,
        }
        if subtitle_path:
            payload["subtitles_path"] = subtitle_path
            payload["subtitles_bytes"] = subtitle_bytes
        typer.echo(json.dumps(payload, indent=2))
    else:
        typer.echo(f"Video for run #{run_id} saved to {target} ({len(data)} bytes).")
        if subtitle_path:
            typer.echo(f"Subtitles saved to {subtitle_path} ({subtitle_bytes} bytes).")


@app.command("audio-download")
def audio_download(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Output path (default: <article-title>-narration.<format> in the current directory).",
    ),
) -> None:
    """Download the ready narration audio for a run as an MP3/WAV file."""

    def fetch_info() -> dict[str, Any]:
        client.ensure_daemon()
        info = client.request("GET", f"/api/v1/runs/{run_id}/audio")
        run = client.request("GET", f"/api/v1/runs/{run_id}")
        info["title"] = (run.get("article") or {}).get("title") or ""
        return info

    def fetch_bytes() -> bytes:
        client.ensure_daemon()
        return client.request_bytes("GET", f"/api/v1/runs/{run_id}/audio/file?download=1")

    info = _guard(fetch_info)
    track = info.get("audio") or {}
    fmt = str(info.get("download_format") or track.get("format") or "mp3").lower()
    from bloggy.services.export import file_stem

    target = out or Path(f"{file_stem(info.get('title'), run_id)}-narration.{fmt}")
    data = _guard(fetch_bytes)
    target.write_bytes(data)
    if _json(ctx):
        typer.echo(
            json.dumps(
                {"run_id": run_id, "path": str(target), "bytes": len(data), "format": fmt},
                indent=2,
            )
        )
    else:
        typer.echo(f"Audio for run #{run_id} saved to {target} ({len(data)} bytes).")


@app.command()
def figures(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    regenerate: str | None = typer.Option(
        None, "--regenerate", help="Figure key to make again, e.g. fig-1."
    ),
    prompt: str | None = typer.Option(
        None, "--prompt", help="New prompt for an image figure (with --regenerate)."
    ),
    download: str | None = typer.Option(
        None, "--download", help="Figure key to save to a file in the current directory."
    ),
) -> None:
    """List the figures the drafter asked for, remake one, or download one."""

    def run() -> dict[str, Any]:
        client.ensure_daemon()
        if regenerate:
            return client.request(
                "POST",
                f"/api/v1/runs/{run_id}/figures/{regenerate}/regenerate",
                json_body={"prompt": prompt},
            )
        return client.request("GET", f"/api/v1/runs/{run_id}/figures")

    if download:
        def fetch() -> bytes:
            client.ensure_daemon()
            return client.request_bytes(
                "GET", f"/api/v1/runs/{run_id}/figures/{download}/file"
            )

        data = _guard(fetch)
        ext = "png"
        if data[:3] == b"\xff\xd8\xff":
            ext = "jpg"
        elif data[:4] == b"RIFF":
            ext = "webp"
        target = Path(f"run-{run_id}-{download}.{ext}")
        target.write_bytes(data)
        if _json(ctx):
            typer.echo(json.dumps({"path": str(target), "bytes": len(data)}, indent=2))
        else:
            typer.echo(f"Figure {download} saved to {target} ({len(data)} bytes).")
        return

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    if regenerate:
        typer.echo(f"Figure {data.get('key')} queued to be made again.")
        return
    rows = data.get("figures") or []
    if not rows:
        typer.echo("This draft asked for no figures.")
        return
    for row in rows:
        engine = "Manim" if row.get("engine") == "manim" else (row.get("model") or "image model")
        line = f"{row['key']:<8} {row['status']:<10} {engine}: {row.get('alt') or ''}"
        typer.echo(line)
        if row.get("error"):
            typer.echo(f"         {row['error']}")


@app.command("audio-script")
def audio_script(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    generate: bool = typer.Option(False, "--generate", help="Generate the narration script."),
    file: Path | None = typer.Option(None, "--file", help="Replace the script with this file."),
) -> None:
    """Show, generate or replace the narration script."""
    if generate:
        data = _guard(
            lambda: (
                client.ensure_daemon(),
                client.request("POST", f"/api/v1/runs/{run_id}/audio/script", json_body={}),
            )[1]
        )
        if _json(ctx):
            typer.echo(json.dumps(data, indent=2))
        else:
            typer.echo("Narration script queued.")
        return
    if file is not None:
        script = file.read_text(encoding="utf-8")
        data = _guard(
            lambda: (
                client.ensure_daemon(),
                client.request(
                    "PATCH",
                    f"/api/v1/runs/{run_id}/audio/script",
                    json_body={"script": script},
                ),
            )[1]
        )
        if _json(ctx):
            typer.echo(json.dumps(data, indent=2))
        else:
            typer.echo(f"Script updated ({len(script)} chars).")
        return
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("GET", f"/api/v1/runs/{run_id}/audio"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    track = data.get("audio") or {}
    typer.echo(track.get("script") or "(no script yet)")


@train_app.command("export")
def train_export(
    ctx: typer.Context,
    fmt: str = typer.Option("jsonl", "--format", help="jsonl, anthropic or openai."),
    status: str = typer.Option("approved", "--status", help="approved or all."),
    out: Path | None = typer.Option(None, "--out", help="Output JSONL path."),
) -> None:
    """Build a local fine-tuning dataset from accepted articles and feedback."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request(
                "POST",
                "/api/v1/train/export",
                json_body={"format": fmt, "status": status},
            ),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    target = out or Path(f"bloggy-training-{fmt}.jsonl")
    target.write_text(data["jsonl"], encoding="utf-8")
    counts = ", ".join(f"{key}={value}" for key, value in sorted(data["counts"].items()))
    typer.echo(f"Wrote {data['records']} records to {target}" + (f" ({counts})" if counts else ""))


@wordpress_app.command("connect")
def wordpress_connect(
    ctx: typer.Context,
    url: str | None = typer.Option(None, "--url", help="WordPress site URL (REST mode)."),
    username: str | None = typer.Option(None, "--username", help="WordPress username (REST mode)."),
    app_password: str | None = typer.Option(
        None, "--app-password", help="WordPress application password (stored in keychain)."
    ),
    mode: str = typer.Option("rest", "--mode", help="rest or cli (WP-CLI)."),
    path: str | None = typer.Option(None, "--path", help="WordPress files path (WP-CLI mode)."),
    ssh: str | None = typer.Option(None, "--ssh", help="SSH target (WP-CLI mode)."),
    validate: bool = typer.Option(
        True, "--validate/--no-validate", help="Check the sign-in before saving it."
    ),
    browser: bool = typer.Option(
        True, "--browser/--no-browser", help="Open the WordPress approval page."
    ),
) -> None:
    """Connect a WordPress site for publishing via REST or WP-CLI.

    In REST mode without --app-password, Bloggy opens your site's "Authorize Application"
    page: approve Bloggy while signed in, then paste the Application Password it shows.
    """
    if mode == "rest" and url and not app_password:
        info = _guard(
            lambda: (
                client.ensure_daemon(),
                client.request(
                    "GET", f"/api/v1/wordpress/authorize?url={quote(url, safe='')}"
                ),
            )[1]
        )
        authorize_url = info["authorize_url"]
        # Non-interactive callers (agents, --json, piped stdin) get the URL, never a prompt.
        if _json(ctx) or not sys.stdin.isatty():
            payload = {
                "needs": "app_password",
                "site": info.get("site") or url,
                "authorize_url": authorize_url,
                "message": (
                    "Approve Bloggy at authorize_url, then re-run with "
                    "--app-password and --username."
                ),
            }
            if _json(ctx):
                typer.echo(json.dumps(payload, indent=2))
            else:
                typer.echo(payload["message"], err=True)
                typer.echo(f"  {authorize_url}", err=True)
            raise typer.Exit(code=1)
        typer.echo("Approve Bloggy on your WordPress site (sign in there if asked):")
        typer.echo(f"  {authorize_url}")
        if browser:
            import webbrowser

            webbrowser.open(authorize_url)
        typer.echo("WordPress then shows a new Application Password for Bloggy.")
        if not username:
            username = typer.prompt("WordPress username or email")
        app_password = typer.prompt("Application Password", hide_input=True)
        url = info.get("site") or url
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request(
                "POST",
                "/api/v1/wordpress/connect",
                json_body={
                    "url": url,
                    "username": username,
                    "app_password": app_password,
                    "mode": mode,
                    "path": path,
                    "ssh": ssh,
                    "verify": validate,
                },
            ),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        target = data.get("url") or data.get("path") or "-"
        who = (data.get("identity") or {}).get("username") or data.get("username")
        suffix = f" as {who}" if who else ""
        typer.echo(f"WordPress connected ({data.get('mode')}): {target}{suffix}")
        if data.get("warning"):
            typer.echo(f"Note: {data['warning']}")


@wordpress_app.command("status")
def wordpress_status(
    ctx: typer.Context,
    check: bool = typer.Option(
        False, "--check", help="Test the saved sign-in and whether it can publish live."
    ),
) -> None:
    """Show WordPress connection status."""
    if check:
        result = _guard(
            lambda: (
                client.ensure_daemon(),
                client.request("GET", "/api/v1/wordpress/check?refresh=true", timeout=90.0),
            )[1]
        )
        ready = bool(result.get("ok")) and not result.get("problem")
        if _json(ctx):
            typer.echo(json.dumps(result, indent=2))
        elif ready:
            typer.echo(
                f"WordPress ready to publish at {result.get('url') or '-'}"
                f" as {result.get('username') or '-'}."
            )
        else:
            typer.echo(f"WordPress not ready: {result.get('problem') or 'unknown problem'}")
        if not ready:
            raise typer.Exit(code=1)
        return
    data = _guard(
        lambda: (client.ensure_daemon(), client.request("GET", "/api/v1/wordpress/status"))[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        lines = [
            f"connected  {'yes' if data.get('connected') else 'no'}",
            f"mode       {data.get('mode') or 'rest'}",
            f"url        {data.get('url') or '-'}",
        ]
        if data.get("mode") == "cli":
            lines.append(f"wp_cli     {data.get('wp_cli') or '-'}")
            if data.get("path"):
                lines.append(f"path       {data['path']}")
            if data.get("ssh"):
                lines.append(f"ssh        {data['ssh']}")
        else:
            lines.append(f"username   {data.get('username') or '-'}")
        typer.echo("\n".join(lines))


@wordpress_app.command("disconnect")
def wordpress_disconnect(ctx: typer.Context) -> None:
    """Remove the WordPress connection."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("DELETE", "/api/v1/wordpress/connect"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo("WordPress disconnected.")


@tts_app.command("voices")
def tts_voices(
    ctx: typer.Context,
    provider: str | None = typer.Option(None, "--provider", help="elevenlabs or fish."),
) -> None:
    """List available voice ids from the connected TTS provider."""
    query = f"?provider={provider}" if provider else ""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("GET", f"/api/v1/connectors/tts/voices{query}"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    if not data.get("connected"):
        typer.echo(data.get("error") or "No TTS provider connected.", err=True)
        raise typer.Exit(code=1)
    voices = data.get("voices") or []
    if not voices:
        typer.echo(data.get("error") or "No voices available from the connected provider.")
        return
    typer.echo(f"Provider: {data.get('provider')}")
    for item in voices:
        name = f"  ({item['name']})" if item.get("name") else ""
        typer.echo(f"  {item['id']}{name}")


@app.command()
def publish(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    target: str = typer.Option("wordpress", "--target", help="wordpress or manual."),
    mode: str = typer.Option("draft", "--mode", help="draft, publish, schedule or manual."),
    url: str | None = typer.Option(None, "--url", help="Published URL for manual marking."),
    at: str | None = typer.Option(
        None,
        "--at",
        help=(
            "Schedule the post: WordPress publishes it at this time (ISO 8601, e.g. "
            "2026-12-24T09:00+01:00; local time if no zone). Implies --mode schedule."
        ),
    ),
    include_audio: bool | None = typer.Option(
        None,
        "--include-audio/--no-audio",
        help=(
            "Attach ready narration audio as a WordPress audio block. Default: on, unless "
            "--include-video puts a video on top that already carries the voice-over."
        ),
    ),
    include_video: bool = typer.Option(
        False,
        "--include-video",
        help="Also attach the finished video as a WordPress video block on top.",
    ),
    post_format: str | None = typer.Option(
        None,
        "--format",
        help=(
            "What goes on top of the post: video (the voiced video), audio (the narration "
            "player) or text (the article alone). Overrides --include-audio/--include-video "
            "and is remembered; omitted, the run's saved format applies."
        ),
    ),
) -> None:
    """Publish an article to WordPress or mark it published manually."""
    if post_format is not None and post_format not in ("video", "audio", "text"):
        typer.echo("--format must be video, audio or text", err=True)
        raise typer.Exit(code=2)
    publish_at: str | None = None
    if at:
        from datetime import datetime as _dt

        try:
            when = _dt.fromisoformat(at)
        except ValueError:
            typer.echo("--at must be a date and time like 2026-12-24T09:00", err=True)
            raise typer.Exit(code=2) from None
        if when.tzinfo is None:
            when = when.astimezone()  # the editor's local time
        publish_at = when.isoformat()
        mode = "schedule"
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request(
                "POST",
                f"/api/v1/runs/{run_id}/publish",
                json_body={
                    "target": target,
                    "mode": mode,
                    "url": url,
                    "include_audio": include_audio,
                    "include_video": include_video,
                    "publish_at": publish_at,
                    "post_format": post_format,
                },
                timeout=300.0,
            ),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Publication {data.get('status')}: {data.get('url') or '-'}")
        if data.get("status") == "scheduled" and data.get("published_at"):
            typer.echo(f"  WordPress publishes it at {data['published_at']}.")
        if data.get("post_format"):
            typer.echo(f"  Post format: {data['post_format']}.")
        if data.get("video_note"):
            typer.echo(f"  {data['video_note']}")
        if data.get("figures_attached"):
            typer.echo(f"  {data['figures_attached']} figure(s) uploaded with the post.")
        if data.get("featured_figure"):
            typer.echo(f"  {data['featured_figure']} is the post's featured image.")
        elif data.get("featured_video_still"):
            typer.echo("  A still from the video is the post's featured image.")
        if data.get("video_poster"):
            typer.echo("  A still from the video shows on the player before it plays.")
        if data.get("figure_note"):
            typer.echo(f"  {data['figure_note']}")
    if data.get("status") == "failed":
        if not _json(ctx):
            typer.echo(data.get("error") or "Publishing failed.", err=True)
        raise typer.Exit(code=1)


@app.command("metrics-refresh")
def metrics_refresh(ctx: typer.Context) -> None:
    """Pull WordPress stats for every live post and feed changes into learning."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request(
                "POST",
                "/api/v1/metrics/refresh",
                timeout=300.0,
                timeout_error=(
                    "Refresh is still running on the daemon; run `bloggy digest` shortly "
                    "to see the results."
                ),
            ),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    if not data.get("posts"):
        typer.echo("No live WordPress posts to refresh.")
        return
    typer.echo(
        f"Refreshed {data['refreshed']}/{data['posts']} posts; "
        f"{data['learned']} new learning signal(s); {data['failed']} failed."
    )
    for row in data.get("results", []):
        if row["ok"]:
            learned = (
                "learned" if row.get("learning_recorded") else row.get("learning_skipped") or ""
            )
            typer.echo(
                f"  #{row['run_id']} {row['views']} views, {row['clicks']} clicks"
                f"{f' ({learned})' if learned else ''}  {row['topic'][:60]}"
            )
        else:
            typer.echo(f"  #{row['run_id']} failed: {row['error']}")


@app.command()
def metrics(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
    views: int | None = typer.Option(None, "--views"),
    clicks: int | None = typer.Option(None, "--clicks"),
    impressions: int | None = typer.Option(None, "--impressions"),
    avg_position: float | None = typer.Option(None, "--avg-position"),
    refresh: bool = typer.Option(False, "--refresh", help="Fetch from WordPress if available."),
) -> None:
    """Show or record performance metrics for a run."""
    def run() -> dict[str, Any]:
        client.ensure_daemon()
        supplied = any(value is not None for value in (views, clicks, impressions, avg_position))
        if refresh or supplied:
            latest: dict[str, Any] = {}
            if supplied and not refresh:
                current = client.request("GET", f"/api/v1/runs/{run_id}/metrics")
                latest = current.get("latest") or {}
            return client.request(
                "POST",
                f"/api/v1/runs/{run_id}/metrics",
                json_body={
                    "views": views if views is not None else int(latest.get("views") or 0),
                    "clicks": clicks if clicks is not None else int(latest.get("clicks") or 0),
                    "impressions": (
                        impressions
                        if impressions is not None
                        else int(latest.get("impressions") or 0)
                    ),
                    "avg_position": (
                        avg_position if avg_position is not None else latest.get("avg_position")
                    ),
                    "refresh": refresh,
                },
            )
        return client.request("GET", f"/api/v1/runs/{run_id}/metrics")

    data = _guard(run)
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        latest = data.get("latest") if "latest" in data else data
        if not latest:
            typer.echo("No metrics yet.")
        else:
            typer.echo(
                f"views {latest.get('views', 0)} clicks {latest.get('clicks', 0)} "
                f"impressions {latest.get('impressions', 0)} ctr {latest.get('ctr') or 0}"
            )


@proposals_app.command("list")
def proposals_list(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """List edit proposals for a run."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("GET", f"/api/v1/runs/{run_id}/proposals"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    for item in data.get("proposals", []):
        typer.echo(f"#{item['id']} [{item['status']}] {item['headline']}")


@proposals_app.command("show")
def proposals_show(ctx: typer.Context, proposal_id: int = typer.Argument(...)) -> None:
    """Show one edit proposal."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("GET", f"/api/v1/proposals/{proposal_id}"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    typer.echo(f"#{data['id']} [{data['status']}] {data['headline']}")
    typer.echo(f"Why: {data['rationale']}")
    typer.echo(f"Evidence: {data['evidence']}")


@proposals_app.command("generate")
def proposals_generate(
    ctx: typer.Context,
    run_id: int = typer.Argument(..., help="Run id."),
) -> None:
    """Ask the managing editor to propose edits from performance."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("POST", f"/api/v1/runs/{run_id}/proposals", timeout=300.0),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(data.get("summary") or f"{len(data.get('proposals', []))} proposals")


@proposals_app.command("apply")
def proposals_apply(ctx: typer.Context, proposal_id: int = typer.Argument(...)) -> None:
    """Apply a proposal as a new article version."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("POST", f"/api/v1/proposals/{proposal_id}/apply"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Applied proposal #{data['id']} as version {data.get('applied_version')}.")


@proposals_app.command("dismiss")
def proposals_dismiss(ctx: typer.Context, proposal_id: int = typer.Argument(...)) -> None:
    """Dismiss a proposal."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("POST", f"/api/v1/proposals/{proposal_id}/dismiss"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Dismissed proposal #{data['id']}.")


@app.command()
def digest(ctx: typer.Context) -> None:
    """Show the performance digest and pending proposals."""
    data = _guard(
        lambda: (client.ensure_daemon(), client.request("GET", "/api/v1/digest"))[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
        return
    totals = data.get("totals", {})
    typer.echo(
        f"{totals.get('articles', 0)} articles, {totals.get('views', 0)} views, "
        f"{totals.get('clicks', 0)} clicks"
    )
    for row in data.get("top", []):
        typer.echo(f"  #{row['run_id']} {row['views']} views  {row['title'] or row['topic']}")
    learning = data.get("learning") or {}
    by_category = learning.get("by_category") or []
    if by_category:
        typer.echo("Recent learning signals by category:")
        for cat in by_category[:8]:
            typer.echo(
                f"  {cat['label']} x{cat['count']} (avg weight {cat['avg_weight']:.2f})"
            )
    for signal in (learning.get("recent") or [])[:6]:
        labels = ", ".join(signal.get("category_labels") or [])
        note = signal.get("comment") or signal.get("quote") or signal.get("topic") or ""
        typer.echo(
            f"  #{signal['run_id']} [{signal.get('stage')} {signal.get('verdict')}] "
            f"weight {float(signal.get('weight') or 0):.2f}"
            f"{f' [{labels}]' if labels else ''} {note[:90]}"
        )
    fragments = learning.get("fragments") or []
    if fragments:
        last = learning.get("last_commit") or {}
        total = learning.get("fragment_count") or len(fragments)
        header = f"Learned instructions ({total} active"
        if last.get("message"):
            header += f"; last change: {last['message']}"
        typer.echo(header + "):")
        for fragment in fragments[:8]:
            scope = fragment["scope_type"] + (
                f":{fragment['scope_value']}" if fragment.get("scope_value") else ""
            )
            typer.echo(f"  [{scope}] {fragment['agent_role']}: {fragment['text']}")


@telegram_app.command("link")
def telegram_link(ctx: typer.Context) -> None:
    """Generate a pairing code for the Telegram bot."""
    data = _guard(
        lambda: (client.ensure_daemon(), client.request("POST", "/api/v1/telegram/link"))[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        bot = f" to @{data['bot']}" if data.get("bot") else ""
        typer.echo(f"Send /start {data['code']}{bot} within 10 minutes.")


@telegram_app.command("status")
def telegram_status(ctx: typer.Context) -> None:
    """Show Telegram pairing status."""
    data = _guard(
        lambda: (client.ensure_daemon(), client.request("GET", "/api/v1/telegram/status"))[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"token {'configured' if data.get('token_configured') else 'missing'}")
        for link in data.get("linked", []):
            typer.echo(f"  chat {link['chat_id']} {link.get('username') or ''}")


@telegram_app.command("unlink")
def telegram_unlink(ctx: typer.Context) -> None:
    """Unlink all Telegram chats."""
    data = _guard(
        lambda: (
            client.ensure_daemon(),
            client.request("DELETE", "/api/v1/telegram/unlink"),
        )[1]
    )
    if _json(ctx):
        typer.echo(json.dumps(data, indent=2))
    else:
        typer.echo(f"Unlinked {data.get('unlinked', 0)} chat(s).")


if __name__ == "__main__":
    app()
