"""Optional Logfire tracing for agents, HTTP requests and background jobs.

Tracing is off unless a Logfire token is configured (env, keychain, Bloggy
secrets or `.env`). Without a token nothing is imported or sent.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from bloggy import __version__
from bloggy.core.secrets import get_key

_configured = False

SECRET_PATTERNS = (
    r"sk-ant-[A-Za-z0-9_\-]{10,}",
    r"sk-[A-Za-z0-9_\-]{20,}",
)


def get_token() -> str | None:
    return get_key("logfire")


def is_configured() -> bool:
    return _configured


def setup_telemetry(
    *,
    service_name: str = "bloggy",
    environment: str | None = None,
) -> bool:
    """Configure Logfire and instrument Pydantic AI. Returns True when enabled."""
    global _configured
    if _configured:
        return True
    token = get_token()
    if not token:
        return False

    import logfire

    logfire.configure(
        token=token,
        send_to_logfire=True,
        service_name=service_name,
        service_version=__version__,
        environment=environment or os.environ.get("BLOGGY_ENV", "local"),
        console=False,
        inspect_arguments=False,
        scrubbing=logfire.ScrubbingOptions(extra_patterns=SECRET_PATTERNS),
    )
    logfire.instrument_pydantic_ai()
    _configured = True
    return True


def instrument_fastapi(app: Any) -> bool:
    """Trace HTTP requests, skipping health checks and the long-lived SSE stream.

    Uses the OpenTelemetry ASGI instrumentation directly: Logfire's own FastAPI
    wrapper monkeypatches ``solve_dependencies`` and crashes on FastAPI's
    lifespan dependency pass (request is None) in FastAPI 0.168+.
    """
    if not _configured:
        return False
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(
        app,
        excluded_urls="/health$,/api/v1/events",
    )
    return True


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    """No-op span when tracing is disabled."""
    if not _configured:
        yield None
        return
    import logfire

    with logfire.span(name, **attributes) as current:
        yield current
