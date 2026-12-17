from __future__ import annotations

from pathlib import Path

import bloggy.core.secrets as secrets
from bloggy.core.secrets import get_dotenv_key, get_key


def test_dotenv_key_is_found(home: Path, monkeypatch, tmp_path: Path) -> None:
    workdir = tmp_path / "work"
    workdir.mkdir()
    (workdir / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-from-dotenv\n")
    monkeypatch.chdir(workdir)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    found = get_dotenv_key("anthropic")
    assert found is not None
    assert found[0] == "sk-ant-from-dotenv"
    assert found[1] == workdir / ".env"


def test_runtime_key_falls_back_to_dotenv(home: Path, monkeypatch, tmp_path: Path) -> None:
    workdir = tmp_path / "work2"
    workdir.mkdir()
    (workdir / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-runtime\n")
    monkeypatch.chdir(workdir)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # The developer's real keychain must not leak into this test.
    monkeypatch.setattr(secrets, "get_stored_key", lambda provider: None)

    assert get_key("anthropic") == "sk-ant-runtime"


def test_write_dotenv_key_updates_file(home: Path, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    env = work / ".env"
    env.write_text("ANTHROPIC_API_KEY=keep-me\n")
    path = secrets.write_dotenv_key("ELEVENLABS_API_KEY", "xi-test", work)
    text = path.read_text()
    assert "ANTHROPIC_API_KEY=keep-me" in text
    assert "ELEVENLABS_API_KEY=xi-test" in text
    assert path.stat().st_mode & 0o777 == 0o600


def test_openrouter_dotenv_key_is_found(home: Path, monkeypatch, tmp_path: Path) -> None:
    workdir = tmp_path / "work-openrouter"
    workdir.mkdir()
    (workdir / ".env").write_text("OPENROUTER_API_KEY=sk-or-from-dotenv\n")
    monkeypatch.chdir(workdir)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    found = get_dotenv_key("openrouter")
    assert found is not None
    assert found[0] == "sk-or-from-dotenv"
    assert found[1] == workdir / ".env"
