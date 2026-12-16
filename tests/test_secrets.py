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
