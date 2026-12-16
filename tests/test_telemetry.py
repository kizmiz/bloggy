from __future__ import annotations

from pathlib import Path

from bloggy.agents.settings import anthropic_model_settings
from bloggy.core import telemetry


def test_telemetry_is_off_without_token(home: Path, monkeypatch) -> None:
    monkeypatch.setattr(telemetry, "get_token", lambda: None)
    assert telemetry.setup_telemetry() is False
    assert telemetry.is_configured() is False
    with telemetry.span("noop", run_id=1) as current:
        assert current is None


def test_telemetry_configures_logfire_for_agents_only(home: Path, monkeypatch) -> None:
    import logfire

    calls: dict = {}
    monkeypatch.setattr(telemetry, "get_token", lambda: "lf-test-token")
    monkeypatch.setattr(logfire, "configure", lambda **kwargs: calls.update(kwargs))
    monkeypatch.setattr(
        logfire, "instrument_pydantic_ai", lambda **kwargs: calls.update(instrumented=True)
    )

    assert telemetry.setup_telemetry() is True
    assert telemetry.is_configured() is True
    assert calls["token"] == "lf-test-token"
    assert calls["service_name"] == "bloggy"
    assert calls["send_to_logfire"] is True
    assert calls["inspect_arguments"] is False
    assert calls["scrubbing"].extra_patterns == telemetry.SECRET_PATTERNS
    assert calls["instrumented"] is True
    # Only Pydantic AI agent runs are traced; HTTP request instrumentation is not installed.
    assert "fastapi" not in calls
    assert not hasattr(telemetry, "instrument_fastapi")


def test_anthropic_cache_settings_cache_stable_prefix() -> None:
    settings = anthropic_model_settings()
    assert settings["anthropic_cache_instructions"] == "5m"
    assert settings["anthropic_cache_tool_definitions"] == "5m"
    assert settings["anthropic_cache_messages"] is False


def test_daemon_emits_no_http_spans(home: Path, monkeypatch) -> None:
    import logfire
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    original = logfire.configure

    def configure(**kwargs):
        kwargs["send_to_logfire"] = False
        kwargs["token"] = None
        kwargs["additional_span_processors"] = [SimpleSpanProcessor(exporter)]
        return original(**kwargs)

    monkeypatch.setattr(logfire, "configure", configure)
    monkeypatch.setattr(telemetry, "get_token", lambda: "lf-test")
    from bloggy.api.app import create_app
    from bloggy.core.security import ensure_token

    app = create_app()
    with TestClient(app) as client:
        client.get("/health")
        client.get("/api/v1/runs", headers={"Authorization": f"Bearer {ensure_token()}"})
    names = {span.name for span in exporter.get_finished_spans()}
    assert not any(name.startswith(("GET ", "POST ", "fastapi.")) for name in names), names
