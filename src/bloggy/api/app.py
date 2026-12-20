"""Application factory for the local daemon."""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from bloggy.api.routes import API_VERSION, router
from bloggy.core.config import load_config
from bloggy.core.db import init_engine
from bloggy.core.migrate import PROJECT_ROOT, upgrade
from bloggy.core.security import ensure_token
from bloggy.core.telemetry import setup_telemetry
from bloggy.services.audio import AudioService
from bloggy.services.figures import FigureService
from bloggy.services.performance import PerformanceService
from bloggy.services.research import ResearchService
from bloggy.services.telegram import TelegramService
from bloggy.services.video import VideoService


def _web_dist() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "_web_dist"
    return packaged if packaged.exists() else PROJECT_ROOT / "web" / "dist"


WEB_DIST = _web_dist()

PLACEHOLDER = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Bloggy</title>
<style>
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    background: #e9e7e1; color: #161a1d;
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  }
  main { width: min(640px, 90vw); padding: 48px 0; }
  .status { display: flex; gap: 10px; align-items: center; font-size: 13px;
    letter-spacing: .02em; color: #4a5257; }
  .dot { width: 9px; height: 9px; border-radius: 50%; background: #b3261e; }
  .dot.live { background: #1f7a5c; }
  h1 { font: 600 clamp(38px, 7vw, 64px)/1.02 Charter, "Iowan Old Style", Georgia, serif;
    letter-spacing: -.02em; margin: 28px 0 12px; }
  p { max-width: 52ch; color: #3d4549; }
  code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px;
    background: #dedbd3; padding: 2px 6px; border-radius: 3px; }
  footer { margin-top: 40px; font-size: 13px; color: #6b7377; }
</style>
</head>
<body>
<main>
  <div class="status">
    <span class="dot" id="dot"></span><span id="state">connecting to daemon</span>
  </div>
  <h1>What do we need to work on?</h1>
  <p>The daemon is running, but the web shell has not been built yet. Run
     <code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code>, then reload.</p>
  <footer>Bloggy <span id="version">__VERSION__</span> · local-first</footer>
</main>
<script>
  fetch("/health").then(r => r.json()).then(h => {
    document.getElementById("dot").className = "dot live";
    document.getElementById("state").textContent = "daemon live · " + h.database;
    document.getElementById("version").textContent = h.version;
  }).catch(() => {
    document.getElementById("state").textContent = "daemon unreachable";
  });
</script>
</body>
</html>
"""


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _host_name(value: str) -> str:
    host = (value or "").strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host
    return host.split(":", 1)[0]


def _with_token_cookie(request: Request, response: Response) -> Response:
    """Hand the browser session cookie only to loopback clients (or in-process tests)."""
    client_host = request.client.host if request.client else ""
    host_header = _host_name(request.headers.get("host", ""))
    local_client = client_host in (_LOOPBACK_HOSTS | {"testclient"})
    local_host = host_header in (_LOOPBACK_HOSTS | {"testserver"})
    if local_client and local_host:
        response.set_cookie(
            "bloggy_token",
            ensure_token(),
            httponly=True,
            samesite="lax",
            path="/",
        )
    return response


def register_web(app: FastAPI) -> None:
    index = WEB_DIST / "index.html"
    if index.exists():
        assets = WEB_DIST / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str, request: Request) -> Response:
            if path == "api" or path.startswith("api/"):
                return JSONResponse(
                    status_code=404,
                    content={
                        "detail": (
                            f"API endpoint '/{path}' not found. "
                            "Restart the Bloggy daemon if you recently updated Bloggy."
                        )
                    },
                )
            candidate = (WEB_DIST / path).resolve()
            if path and candidate.is_file() and WEB_DIST.resolve() in candidate.parents:
                return _with_token_cookie(request, FileResponse(candidate))
            return _with_token_cookie(request, FileResponse(index))

    else:

        @app.get("/", include_in_schema=False)
        def placeholder(request: Request) -> Response:
            html = PLACEHOLDER.replace("__VERSION__", API_VERSION)
            return _with_token_cookie(request, HTMLResponse(html))


def create_app() -> FastAPI:
    config = load_config()
    database_url = config.resolved_database_url()
    upgrade(database_url)
    init_engine(database_url)
    ensure_token()

    # FastAPI >= 0.168 emits OpenTelemetry request spans natively once a global tracer
    # provider exists (Logfire sets one). Only agent runs should be traced, so turn the
    # native HTTP/operation spans, metrics and logs off.
    app = FastAPI(
        title="Bloggy",
        version=API_VERSION,
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    allowed_hosts = {"127.0.0.1", "localhost", "::1"}
    bound_values = [config.host, os.environ.get("BLOGGY_BOUND_HOST")]
    wildcard_bind = False
    for host_value in bound_values:
        if host_value in ("0.0.0.0", "::"):
            wildcard_bind = True
        elif host_value:
            allowed_hosts.add(host_value.lower())

    def _host_allowed(host: str, request: Request) -> bool:
        if host in allowed_hosts:
            return True
        client_host = request.client.host if request.client else ""
        if host == "testserver" and client_host == "testclient":
            return True
        if wildcard_bind:
            try:
                ipaddress.ip_address(host)
                return True
            except ValueError:
                return False
        return False

    @app.middleware("http")
    async def _check_host_origin(request: Request, call_next):  # type: ignore[no-untyped-def]
        host = _host_name(request.headers.get("host", ""))
        if not _host_allowed(host, request):
            return JSONResponse(
                status_code=400, content={"detail": "Invalid Host header"}
            )
        origin = request.headers.get("origin")
        if origin and origin != "null":
            origin_host = (urlparse(origin).hostname or "").lower()
            if not _host_allowed(origin_host, request):
                return JSONResponse(
                    status_code=403, content={"detail": "Invalid Origin header"}
                )
        return await call_next(request)

    setup_telemetry()
    service = ResearchService()
    app.state.research_service = service
    service.resume_incomplete()
    video_service = VideoService()
    app.state.video_service = video_service
    video_service.recover_incomplete()
    video_service.backfill_legacy_audio()
    audio_service = AudioService()
    app.state.audio_service = audio_service
    audio_service.recover_incomplete()
    figure_service = FigureService()
    app.state.figure_service = figure_service
    # The drafter's figure requests are made as soon as a draft is saved.
    service.on_article_ready = figure_service.on_article_ready
    figure_service.recover_incomplete()
    performance_service = PerformanceService()
    app.state.performance_service = performance_service
    if not os.environ.get("BLOGGY_DISABLE_SCHEDULER"):
        # Views from live posts feed the learning loop without anyone clicking Refresh.
        performance_service.start_metrics_scheduler()
    telegram_service = TelegramService(
        research=service,
        video=video_service,
        audio=audio_service,
    )
    app.state.telegram_service = telegram_service
    if not os.environ.get("BLOGGY_DISABLE_TELEGRAM"):
        try:
            telegram_service.start_worker()
        except Exception:  # noqa: BLE001 - optional integration must not block startup
            pass
    app.include_router(router)
    register_web(app)
    return app
