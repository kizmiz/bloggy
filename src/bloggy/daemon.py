"""Daemon entry point: single instance, runtime file, uvicorn."""

from __future__ import annotations

import fcntl
import os
import sys
from typing import IO

import uvicorn

from bloggy.core.config import (
    Runtime,
    clear_runtime,
    daemon_lock_path,
    ensure_home,
    load_config,
    write_runtime,
)


def acquire_lock() -> IO[str] | None:
    ensure_home()
    handle = daemon_lock_path().open("w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def serve(host: str | None = None, port: int | None = None, log_level: str = "info") -> int:
    ensure_home()
    config = load_config()
    host = host or config.host
    port = port or config.port

    lock = acquire_lock()
    if lock is None:
        print("Bloggy daemon is already running.", file=sys.stderr)
        return 0

    write_runtime(Runtime(host=host, port=port, pid=os.getpid()))
    os.environ["BLOGGY_BOUND_HOST"] = host
    try:
        uvicorn.run(
            "bloggy.api.app:create_app",
            factory=True,
            host=host,
            port=port,
            log_level=log_level,
            access_log=False,
            timeout_graceful_shutdown=5,
        )
    finally:
        clear_runtime()
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    return 0


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
