from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes import (
    FakeSearch,
    fake_drafter_factory,
    fake_refiner_factory,
    fake_researcher_factory,
    fake_seo_factory,
)
from fastapi.testclient import TestClient

from bloggy.core.assets import LocalAssetStore
from bloggy.core.config import Config, Defaults
from bloggy.core.db import session_scope
from bloggy.core.repositories import EventRepository
from bloggy.services.research import ResearchService
from bloggy.services.video import InvalidState, VideoService
from bloggy.video.compiler import compile_storyboard
from bloggy.video.renderer import NETWORK_GUARD, RenderCancelled, RenderError, RenderOutput
from bloggy.video.storyboard import StoryboardError, normalize_storyboard, validate_storyboard


def _config() -> Config:
    return Config(
        provider="anthropic",
        model="test-model",
        decision_model="",
        defaults=Defaults(auto_refine=False, video_timeout_s=30),
    )


def _drafted_run(db: str) -> int:
    service = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
    )
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    return run["id"]


class FakeRenderer:
    def __init__(
        self,
        *,
        fail_on: str | None = None,
        block_until_cancel: bool = False,
        content: bytes = b"fake mp4",
    ) -> None:
        self.fail_on = fail_on
        self.block_until_cancel = block_until_cancel
        self.content = content
        self.calls: list[str] = []
        self.started = threading.Event()

    def render(
        self,
        *,
        source: str,
        quality: str,
        timeout: float,
        cancel,
        on_progress=None,
        config_quality: str = "1080p30",
    ) -> RenderOutput:
        self.calls.append(quality)
        self.started.set()
        if self.block_until_cancel:
            while not cancel():
                time.sleep(0.02)
            raise RenderCancelled("Render cancelled.", log="cancelled")
        if self.fail_on == quality:
            raise RenderError("manim boom", log="traceback line")
        if on_progress:
            on_progress(100)
        work = Path(tempfile.mkdtemp())
        path = work / f"{quality}.mp4"
        path.write_bytes(self.content)
        return RenderOutput(path=path, log=f"{quality} ok", work_dir=work)


def wait_worker_stopped(service: VideoService, video_id: int, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if video_id not in service._cancel_events:
            return
        time.sleep(0.02)
    raise AssertionError(f"worker for video {video_id} did not stop")


def wait_video(service: VideoService, run_id: int, status: str, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    current = None
    while time.time() < deadline:
        current = service.latest(run_id)
        if current and current["status"] == status:
            return current
        time.sleep(0.02)
    raise AssertionError(f"video did not reach {status}: {current}")


def test_normalize_storyboard_adds_ids_and_durations() -> None:
    raw = {
        "title": "Explainer",
        "scenes": [
            {"heading": "One", "narration": "Short narration.", "visual": "A box"},
            {"id": "fixed", "heading": "Two", "narration": "word " * 26, "duration": 12},
        ],
    }
    normalized = normalize_storyboard(raw)
    first, second = normalized["scenes"]
    assert first["id"]
    assert first["duration"] >= 3
    assert second["id"] == "fixed"
    assert second["duration"] == 12
    assert first["equations"] == []


def test_validate_storyboard_rejects_bad_input() -> None:
    with pytest.raises(StoryboardError):
        validate_storyboard({"scenes": []})
    with pytest.raises(StoryboardError):
        validate_storyboard({"scenes": [{"heading": "", "narration": "x"}]})
    with pytest.raises(StoryboardError):
        validate_storyboard({"scenes": [{"heading": "H", "narration": "", "visual": ""}]})
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {"scenes": [{"heading": f"H{i}", "narration": "x"} for i in range(41)]}
        )


def test_storyboard_supports_rich_scene_kinds() -> None:
    raw = {
        "title": "Rich scenes",
        "scenes": [
            {
                "heading": "Steps",
                "narration": "narration",
                "kind": "steps",
                "items": ["first", "second"],
                "accent": "green",
                "takeaway": "remember this",
            },
            {
                "heading": "Bars",
                "narration": "narration",
                "kind": "bars",
                "items": ["clean", "corrupt"],
                "values": [1, 2.5],
                "accent": "amber",
            },
            {
                "heading": "Compare",
                "narration": "narration",
                "kind": "compare",
                "left_label": "MSE",
                "right_label": "MAE",
                "items": ["mean"],
                "items_right": ["median"],
            },
        ],
    }
    normalized = validate_storyboard(raw)
    assert normalized["scenes"][0]["kind"] == "steps"
    assert normalized["scenes"][0]["accent"] == "green"
    assert normalized["scenes"][1]["values"] == [1.0, 2.5]
    assert normalized["scenes"][2]["left_label"] == "MSE"
    compiled = compile_storyboard(normalized, title="Rich scenes", use_tex=True)
    compile(compiled.source, "<storyboard>", "exec")
    assert "def _bars" in compiled.source
    assert "def _compare" in compiled.source

    with pytest.raises(StoryboardError):
        validate_storyboard(
            {"scenes": [{"heading": "Bars", "narration": "n", "kind": "bars", "items": ["a"]}]}
        )
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {"scenes": [{"heading": "Steps", "narration": "n", "kind": "steps"}]}
        )


def test_compiler_emits_constrained_python() -> None:
    storyboard = {
        "title": "Title with 'quotes'",
        "scenes": [
            {
                "heading": "Why order matters",
                "narration": "A cache matches an exact prefix. '''not code'''",
                "visual": "Blocks stack up",
                "equations": ["cost = cached + fresh"],
                "duration": 8,
            }
        ],
    }
    compiled = compile_storyboard(storyboard, title="Title with 'quotes'", use_tex=True)
    assert compiled.scene_count == 1
    assert compiled.duration_s == 8
    assert "class BloggyExplainer(Scene):" in compiled.source
    assert "USE_TEX = True" in compiled.source
    compile(compiled.source, "<storyboard>", "exec")
    assert compiled.spec["scenes"][0]["heading"] == "Why order matters"


def test_network_guard_blocks_socket_connections(tmp_path: Path) -> None:
    (tmp_path / "sitecustomize.py").write_text(NETWORK_GUARD)
    code = (
        "import socket\n"
        "s = socket.socket()\n"
        "try:\n"
        "    s.connect(('1.1.1.1', 80))\n"
        "except OSError as exc:\n"
        "    print('blocked', 'Network access is disabled' in str(exc))\n"
    )
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=20
    )
    assert "blocked True" in result.stdout


def test_video_render_produces_preview_and_final(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    renderer = FakeRenderer()
    service = VideoService(
        config=_config(),
        renderer=renderer,
        assets=LocalAssetStore(home / "assets"),
    )
    started = service.start_render(run_id)
    assert started["status"] == "queued"
    done = wait_video(service, run_id, "ready")
    assert done["has_preview"] is True
    assert done["has_final"] is True
    assert done["progress"] == 100
    assert renderer.calls == ["draft", "final"]

    path, media_type = service.file_path(run_id, "final")
    assert media_type == "video/mp4"
    assert Path(path).read_bytes() == b"fake mp4"
    assert service.file_path(run_id, "logs")[1].startswith("text/plain")

    with session_scope() as session:
        types = [event.type for event in EventRepository(session).since(0)]
    for expected in ("video.queued", "video.started", "video.preview_ready", "video.ready"):
        assert expected in types


def test_draft_quality_only_renders_preview(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    renderer = FakeRenderer()
    service = VideoService(
        config=_config(), renderer=renderer, assets=LocalAssetStore(home / "assets")
    )
    service.start_render(run_id, quality="draft")
    done = wait_video(service, run_id, "ready")
    assert done["has_preview"] is True
    assert done["has_final"] is False
    assert renderer.calls == ["draft"]


def test_render_failure_keeps_article_and_allows_retry(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    service = VideoService(
        config=_config(),
        renderer=FakeRenderer(fail_on="draft"),
        assets=LocalAssetStore(home / "assets"),
    )
    service.start_render(run_id)
    failed = wait_video(service, run_id, "failed")
    assert "manim boom" in (failed["error"] or "")
    assert service.file_path(run_id, "logs")[1].startswith("text/plain")

    research = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
    )
    detail = research.get_run(run_id)
    assert detail["article"]["title"]

    service.renderer = FakeRenderer()
    service.start_render(run_id)
    assert wait_video(service, run_id, "ready")["has_final"] is True


def test_cancel_marks_video_cancelled(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    renderer = FakeRenderer(block_until_cancel=True)
    service = VideoService(
        config=_config(), renderer=renderer, assets=LocalAssetStore(home / "assets")
    )
    service.start_render(run_id)
    assert renderer.started.wait(timeout=3)
    service.cancel(run_id)
    cancelled = wait_video(service, run_id, "cancelled")
    assert cancelled["error"] == "Render cancelled."
    wait_worker_stopped(service, cancelled["id"])


def test_cancel_without_active_render_is_invalid(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    service = VideoService(
        config=_config(), renderer=FakeRenderer(), assets=LocalAssetStore(home / "assets")
    )
    with pytest.raises(InvalidState):
        service.cancel(run_id)


def test_recover_incomplete_marks_interrupted_renders_failed(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    service = VideoService(
        config=_config(),
        renderer=FakeRenderer(block_until_cancel=True),
        assets=LocalAssetStore(home / "assets"),
    )
    service.start_render(run_id)
    time.sleep(0.1)
    assert service.recover_incomplete() >= 1
    failed = service.latest(run_id)
    assert failed["status"] == "failed"
    service._cancel_events[failed["id"]].set()
    wait_worker_stopped(service, failed["id"])


@pytest.fixture()
def video_client(app_client: TestClient, home: Path) -> Iterator[TestClient]:
    app_client.app.state.research_service = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
    )
    app_client.app.state.video_service = VideoService(
        config=_config(),
        renderer=FakeRenderer(),
        assets=LocalAssetStore(home / "assets"),
    )
    yield app_client


def test_video_api_flow(video_client: TestClient, auth: dict[str, str]) -> None:
    created = video_client.post(
        "/api/v1/runs", headers=auth, json={"topic": "topic", "direct_draft": True}
    )
    run_id = created.json()["id"]
    deadline = time.time() + 5
    while time.time() < deadline:
        detail = video_client.get(f"/api/v1/runs/{run_id}", headers=auth).json()
        if detail["status"] == "article_ready":
            break
        time.sleep(0.05)
    assert detail["article"]["storyboard"]["scenes"][0]["id"]
    scene_id = detail["article"]["storyboard"]["scenes"][0]["id"]

    scene_feedback = video_client.post(
        "/api/v1/feedback",
        headers=auth,
        json={
            "run_id": run_id,
            "target_type": "scene",
            "target_id": scene_id,
            "verdict": "note",
            "comment": "Make the equation bigger.",
        },
    )
    assert scene_feedback.status_code == 201

    started = video_client.post(
        f"/api/v1/runs/{run_id}/video", headers=auth, json={"quality": "final"}
    )
    assert started.status_code == 201
    assert started.json()["status"] == "queued"

    deadline = time.time() + 5
    body: dict = {}
    while time.time() < deadline:
        body = video_client.get(f"/api/v1/runs/{run_id}/video", headers=auth).json()
        if body["video"] and body["video"]["status"] == "ready":
            break
        time.sleep(0.05)
    assert body["video"]["has_final"] is True

    file_response = video_client.get(
        f"/api/v1/runs/{run_id}/video/file?kind=final", headers=auth
    )
    assert file_response.status_code == 200
    assert file_response.headers["content-type"] == "video/mp4"
    assert file_response.content == b"fake mp4"

    assert video_client.get(f"/api/v1/runs/{run_id}/video/file?kind=final").status_code == 401
    assert video_client.post(f"/api/v1/runs/{run_id}/video/cancel", headers=auth).status_code == 409
    assert (
        video_client.get("/api/v1/runs/9999/video", headers=auth).json()["video"] is None
    )
