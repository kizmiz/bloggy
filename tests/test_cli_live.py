from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class LiveCli:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.port = _free_port()
        self.env = os.environ.copy()
        self.env["BLOGGY_HOME"] = str(home)
        self.env["BLOGGY_IGNORE_DOTENV"] = "1"
        # The CLI and fake daemon run as real subprocesses: keep them off the OS keychain.
        self.env["PYTHON_KEYRING_BACKEND"] = "keyring.backends.fail.Keyring"
        self.env["BLOGGY_DISABLE_TELEGRAM"] = "1"
        self.env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + self.env.get("PYTHONPATH", "")
        self.process: subprocess.Popen | None = None

    def cli(
        self, *args: str, expect: int | None = 0, cwd: Path | None = None
    ) -> subprocess.CompletedProcess:
        result = subprocess.run(
            [sys.executable, "-m", "bloggy.cli.main", *args],
            cwd=cwd or ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if expect is not None:
            assert result.returncode == expect, (
                f"bloggy {' '.join(args)} exited {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        return result

    def json(self, *args: str) -> dict:
        result = self.cli("--json", *args)
        return json.loads(result.stdout)

    def start(self) -> None:
        self.cli(
            "init",
            "--yes",
            "--voice-consent",
            "--no-start",
            "--skip-validation",
            "--provider",
            "anthropic",
            "--model",
            "test-model",
            "--name",
            "Editor",
        )
        self.process = subprocess.Popen(
            [sys.executable, str(ROOT / "tests" / "fake_daemon.py"), str(self.port)],
            cwd=ROOT,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.process.poll() is not None:
                out, err = self.process.communicate()
                raise AssertionError(f"fake daemon exited early:\n{out}\n{err}")
            try:
                health = httpx.get(f"http://127.0.0.1:{self.port}/health", timeout=0.5)
                if health.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        raise AssertionError("fake daemon did not become healthy")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)


@pytest.fixture()
def live(home: Path) -> Iterator[LiveCli]:
    runner = LiveCli(home)
    runner.start()
    try:
        yield runner
    finally:
        runner.stop()


def _wait_status(runner: LiveCli, run_id: int, status: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    detail: dict = {}
    while time.time() < deadline:
        detail = runner.json("show", str(run_id))
        if detail["status"] == status:
            return detail
        time.sleep(0.1)
    raise AssertionError(f"run {run_id} did not reach {status}: {detail}")


def test_live_cli_commands(live: LiveCli, tmp_path: Path) -> None:
    assert live.cli("version").stdout.strip()

    status = live.json("status")
    assert status["health"]["status"] == "ok"
    assert status["config"]["model"] == "test-model"

    live.cli(
        "profile", "set", "--name", "Editor", "--about", "ML systems", "--audience", "builders"
    )
    profile = live.json("profile", "show")
    assert profile["name"] == "Editor"
    assert profile["audience"] == "builders"

    ping = live.json("ping", "live-test")
    assert ping["type"] == "ping"
    events = live.json("events", "--limit", "5")
    assert "events" in events

    # doctor may fail on a missing provider key in an isolated home; JSON still prints.
    doctor = live.cli("--json", "doctor", expect=None)
    assert doctor.returncode in (0, 1)
    assert json.loads(doctor.stdout)["checks"]

    # Research gate flow.
    created = live.json("new", "prompt caching", "--wait")
    run_id = created["id"]
    assert created["status"] == "research_ready"
    source_id = created["sources"][0]["id"]
    live.cli("source", str(run_id), str(source_id), "--accept")
    listed = live.json("list")
    assert any(run["id"] == run_id for run in listed["runs"])
    live.cli("reject", str(run_id), "--reason", "Sources are too old", "--comment", "Prefer 2026")

    # Direct-draft flow exercises article commands, feedback, prompts, export and video.
    drafted = live.json("new", "agent cost", "--direct-draft", "--wait")
    draft_id = drafted["id"]
    detail = _wait_status(live, draft_id, "article_ready")
    assert detail["article"]["blocks"]
    block_id = detail["article"]["blocks"][0]["id"]
    scene_id = detail["article"]["storyboard"]["scenes"][0]["id"]

    live.cli(
        "feedback",
        str(draft_id),
        "--target",
        "section",
        "--target-id",
        block_id,
        "--comment",
        "Name the query in the heading.",
    )
    live.cli(
        "feedback",
        str(draft_id),
        "--target",
        "scene",
        "--target-id",
        scene_id,
        "--comment",
        "Show the equation larger.",
    )
    assert len(live.json("versions", str(draft_id))["versions"]) >= 1

    # The refiner can be asked what it would change before anything is applied.
    preview = live.cli("prompts", "preview", str(draft_id)).stdout
    assert "Open with a direct answer." in preview
    assert "Nothing to change yet." not in preview
    assert live.json("prompts", "list")["fragments"] == []

    live.cli("prompts", "refine", str(draft_id))
    deadline = time.time() + 5
    timeline: dict = {}
    while time.time() < deadline:
        timeline = live.json("prompts", "timeline")
        if len(timeline["commits"]) >= 2:
            break
        time.sleep(0.1)
    assert len(timeline["commits"]) >= 2
    assert live.json("prompts", "list")["fragments"]
    listed = live.cli("prompts", "list").stdout
    assert "Last update" in listed and "Learn from recent decisions (1 added)" in listed
    live.cli("prompts", "diff", "1", "2")
    live.cli("prompts", "tag", "2", "before-tone-change")
    live.cli("prompts", "checkout", "1")

    md_out = tmp_path / "draft.md"
    live.cli("export", str(draft_id), "--out", str(md_out))
    assert md_out.read_text().startswith("---\n")
    bundle_dir = tmp_path / "bundle"
    live.cli("export", str(draft_id), "--bundle", "--out", str(bundle_dir))
    assert (bundle_dir / "article.md").exists()
    assert (bundle_dir / "storyboard.json").exists()
    bundle_zip = tmp_path / "bundle.zip"
    live.cli("export", str(draft_id), "--bundle", "--out", str(bundle_zip))
    assert bundle_zip.read_bytes().startswith(b"PK")

    costs = live.json("costs")
    assert costs["totals"]["cost_usd"] > 0

    live.cli("video", str(draft_id), "--quality", "draft", "--wait")
    video = live.json("show", str(draft_id))["video"]
    assert video["has_preview"] is True
    # The rendered video and its subtitles can be saved locally, like the narration.
    video_out = tmp_path / "video.mp4"
    live.cli(
        "video-download",
        str(draft_id),
        "--quality",
        "preview",
        "--subtitles",
        "--out",
        str(video_out),
    )
    assert video_out.read_bytes()
    assert (tmp_path / "video.srt").read_bytes()
    video_json = live.json(
        "video-download", str(draft_id), "--quality", "preview", "--out", str(tmp_path / "v2.mp4")
    )
    assert video_json["bytes"] > 0 and video_json["path"].endswith(".mp4")

    # Audio narration, training export, publishing, metrics, proposals, digest, Telegram.
    live.cli("audio-script", str(draft_id), "--generate")
    audio = live.json("audio", str(draft_id), "--voice", "v1", "--wait")
    assert audio["status"] == "ready"
    assert live.json("audio-script", str(draft_id))["audio"]["script"]
    audio_out = tmp_path / "narration.mp3"
    live.cli("audio-download", str(draft_id), "--out", str(audio_out))
    assert audio_out.read_bytes()
    audio_json = live.json("audio-download", str(draft_id), "--out", str(tmp_path / "n2.mp3"))
    assert audio_json["bytes"] > 0 and audio_json["path"].endswith(".mp3")
    # Without --out the narration is saved under the article's title.
    from bloggy.services.export import file_stem

    title = live.json("show", str(draft_id))["article"]["title"]
    live.cli("audio-download", str(draft_id), cwd=tmp_path)
    expected = tmp_path / f"{file_stem(title, draft_id)}-narration.mp3"
    assert expected.read_bytes()
    live.cli("wordpress", "status")
    published = live.json(
        "publish", str(draft_id), "--target", "manual", "--mode", "manual",
        "--url", "https://example.com/post",
    )
    assert published["status"] == "published"
    train_out = tmp_path / "training.jsonl"
    live.cli("train", "export", "--format", "jsonl", "--out", str(train_out))
    assert train_out.read_text().strip()
    live.cli("metrics", str(draft_id), "--views", "10", "--clicks", "2", "--impressions", "100")
    generated = live.json("proposals", "generate", str(draft_id))
    proposal_id = generated["proposals"][0]["id"]
    assert live.json("proposals", "list", str(draft_id))["proposals"]
    live.cli("proposals", "show", str(proposal_id))
    live.cli("proposals", "apply", str(proposal_id))
    live.cli("digest")
    link = live.json("telegram", "link")
    assert link["code"]
    live.cli("telegram", "status")

    # Article verdict and soft delete.
    third = live.json("new", "reject topic", "--direct-draft", "--wait")
    third_id = third["id"]
    _wait_status(live, third_id, "article_ready")
    live.cli(
        "article-reject", str(third_id), "--reason", "Lede is slow", "--comment", "Answer first"
    )
    second = live.json("new", "second topic", "--direct-draft", "--wait")
    second_id = second["id"]
    _wait_status(live, second_id, "article_ready")
    live.cli("article-accept", str(second_id))
    live.cli("delete", str(second_id), "--yes")
    assert all(run["id"] != second_id for run in live.json("list")["runs"])


def test_live_mcp_export_tools(
    live: LiveCli, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from bloggy.mcp_server import build_server

    drafted = live.json("new", "agent cost", "--direct-draft", "--wait")
    run_id = drafted["id"]
    _wait_status(live, run_id, "article_ready")

    server = build_server()

    async def call(name: str, args: dict) -> dict:
        result = await server.call_tool(name, args)
        assert result.is_error is not True, result
        return result.structured_content

    # Markdown export: returned inline and written to a file.
    inline = asyncio.run(call("bloggy_export_article", {"run_id": run_id}))
    assert inline["document"].startswith("---\n")
    md_path = tmp_path / "mcp" / "article.md"
    written = asyncio.run(
        call("bloggy_export_article", {"run_id": run_id, "out_path": str(md_path)})
    )
    assert written["bytes"] > 0 and md_path.read_text().startswith("---\n")

    # Narration is included in the bundle: audio track and script travel with the article.
    live.cli("audio-script", str(run_id), "--generate")
    audio = live.json("audio", str(run_id), "--voice", "v1", "--wait")
    assert audio["status"] == "ready"

    # Bundle export: extracted folder and .zip file, both with the full asset set.
    bundle_dir = tmp_path / "mcp-bundle"
    bundle = asyncio.run(
        call("bloggy_export_bundle", {"run_id": run_id, "out_path": str(bundle_dir)})
    )
    assert "article.md" in bundle["files"] and (bundle_dir / "article.md").exists()
    assert "audio/narration.mp3" in bundle["files"]
    assert "audio/script.txt" in bundle["files"]
    zip_path = tmp_path / "mcp-bundle.zip"
    zipped = asyncio.run(
        call("bloggy_export_bundle", {"run_id": run_id, "out_path": str(zip_path)})
    )
    assert zip_path.read_bytes().startswith(b"PK") and zipped["files"] is None

    # Default out_path writes relative to the server's working directory.
    default_dir = tmp_path / "mcp-cwd"
    default_dir.mkdir()
    monkeypatch.chdir(default_dir)
    default_bundle = asyncio.run(call("bloggy_export_bundle", {"run_id": run_id}))
    expected = default_dir / f"bloggy-run-{run_id}-bundle"
    assert Path(default_bundle["path"]).resolve() == expected.resolve()
    assert (expected / "article.md").exists()

    # Agents publish through MCP with the same audio and video options as the CLI.
    published = asyncio.run(
        call(
            "bloggy_publish",
            {
                "run_id": run_id,
                "target": "manual",
                "mode": "manual",
                "url": "https://example.com/mcp-post",
                "include_audio": True,
                "include_video": True,
            },
        )
    )
    assert published["status"] == "published"
    assert published["url"] == "https://example.com/mcp-post"

    # A run without an article errors instead of writing an empty bundle.
    from mcp.server.mcpserver.exceptions import UnexpectedToolError

    with pytest.raises(UnexpectedToolError):
        asyncio.run(server.call_tool("bloggy_export_bundle", {"run_id": 999999}))


def test_live_wordpress_connect_json_never_prompts(live: LiveCli) -> None:
    # Agents pipe stdin and use --json: they must get the approval URL, not a prompt hang.
    # `.invalid` never resolves, so no real site is contacted; the fallback URL is used.
    result = live.cli("--json", "wordpress", "connect", "--url", "https://bloggy-test.invalid",
                      "--no-browser", expect=1)
    payload = json.loads(result.stdout)
    assert payload["needs"] == "app_password"
    assert payload["authorize_url"].startswith("https://bloggy-test.invalid/wp-admin/")


def test_live_prompts_add_edit_retire(live: LiveCli) -> None:
    added = live.json("prompts", "add", "Open with a worked example.", "--role", "drafter")
    fragment = added["fragments"][-1]
    assert fragment["by_editor"] is True and fragment["agent_role"] == "drafter"
    assert added["commit"]["message"] == "Editor added an instruction for the drafter"

    edited = live.json("prompts", "edit", str(fragment["id"]), "Lead with a worked example.")
    assert edited["fragments"][-1]["text"] == "Lead with a worked example."
    assert "(yours)" in live.cli("prompts", "list").stdout
    assert "Editor edited instruction" in live.cli("prompts", "timeline").stdout
    why = live.cli("prompts", "why", str(fragment["id"])).stdout
    assert "Lead with a worked example." in why
    assert "Revision 2, written by you" in why and "Revision 1, written by you" in why
    assert live.json("prompts", "why", str(fragment["id"]))["versions"][0]["by_editor"] is True
    assert live.json("prompts", "list")["learning"]["waiting"] == 0

    retired = live.json("prompts", "retire", str(fragment["id"]))
    assert all(item["id"] != fragment["id"] for item in retired["fragments"])
    # A retired or unknown instruction is an error, not a silent empty commit.
    live.cli("prompts", "retire", str(fragment["id"]), expect=1)
    live.cli("prompts", "add", "  ", "--role", "drafter", expect=1)


def test_start_stop_and_restart_the_daemon_without_init(home: Path) -> None:
    """bloggy start / stop / restart manage the real daemon in a scratch home."""
    from bloggy.core.config import load_config, read_runtime, save_config

    runner = LiveCli(home)
    runner.env["BLOGGY_DISABLE_SCHEDULER"] = "1"
    runner.cli(
        "init",
        "--yes",
        "--no-start",
        "--skip-validation",
        "--provider",
        "anthropic",
        "--model",
        "test-model",
        "--name",
        "Editor",
    )
    config = load_config()
    config.port = runner.port
    save_config(config)
    url = f"http://127.0.0.1:{runner.port}/health"

    def healthy() -> bool:
        try:
            return httpx.get(url, timeout=0.5).status_code == 200
        except httpx.HTTPError:
            return False

    try:
        assert "not running" in runner.cli("stop").stdout
        started = runner.cli("start")
        assert f"running at http://127.0.0.1:{runner.port}" in started.stdout
        assert healthy()
        first_pid = read_runtime().pid
        assert "already running" in runner.cli("start").stdout

        restarted = runner.cli("restart")
        assert "restarted" in restarted.stdout
        assert healthy()
        assert read_runtime().pid != first_pid

        assert "Bloggy stopped." in runner.cli("stop").stdout
        assert not healthy()
        assert read_runtime() is None
        assert "not running" in runner.cli("stop").stdout
    finally:
        runtime = read_runtime()
        if runtime is not None:
            # Never leave a daemon behind if an assertion failed mid-way.
            runner.cli("stop", expect=None)
