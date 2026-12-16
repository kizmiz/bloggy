from __future__ import annotations

from pathlib import Path

from bloggy.core import telemetry


def test_telemetry_is_off_without_token(home: Path, monkeypatch) -> None:
    monkeypatch.setattr(telemetry, "get_token", lambda: None)
    assert telemetry.setup_telemetry() is False
    assert telemetry.is_configured() is False
    assert telemetry.instrument_fastapi(object()) is False
    with telemetry.span("noop", run_id=1) as current:
        assert current is None


def test_telemetry_configures_logfire_and_instruments(home: Path, monkeypatch) -> None:
    import logfire
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    calls: dict = {}
    monkeypatch.setattr(telemetry, "get_token", lambda: "lf-test-token")
    monkeypatch.setattr(logfire, "configure", lambda **kwargs: calls.update(kwargs))
    monkeypatch.setattr(
        logfire, "instrument_pydantic_ai", lambda **kwargs: calls.update(instrumented=True)
    )
    monkeypatch.setattr(
        FastAPIInstrumentor,
        "instrument_app",
        classmethod(lambda cls, app, **kwargs: calls.update(fastapi=kwargs)),
    )

    assert telemetry.setup_telemetry() is True
    assert telemetry.is_configured() is True
    assert calls["token"] == "lf-test-token"
    assert calls["service_name"] == "bloggy"
    assert calls["send_to_logfire"] is True
    assert calls["inspect_arguments"] is False
    assert calls["scrubbing"].extra_patterns == telemetry.SECRET_PATTERNS
    assert calls["instrumented"] is True

    assert telemetry.instrument_fastapi(object()) is True
    assert calls["fastapi"]["excluded_urls"] == "/health$,/api/v1/events"
