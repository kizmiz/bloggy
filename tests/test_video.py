from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Iterator
from io import BytesIO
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
from bloggy.providers.tts import TTSResult, Voice, capabilities_for
from bloggy.services.research import ResearchService
from bloggy.services.video import InvalidState, VideoService
from bloggy.video.compiler import compile_storyboard
from bloggy.video.renderer import NETWORK_GUARD, RenderCancelled, RenderError, RenderOutput
from bloggy.video.storyboard import (
    MANIM_CREDIT,
    StoryboardError,
    normalize_storyboard,
    render_srt,
    validate_storyboard,
)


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


def test_compiler_inline_tex_regex_matches_after_template_substitution() -> None:
    """`$...$` inline math must survive string.Template escaping as a literal-dollar regex."""
    import re

    storyboard = {
        "title": "Chi squared",
        "scenes": [
            {
                "heading": "Why $\\chi^2$ works",
                "narration": "A short test.",
                "kind": "statement",
                "duration": 6,
            }
        ],
    }
    compiled = compile_storyboard(storyboard, use_tex=True)
    line = next(ln for ln in compiled.source.splitlines() if ln.startswith("_INLINE_TEX_RE = "))
    pattern = eval(line.split("re.compile(", 1)[1].rstrip(")"))  # noqa: S307 - test-only
    assert re.split(pattern, "peak $x^2$ and $n=3$") == [
        "peak ",
        "$x^2$",
        " and ",
        "$n=3$",
        "",
    ]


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
    assert done["has_audio"] is False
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

    srt_response = video_client.get(
        f"/api/v1/runs/{run_id}/video/file?kind=subtitles", headers=auth
    )
    assert srt_response.status_code == 200
    assert srt_response.headers["content-type"].startswith("application/x-subrip")
    assert "-->" in srt_response.text


def test_mlexplained_scene_kinds_compile_without_burned_captions() -> None:
    raw = {
        "title": "Why MSE moves",
        "scenes": [
            {
                "heading": "One outlier drags the mean",
                "narration": "Start with five numbers. (beat) Add one hundred and watch it pull.",
                "kind": "numberline",
                "values": [1, 2, 3, 4, 5, 100],
                "highlight_index": 5,
                "marker": 3.0,
                "marker_after": 19.2,
                "source": "toy data — illustrative",
                "takeaway": "Squaring amplifies outliers.",
                "accent": "red",
            },
            {
                "heading": "Loss curves compared",
                "narration": "Notice how MSE curves upward while MAE stays linear.",
                "kind": "graph",
                "x_label": "Error $r$",
                "y_label": "Loss",
                "series": [
                    {"label": "MSE", "color": "cyan", "points": [[-2, 4], [0, 0], [2, 4]]},
                    {"label": "MAE", "color": "amber", "points": [[-2, 2], [0, 0], [2, 2]]},
                ],
                "highlight_point": [2, 4],
                "highlight_label": "r = 2",
                "source": "toy data — illustrative",
                "accent": "cyan",
            },
            {
                "heading": "Pause and predict",
                "narration": "Which loss moves less when a single point jumps to one hundred?",
                "kind": "quiz",
                "question": "Which estimator stays near the cluster?",
                "items": ["Mean (MSE)", "Median (MAE)", "Mode"],
                "answer_index": 1,
                "accent": "amber",
            },
            {
                "heading": "On-policy token loop",
                "narration": "The student rolls out tokens and the teacher scores every step.",
                "kind": "flow",
                "items": ["Prompt", "Student rollout", "Teacher KL", "Update"],
                "values": [0, -0.4, 0.9, 1.2],
                "highlight_index": 2,
                "source": "Qwen3 Technical Report, Table 21",
                "accent": "green",
            },
        ],
    }
    validated = validate_storyboard(raw)
    assert [s["kind"] for s in validated["scenes"]] == [
        "numberline",
        "graph",
        "quiz",
        "flow",
    ]
    compiled = compile_storyboard(validated, title="Why MSE moves", use_tex=True)
    compile(compiled.source, "<storyboard>", "exec")
    for expected in (
        "def _graph",
        "def _numberline",
        "def _quiz",
        "def _flow",
        "def _ax_check",
        "def _place_axis_labels",
        "def _mix",
        "def _source_line",
    ):
        assert expected in compiled.source
    # Owner rule: never burn captions into the video frame.
    assert "def _caption" not in compiled.source

    srt = render_srt(validated)
    assert "00:00:03,000 -->" in srt
    assert "(beat)" not in srt
    assert "Start with five numbers." in srt


def test_mlexplained_scene_validation_errors() -> None:
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {"scenes": [{"heading": "Bad graph", "narration": "n", "kind": "graph"}]}
        )
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {
                "scenes": [
                    {
                        "heading": "Bad numberline",
                        "narration": "n",
                        "kind": "numberline",
                        "values": [1],
                    }
                ]
            }
        )
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {
                "scenes": [
                    {
                        "heading": "Bad quiz",
                        "narration": "n",
                        "kind": "quiz",
                        "question": "Pick one",
                        "items": ["A", "B"],
                        "answer_index": 5,
                    }
                ]
            }
        )
    with pytest.raises(StoryboardError):
        validate_storyboard(
            {
                "scenes": [
                    {
                        "heading": "Bad flow",
                        "narration": "n",
                        "kind": "flow",
                        "items": ["Only one"],
                    }
                ]
            }
        )


def test_export_bundle_includes_srt_and_manim_credit(db: str, home: Path) -> None:
    service = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
        assets=LocalAssetStore(home / "assets"),
    )
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])
    raw_zip = service.export_bundle(run["id"])
    with zipfile.ZipFile(BytesIO(raw_zip), "r") as archive:
        names = set(archive.namelist())
        assert "video/subtitles.srt" in names
        srt = archive.read("video/subtitles.srt").decode("utf-8")
        assert "-->" in srt
        metadata = json.loads(archive.read("metadata.json").decode("utf-8"))
        assert metadata["manim_credit"] == MANIM_CREDIT


class _FakeSyncTTS:
    name = "elevenlabs"
    capabilities = capabilities_for("elevenlabs")

    def __init__(self, voices: list[Voice], durations: list[float] | None = None) -> None:
        self._voices = voices
        self._durations = list(durations or [5.0, 7.5])
        self.calls: list[tuple[str, str, str]] = []

    def list_voices(self) -> list[Voice]:
        return list(self._voices)

    def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
        idx = len(self.calls)
        self.calls.append((script, voice, fmt))
        dur = self._durations[idx] if idx < len(self._durations) else 4.5
        return TTSResult(
            audio=f"audio-clip-{idx}".encode(),
            chars=len(script),
            cost_usd=round(len(script) * 0.00015, 6),
            format=fmt,
            duration_s=dur,
        )


def test_video_with_audio_requires_available_voice_from_connected_provider(
    db: str, home: Path
) -> None:
    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")

    # 1. No TTS provider connected at all.
    cfg_no_tts = _config()
    cfg_no_tts.voice_consent = True
    no_tts_service = VideoService(
        config=cfg_no_tts, renderer=FakeRenderer(), assets=assets
    )
    with pytest.raises(InvalidState, match="No TTS voice provider is connected"):
        no_tts_service.start_render(run_id, include_audio=True)

    # 2. Connected provider returns no voices.
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True
    empty_provider = _FakeSyncTTS(voices=[])
    service_empty = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: empty_provider,
    )
    with pytest.raises(InvalidState, match="returned no available voices"):
        service_empty.start_render(run_id, include_audio=True, voice_id="v1")

    # 3. Connected provider has voices, but no voice_id supplied/configured.
    provider = _FakeSyncTTS(voices=[Voice(id="v1", name="Host")])
    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: provider,
    )
    with pytest.raises(ValueError, match="voice id from elevenlabs is required"):
        service.start_render(run_id, include_audio=True)

    # 4. Unknown voice_id not in connected provider's voices.
    with pytest.raises(ValueError, match="not available from connected provider"):
        service.start_render(run_id, include_audio=True, voice_id="missing-voice")

    # 5. Missing voice consent.
    cfg_no_consent = _config()
    cfg_no_consent.tts_provider = "elevenlabs"
    cfg_no_consent.voice_consent = False
    service_no_consent = VideoService(
        config=cfg_no_consent,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: provider,
    )
    with pytest.raises(InvalidState, match="consent"):
        service_no_consent.start_render(run_id, include_audio=True, voice_id="v1")


def test_video_with_audio_syncs_scene_timings_muxes_and_updates_srt(
    db: str, home: Path
) -> None:
    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True

    provider = _FakeSyncTTS(
        voices=[Voice(id="voice-42", name="Host")],
        durations=[4.2, 6.8],
    )
    built_calls: list[tuple[list[tuple[Path, float, float]], float]] = []
    mux_calls: list[tuple[Path, Path]] = []

    def fake_builder(
        clips: list[tuple[Path, float, float]], total_s: float, out: Path
    ) -> Path:
        built_calls.append((list(clips), total_s))
        out.write_bytes(b"synced-mp3-track")
        return out

    def fake_muxer(video_path: Path, audio_path: Path, out: Path) -> Path:
        mux_calls.append((video_path, audio_path))
        out.write_bytes(video_path.read_bytes() + b"+audio:" + audio_path.read_bytes())
        return out

    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: provider,
        audio_builder=fake_builder,
        audio_muxer=fake_muxer,
    )
    started = service.start_render(
        run_id, quality="final", include_audio=True, voice_id="voice-42"
    )
    assert started["include_audio"] is True
    assert started["voice_id"] == "voice-42"
    done = wait_video(service, run_id, "ready")
    assert done["has_final"] is True
    assert done["has_audio"] is True

    # Both preview and final MP4s were muxed with the synced audio track.
    assert len(mux_calls) == 2
    final_path, _ = service.file_path(run_id, "final")
    assert b"+audio:synced-mp3-track" in Path(final_path).read_bytes()

    # Synced audio track itself is stored and accessible.
    audio_path, audio_mime = service.file_path(run_id, "audio")
    assert audio_mime == "audio/mpeg"
    assert Path(audio_path).read_bytes() == b"synced-mp3-track"

    # Timeline slots match exact clip durations + 0.65s tail pad starting after 3.0s title.
    assert len(built_calls) == 1
    clips, _ = built_calls[0]
    assert clips[0][1] == 3.0
    assert clips[0][2] == pytest.approx(4.85, abs=0.01)

    # SRT subtitles reflect the synced start timestamp (00:00:03,000 --> 00:00:07,200).
    srt_path, _ = service.file_path(run_id, "subtitles")
    srt_text = Path(srt_path).read_text(encoding="utf-8")
    assert "00:00:03,000 -->" in srt_text
    assert "00:00:07,200" in srt_text


def _ready_narration(run_id: int, voice: str) -> None:
    from bloggy.core.repositories import ArticleRepository, AudioRepository

    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        repo = AudioRepository(session)
        track = repo.create(
            run_id, article.id, provider="elevenlabs", voice=voice, script="Hello."
        )
        repo.update(track, status="ready", audio_key=f"runs/{run_id}/audio/narration.mp3")


def test_video_auto_audio_pairs_with_ready_narration_voice(db: str, home: Path) -> None:
    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True
    provider = _FakeSyncTTS(
        voices=[Voice(id="default-voice", name="Default"), Voice(id="narrator", name="N")]
    )
    cfg.tts_voice = "default-voice"

    def fake_builder(clips, total_s, out: Path) -> Path:  # noqa: ANN001
        out.write_bytes(b"synced")
        return out

    def fake_muxer(video_path: Path, audio_path: Path, out: Path) -> Path:
        out.write_bytes(video_path.read_bytes() + b"+audio")
        return out

    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: provider,
        audio_builder=fake_builder,
        audio_muxer=fake_muxer,
    )

    # No narration yet: auto renders silently without touching TTS.
    silent = service.start_render(run_id, include_audio=None)
    assert silent["include_audio"] is False
    assert silent["audio_auto"] is True
    assert silent["audio_skipped_reason"] is None
    assert wait_video(service, run_id, "ready")["has_audio"] is False
    assert provider.calls == []

    # With ready article narration, auto pairs the video with that same voice
    # (not the configured default voice).
    _ready_narration(run_id, "narrator")
    paired = service.start_render(run_id, include_audio=None)
    assert paired["include_audio"] is True
    assert paired["voice_id"] == "narrator"
    done = wait_video(service, run_id, "ready")
    assert done["has_audio"] is True
    assert provider.calls and all(call[1] == "narrator" for call in provider.calls)


def test_video_post_is_voiced_by_default_before_any_narration(db: str, home: Path) -> None:
    from bloggy.core.db import session_scope
    from bloggy.core.repositories import RunRepository

    run_id = _drafted_run(db)
    with session_scope() as session:
        repo = RunRepository(session)
        run = repo.get(run_id)
        repo.update(run, config={**(run.config or {}), "post_format": "video"})
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True
    cfg.tts_voice = "default-voice"
    provider = _FakeSyncTTS(voices=[Voice(id="default-voice", name="Default")])

    def fake_builder(clips, total_s, out: Path) -> Path:  # noqa: ANN001
        out.write_bytes(b"synced")
        return out

    def fake_muxer(video_path: Path, audio_path: Path, out: Path) -> Path:
        out.write_bytes(video_path.read_bytes() + b"+audio")
        return out

    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=LocalAssetStore(home / "assets"),
        tts_factory=lambda name, c: provider,
        audio_builder=fake_builder,
        audio_muxer=fake_muxer,
    )
    # Voice and video go together: a video post gets its voice-over in the default voice.
    started = service.start_render(run_id, include_audio=None)
    assert started["include_audio"] is True
    assert started["voice_id"] == "default-voice"
    assert wait_video(service, run_id, "ready")["has_audio"] is True
    # Storing the synced storyboard is not an edit: the render is not stale the moment it
    # finishes, and the article's edit time is untouched.
    from bloggy.core.repositories import ArticleRepository, VideoRepository

    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run_id)
        video = VideoRepository(session).latest_ready_for_run(run_id)
        assert article.updated_at <= video.created_at


def test_video_auto_audio_falls_back_to_silent_when_pairing_impossible(
    db: str, home: Path
) -> None:
    run_id = _drafted_run(db)
    _ready_narration(run_id, "narrator")
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = False  # consent missing: explicit audio would raise
    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=LocalAssetStore(home / "assets"),
        tts_factory=lambda name, c: _FakeSyncTTS(voices=[Voice(id="narrator", name="N")]),
    )
    started = service.start_render(run_id, include_audio=None)
    assert started["include_audio"] is False
    assert "consent" in (started["audio_skipped_reason"] or "")
    assert wait_video(service, run_id, "ready")["has_audio"] is False
    with pytest.raises(InvalidState, match="consent"):
        service.start_render(run_id, include_audio=True, voice_id="narrator")


def test_export_bundle_includes_narration_audio_and_script(db: str, home: Path) -> None:
    from bloggy.core.repositories import ArticleRepository, AudioRepository

    assets = LocalAssetStore(home / "assets")
    service = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
        assets=assets,
    )
    run = service.create_run("topic", direct_draft=True)
    service.execute(run["id"])

    # No narration yet: no audio folder, metadata says so.
    with zipfile.ZipFile(BytesIO(service.export_bundle(run["id"])), "r") as archive:
        assert not any(name.startswith("audio/") for name in archive.namelist())
        assert json.loads(archive.read("metadata.json"))["audio"] is None

    key = f"runs/{run['id']}/audio/narration.mp3"
    with session_scope() as session:
        article = ArticleRepository(session).get_for_run(run["id"])
        repo = AudioRepository(session)
        track = repo.create(
            run["id"], article.id, provider="elevenlabs", voice="narrator", script="Hello there."
        )
        repo.update(track, status="ready", audio_key=key, duration_s=2.5)

    # Asset missing from the store: metadata must not point at files absent from the zip.
    with zipfile.ZipFile(BytesIO(service.export_bundle(run["id"])), "r") as archive:
        assert not any(name.startswith("audio/") for name in archive.namelist())
        assert json.loads(archive.read("metadata.json"))["audio"] is None

    assets.put(key, b"narration-bytes")
    with zipfile.ZipFile(BytesIO(service.export_bundle(run["id"])), "r") as archive:
        assert archive.read("audio/narration.mp3") == b"narration-bytes"
        assert archive.read("audio/script.txt").decode() == "Hello there.\n"
        audio_meta = json.loads(archive.read("metadata.json"))["audio"]
        assert audio_meta["file"] == "audio/narration.mp3"
        assert audio_meta["voice"] == "narrator"
        assert audio_meta["duration_s"] == 2.5


def test_video_auto_audio_falls_back_to_silent_on_tts_transport_error(
    db: str, home: Path
) -> None:
    run_id = _drafted_run(db)
    _ready_narration(run_id, "narrator")
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True

    class _UnreachableTTS:
        name = "elevenlabs"
        capabilities = capabilities_for("elevenlabs")

        def list_voices(self) -> list[Voice]:
            raise ConnectionError("ElevenLabs unreachable")

        def synthesize(self, script: str, voice: str, fmt: str = "mp3") -> TTSResult:
            raise ConnectionError("ElevenLabs unreachable")

    service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=LocalAssetStore(home / "assets"),
        tts_factory=lambda name, c: _UnreachableTTS(),
    )
    started = service.start_render(run_id, include_audio=None)
    assert started["include_audio"] is False
    assert started["audio_auto"] is True
    assert "unreachable" in (started["audio_skipped_reason"] or "")
    assert wait_video(service, run_id, "ready")["has_audio"] is False
    # An explicit request still surfaces the provider failure.
    with pytest.raises(ConnectionError, match="unreachable"):
        service.start_render(run_id, include_audio=True, voice_id="narrator")


def test_export_bundle_includes_video_voiceover_and_backfills_legacy_audio_key(
    db: str, home: Path
) -> None:
    from bloggy.core.repositories import VideoRepository

    run_id = _drafted_run(db)
    assets = LocalAssetStore(home / "assets")
    cfg = _config()
    cfg.tts_provider = "elevenlabs"
    cfg.voice_consent = True
    provider = _FakeSyncTTS(
        voices=[Voice(id="voice-42", name="Host")],
        durations=[4.2, 6.8],
    )

    def fake_builder(clips, total_s, out: Path) -> Path:  # noqa: ANN001
        out.write_bytes(b"synced-mp3-track")
        return out

    def fake_muxer(video_path: Path, audio_path: Path, out: Path) -> Path:
        out.write_bytes(video_path.read_bytes() + b"+audio")
        return out

    video_service = VideoService(
        config=cfg,
        renderer=FakeRenderer(),
        assets=assets,
        tts_factory=lambda name, c: provider,
        audio_builder=fake_builder,
        audio_muxer=fake_muxer,
    )
    video_service.start_render(run_id, quality="final", include_audio=True, voice_id="voice-42")
    done = wait_video(video_service, run_id, "ready")
    assert done["has_audio"] is True

    # Simulate a render made before the audio_key column existed.
    with session_scope() as session:
        repo = VideoRepository(session)
        row = repo.latest_ready_for_run(run_id)
        assert row is not None
        repo.update(row, audio_key="")
    assert video_service.latest(run_id)["has_audio"] is False
    # Daemon startup backfills the link once; read paths do not probe the asset store.
    assert video_service.backfill_legacy_audio() == 1
    assert video_service.backfill_legacy_audio() == 0
    assert video_service.latest(run_id)["has_audio"] is True

    research = ResearchService(
        config=_config(),
        search_factory=lambda config: FakeSearch(),
        researcher=fake_researcher_factory(),
        drafter=fake_drafter_factory(),
        seo=fake_seo_factory(),
        refiner=fake_refiner_factory(),
        assets=assets,
    )
    with zipfile.ZipFile(BytesIO(research.export_bundle(run_id)), "r") as archive:
        assert archive.read("video/voiceover.mp3") == b"synced-mp3-track"
        metadata = json.loads(archive.read("metadata.json"))
        assert metadata["video"]["has_audio"] is True
        assert metadata["video"]["audio_key"]
