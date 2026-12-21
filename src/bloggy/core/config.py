"""Configuration, paths and runtime state for Bloggy."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

APP_NAME = "bloggy"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7373


def bloggy_home() -> Path:
    """Root for all local state. Overridable for tests and alternate installs."""
    raw = os.environ.get("BLOGGY_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".bloggy"


def ensure_home() -> Path:
    home = bloggy_home()
    home.mkdir(parents=True, exist_ok=True)
    try:
        home.chmod(0o700)
    except OSError:
        pass
    return home


def config_path() -> Path:
    return bloggy_home() / "config.json"


def runtime_path() -> Path:
    return bloggy_home() / "runtime.json"


def token_path() -> Path:
    return bloggy_home() / "token"


def daemon_lock_path() -> Path:
    return bloggy_home() / "daemon.lock"


def log_path() -> Path:
    return bloggy_home() / "daemon.log"


def database_path() -> Path:
    return bloggy_home() / "bloggy.db"


def assets_path() -> Path:
    return bloggy_home() / "assets"


class Defaults(BaseModel):
    max_parallel_research: int = 1
    auto_refine: bool = True
    cost_cap_usd: float = 2.0
    # Most SEO reviews per draft; each send-back before the last one is redrafted.
    seo_rounds: int = 3
    video_quality: str = "1080p30"
    video_timeout_s: int = 1800
    # Figures the drafter asks for are made right after the draft is ready.
    auto_figures: bool = True
    max_figures: int = 3
    # Live WordPress posts have their stats pulled this often, so views feed the learning
    # loop without anyone clicking Refresh. 0 turns it off.
    metrics_refresh_hours: float = 12.0


class Config(BaseModel):
    version: int = 1
    provider: str = "anthropic"
    model: str = "claude-sonnet-5-5"
    search_provider: str = "claude"
    decision_model: str = "liquid/d1.3"
    # OpenRouter image model the drafter's "image" figures are generated with.
    image_model: str = "meta/muse-image-2"
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    database_url: str | None = None
    asset_bucket: str | None = None
    asset_region: str | None = None
    render_python: str | None = None
    tts_provider: str | None = None
    tts_voice: str | None = None
    voice_consent: bool = False
    wordpress_url: str | None = None
    wordpress_username: str | None = None
    wordpress_mode: str = "rest"
    wordpress_path: str | None = None
    wordpress_ssh: str | None = None
    wp_cli_path: str | None = None
    telegram_bot_username: str | None = None
    defaults: Defaults = Field(default_factory=Defaults)

    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        return f"sqlite+pysqlite:///{database_path()}"


def load_config() -> Config:
    path = config_path()
    if not path.exists():
        return Config()
    data = json.loads(path.read_text())
    return Config.model_validate(data)


def save_config(config: Config) -> None:
    ensure_home()
    path = config_path()
    path.write_text(json.dumps(config.model_dump(mode="json"), indent=2) + "\n")
    path.chmod(0o600)


class Runtime(BaseModel):
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    pid: int
    started_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds")
    )


def write_runtime(runtime: Runtime) -> None:
    path = runtime_path()
    path.write_text(runtime.model_dump_json(indent=2) + "\n")
    path.chmod(0o600)


def read_runtime() -> Runtime | None:
    path = runtime_path()
    if not path.exists():
        return None
    try:
        return Runtime.model_validate_json(path.read_text())
    except (ValueError, OSError):
        return None


def clear_runtime() -> None:
    try:
        runtime_path().unlink()
    except FileNotFoundError:
        pass


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError, OSError):
        return None
