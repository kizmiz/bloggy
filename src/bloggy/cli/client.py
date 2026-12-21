"""Thin HTTP client and daemon autostart for CLI commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import Any

import httpx

from bloggy.core.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    load_config,
    log_path,
    read_runtime,
)
from bloggy.core.security import ensure_token


class DaemonUnavailable(RuntimeError):
    pass


class ApiError(RuntimeError):
    pass


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code == 401:
        raise DaemonUnavailable("The daemon rejected this token. Try `bloggy doctor`.")
    if response.status_code >= 400:
        detail = response.text[:300]
        try:
            body = response.json()
            if isinstance(body, dict) and body.get("detail"):
                detail = str(body["detail"])
        except ValueError:
            pass
        raise ApiError(detail)


def base_url() -> str:
    runtime = read_runtime()
    host = runtime.host if runtime else None
    port = runtime.port if runtime else None
    if host is None or port is None:
        config = load_config()
        host = host or config.host or DEFAULT_HOST
        port = port or config.port or DEFAULT_PORT
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{port}"


def health(timeout: float = 0.5) -> dict[str, Any] | None:
    try:
        response = httpx.get(f"{base_url()}/health", timeout=timeout)
        if response.status_code == 200:
            return response.json()
    except httpx.HTTPError:
        return None
    return None


def ensure_daemon(start_timeout: float = 20.0) -> None:
    if health() is not None:
        return

    ensure_token()
    log = log_path().open("ab")
    env = os.environ.copy()
    process = subprocess.Popen(
        [sys.executable, "-m", "bloggy.daemon"],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    log.close()

    deadline = time.time() + start_timeout
    while time.time() < deadline:
        if health() is not None:
            return
        if process.poll() is not None:
            if process.returncode == 0:
                # Another client won the daemon lock and is starting it; keep waiting.
                time.sleep(0.25)
                continue
            tail = ""
            try:
                tail = log_path().read_text()[-1200:]
            except OSError:
                pass
            raise DaemonUnavailable(f"Daemon exited while starting.\n{tail}")
        time.sleep(0.25)

    raise DaemonUnavailable("Daemon did not become healthy in time. See ~/.bloggy/daemon.log")


def daemon_running() -> bool:
    """Whether a daemon holds the single-instance lock, whatever the runtime file says."""
    import fcntl

    from bloggy.core.config import daemon_lock_path

    path = daemon_lock_path()
    if not path.exists():
        return False
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(handle, fcntl.LOCK_UN)
    return False


def stop_daemon(timeout: float = 10.0) -> str:
    """Stop the local daemon: "stopped", "killed" or "not running".

    The lock decides whether a daemon is running, so a stale runtime file never makes us
    signal a process that happens to reuse the recorded pid. SIGTERM lets uvicorn finish
    in-flight requests; SIGKILL follows only if it does not exit in time.
    """
    import signal

    from bloggy.core.config import clear_runtime, read_runtime

    runtime = read_runtime()
    if not daemon_running():
        if runtime is not None:
            clear_runtime()
        return "not running"
    if runtime is None:
        raise DaemonUnavailable(
            "A Bloggy daemon is running but left no runtime file, so its process is unknown. "
            "Stop it from the terminal it runs in."
        )
    try:
        os.kill(runtime.pid, signal.SIGTERM)
    except ProcessLookupError:
        clear_runtime()
        return "not running"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not daemon_running():
            # uvicorn re-raises SIGTERM after its graceful shutdown, so the daemon exits
            # before its own cleanup runs; the lock says it is gone, so clear its file here.
            clear_runtime()
            return "stopped"
        time.sleep(0.2)
    try:
        os.kill(runtime.pid, signal.SIGKILL)
    except ProcessLookupError:
        return "stopped"
    deadline = time.time() + 5
    while time.time() < deadline and daemon_running():
        time.sleep(0.1)
    clear_runtime()
    return "killed"


def request(
    method: str,
    path: str,
    *,
    json_body: dict | None = None,
    timeout: float = 30.0,
    timeout_error: str | None = None,
) -> Any:
    token = ensure_token()
    try:
        response = httpx.request(
            method,
            f"{base_url()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            json=json_body,
            timeout=timeout,
        )
    except httpx.ReadTimeout as exc:
        raise ApiError(
            timeout_error
            or "The daemon is still working; check `bloggy show <id>` in a moment."
        ) from exc
    except httpx.HTTPError as exc:
        raise DaemonUnavailable(f"Cannot reach the Bloggy daemon: {exc}") from exc

    _raise_for_status(response)
    return response.json()


def request_text(method: str, path: str, *, timeout: float = 30.0) -> str:
    token = ensure_token()
    try:
        response = httpx.request(
            method,
            f"{base_url()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
    except httpx.ReadTimeout as exc:
        raise ApiError(
            "The daemon is still working; check `bloggy show <id>` in a moment."
        ) from exc
    except httpx.HTTPError as exc:
        raise DaemonUnavailable(f"Cannot reach the Bloggy daemon: {exc}") from exc

    _raise_for_status(response)
    return response.text


def request_bytes(method: str, path: str, *, timeout: float = 120.0) -> bytes:
    token = ensure_token()
    try:
        response = httpx.request(
            method,
            f"{base_url()}{path}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )
    except httpx.ReadTimeout as exc:
        raise ApiError(
            "The daemon is still working; check `bloggy show <id>` in a moment."
        ) from exc
    except httpx.HTTPError as exc:
        raise DaemonUnavailable(f"Cannot reach the Bloggy daemon: {exc}") from exc

    _raise_for_status(response)
    return response.content


def stream_events(after: int = 0) -> Iterator[dict[str, Any]]:
    token = ensure_token()
    url = f"{base_url()}/api/v1/events"
    headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    with httpx.stream(
        "GET", url, headers=headers, params={"after": after}, timeout=None
    ) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue
            yield json.loads(line[6:])
