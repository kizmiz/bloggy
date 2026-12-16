"""Video rendering service: jobs, progress events, cancel and graceful failure."""

from __future__ import annotations

import logging
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any

from bloggy.core.assets import LocalAssetStore, get_asset_store
from bloggy.core.config import Config, load_config
from bloggy.core.db import session_scope
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    ArticleRepository,
    EventRepository,
    JobRepository,
    RunRepository,
    VideoRepository,
    video_to_dict,
)
from bloggy.core.telemetry import span
from bloggy.services.research import InvalidState, NotFound
from bloggy.video.compiler import compile_storyboard
from bloggy.video.renderer import (
    ManimRenderer,
    RenderCancelled,
    RenderError,
    RenderOutput,
    extract_thumbnail,
    probe_duration,
    tex_available,
)
from bloggy.video.storyboard import StoryboardError, validate_storyboard

log = logging.getLogger("bloggy.video")


class VideoService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        renderer: Any | None = None,
        assets: LocalAssetStore | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.renderer = renderer or ManimRenderer()
        self.assets = assets or get_asset_store(self.config)
        self._cancel_events: dict[int, threading.Event] = {}
        self._lock = threading.Lock()
        self._render_sem = threading.BoundedSemaphore(1)

    # ---- public API -----------------------------------------------------

    def start_render(self, run_id: int, quality: str = "final") -> dict:
        if self._config_is_default:
            self.config = load_config()
        if quality not in ("draft", "final"):
            raise ValueError("quality must be 'draft' or 'final'")
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article_repo = ArticleRepository(session, self.tenant_id)
            article = article_repo.get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before rendering a video.")
            storyboard = validate_storyboard(
                article.storyboard or {}, fallback_title=article.title
            )
            article_repo.update(article, storyboard=storyboard)
            video_repo = VideoRepository(session, self.tenant_id)
            active = video_repo.active_for_run(run_id)
            if active is not None:
                raise InvalidState(f"Video {active.id} is already rendering for this run.")
            video = video_repo.create(
                run_id,
                article.id,
                quality=quality,
                scene_count=len(storyboard["scenes"]),
            )
            job = JobRepository(session, self.tenant_id).create(
                "video.render", {"video_id": video.id, "run_id": run_id, "quality": quality}
            )
            EventRepository(session, self.tenant_id).append(
                "video.queued",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "video_id": video.id,
                    "quality": quality,
                    "scenes": len(storyboard["scenes"]),
                },
            )
            result = video_to_dict(video)
            video_id, job_id = video.id, job.id
        self._cancel_events[video_id] = threading.Event()
        thread = threading.Thread(
            target=self._render_bounded, args=(video_id, job_id), daemon=True
        )
        thread.start()
        return result

    def _render_bounded(self, video_id: int, job_id: int) -> None:
        with self._render_sem:
            self._render_safe(video_id, job_id)

    def cancel(self, run_id: int) -> dict:
        with session_scope() as session:
            repo = VideoRepository(session, self.tenant_id)
            active = repo.active_for_run(run_id)
            if active is None:
                raise InvalidState("No video is rendering for this run.")
            video_id = active.id
            if active.status == "queued":
                repo.update(active, status="cancelled", error="Render cancelled.")
                job_repo = JobRepository(session, self.tenant_id)
                for job in job_repo.list():
                    if (
                        (job.payload or {}).get("video_id") == video_id
                        and job.status in ("queued", "running")
                    ):
                        job_repo.update(job, status="cancelled")
                EventRepository(session, self.tenant_id).append(
                    "video.cancelled",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"video_id": video_id},
                )
        with self._lock:
            event = self._cancel_events.setdefault(video_id, threading.Event())
            event.set()
        return {"cancelled": True, "video_id": video_id}

    def latest(self, run_id: int) -> dict | None:
        with session_scope() as session:
            video = VideoRepository(session, self.tenant_id).latest_for_run(run_id)
            return video_to_dict(video) if video else None

    def get_video(self, run_id: int) -> dict:
        return {"video": self.latest(run_id)}

    def file_path(self, run_id: int, kind: str) -> tuple[str, str]:
        media_types = {
            "preview": "video/mp4",
            "final": "video/mp4",
            "thumbnail": "image/png",
            "source": "text/x-python; charset=utf-8",
            "logs": "text/plain; charset=utf-8",
        }
        if kind not in media_types:
            raise ValueError("Unknown video file kind")
        field = {
            "preview": "preview_key",
            "final": "final_key",
            "thumbnail": "thumbnail_key",
            "source": "source_key",
            "logs": "logs_key",
        }[kind]
        with session_scope() as session:
            rows = VideoRepository(session, self.tenant_id).list_for_run(run_id)
            if not rows:
                raise NotFound(f"Run {run_id} has no video yet")
            key = next((getattr(row, field) for row in rows if getattr(row, field)), None)
        if not key or not self.assets.exists(key):
            raise NotFound(f"No {kind} file for run {run_id}")
        return self.assets.location(key), media_types[kind]

    def recover_incomplete(self) -> int:
        """Mark renders interrupted by a daemon restart as failed so they can be retried."""
        with session_scope() as session:
            videos = VideoRepository(session, self.tenant_id).incomplete()
            for video in videos:
                VideoRepository(session, self.tenant_id).update(
                    video,
                    status="failed",
                    error="Render interrupted when the daemon restarted.",
                )
                EventRepository(session, self.tenant_id).append(
                    "video.failed",
                    entity="run",
                    entity_id=str(video.run_id),
                    payload={"video_id": video.id, "error": video.error},
                )
            return len(videos)

    # ---- worker ---------------------------------------------------------

    def _render_safe(self, video_id: int, job_id: int) -> None:
        with span("video.render", video_id=video_id):
            try:
                self._render(video_id, job_id)
            except Exception:  # noqa: BLE001 - never let a worker thread die silently
                log.exception("Video render %s failed unexpectedly", video_id)
                self._fail(video_id, job_id, "Unexpected render error.")

    def _render(self, video_id: int, job_id: int) -> None:
        cancel_event = self._cancel_events.setdefault(video_id, threading.Event())
        if cancel_event.is_set():
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None and video.status != "cancelled":
                    VideoRepository(session, self.tenant_id).update(
                        video, status="cancelled", error="Render cancelled."
                    )
                    job = JobRepository(session, self.tenant_id).get(job_id)
                    if job is not None:
                        JobRepository(session, self.tenant_id).update(
                            job, status="cancelled"
                        )
                    EventRepository(session, self.tenant_id).append(
                        "video.cancelled",
                        entity="run",
                        entity_id=str(video.run_id),
                        payload={"video_id": video_id},
                    )
            with self._lock:
                self._cancel_events.pop(video_id, None)
            return
        with session_scope() as session:
            video = VideoRepository(session, self.tenant_id).get(video_id)
            if video is None:
                return
            run_id = video.run_id
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                VideoRepository(session, self.tenant_id).update(
                    video, status="failed", error="Article no longer exists."
                )
                job = JobRepository(session, self.tenant_id).get(job_id)
                if job is not None:
                    JobRepository(session, self.tenant_id).update(
                        job, status="failed", error="Article no longer exists."
                    )
                return
            article_title = article.title
            article_storyboard = article.storyboard or {}
            quality = video.quality
            VideoRepository(session, self.tenant_id).update(
                video, status="rendering", progress=5, clear_error=True
            )
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(
                    job, status="running", progress=5
                )
            EventRepository(session, self.tenant_id).append(
                "video.started",
                entity="run",
                entity_id=str(run_id),
                payload={"video_id": video_id, "quality": quality},
            )

        logs: list[str] = []
        work_dirs: list[Path] = []
        preview_key: str | None = None
        final_key: str | None = None
        try:
            storyboard = validate_storyboard(
                article_storyboard, fallback_title=article_title
            )
            with session_scope() as session:
                article_repo = ArticleRepository(session, self.tenant_id)
                article = article_repo.get_for_run(run_id)
                if article is not None:
                    article_repo.update(article, storyboard=storyboard)
            compiled = compile_storyboard(
                storyboard, title=article_title, use_tex=tex_available()
            )
            source_key = self._key(run_id, video_id, "scene.py")
            self.assets.put(source_key, compiled.source.encode("utf-8"))
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video,
                        source_key=source_key,
                        scene_count=compiled.scene_count,
                        duration_s=compiled.duration_s,
                    )

            if cancel_event.is_set():
                raise RenderCancelled("Render cancelled.")

            self._stage(run_id, video_id, job_id, 20, "Rendering preview pass")
            draft_output = self._render_pass(compiled.source, "draft", cancel_event)
            if draft_output.work_dir:
                work_dirs.append(draft_output.work_dir)
            logs.append(f"[draft]\n{draft_output.log}".strip())
            preview_key = self._key(run_id, video_id, "preview.mp4")
            self.assets.put(preview_key, draft_output.path.read_bytes())
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video, preview_key=preview_key
                    )
            if quality == "draft":
                duration = probe_duration(draft_output.path) or compiled.duration_s
                logs_key = self._save_logs(run_id, video_id, logs)
                self._finish(
                    run_id,
                    video_id,
                    job_id,
                    duration_s=duration,
                    logs_key=logs_key,
                    payload={"video_id": video_id, "quality": "draft"},
                )
                return

            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video, status="preview_ready", progress=55
                    )
                job = JobRepository(session, self.tenant_id).get(job_id)
                if job is not None:
                    JobRepository(session, self.tenant_id).update(job, progress=55)
                EventRepository(session, self.tenant_id).append(
                    "video.preview_ready",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"video_id": video_id},
                )

            if cancel_event.is_set():
                raise RenderCancelled("Render cancelled.")

            self._stage(run_id, video_id, job_id, 70, "Rendering final pass")
            final_output = self._render_pass(compiled.source, "final", cancel_event)
            if final_output.work_dir:
                work_dirs.append(final_output.work_dir)
            logs.append(f"[final]\n{final_output.log}".strip())
            final_key = self._key(run_id, video_id, "final.mp4")
            self.assets.put(final_key, final_output.path.read_bytes())
            thumbnail_key = None
            with tempfile.TemporaryDirectory() as tmp:
                thumb_path = Path(tmp) / "thumbnail.png"
                if extract_thumbnail(final_output.path, thumb_path):
                    thumbnail_key = self._key(run_id, video_id, "thumbnail.png")
                    self.assets.put(thumbnail_key, thumb_path.read_bytes())
            duration = probe_duration(final_output.path) or compiled.duration_s
            logs_key = self._save_logs(run_id, video_id, logs)
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video,
                        final_key=final_key,
                        thumbnail_key=thumbnail_key,
                    )
            self._finish(
                run_id,
                video_id,
                job_id,
                duration_s=duration,
                logs_key=logs_key,
                payload={
                    "video_id": video_id,
                    "quality": "final",
                    "duration_s": duration,
                    "has_thumbnail": bool(thumbnail_key),
                },
            )
        except RenderCancelled as exc:
            if exc.log:
                logs.append(f"[cancelled]\n{exc.log}".strip())
            self._save_logs(run_id, video_id, logs)
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video, status="cancelled", error="Render cancelled."
                    )
                job = JobRepository(session, self.tenant_id).get(job_id)
                if job is not None:
                    JobRepository(session, self.tenant_id).update(job, status="cancelled")
                EventRepository(session, self.tenant_id).append(
                    "video.cancelled",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"video_id": video_id},
                )
        except (StoryboardError, RenderError) as exc:
            if getattr(exc, "log", ""):
                logs.append(exc.log)
            self._fail(run_id=run_id, video_id=video_id, job_id=job_id, error=str(exc), logs=logs)
        except Exception as exc:  # noqa: BLE001 - keep article valid, mark video failed
            log.exception("Video render %s failed", video_id)
            self._fail(
                run_id=run_id, video_id=video_id, job_id=job_id, error=str(exc), logs=logs
            )
        finally:
            for work_dir in work_dirs:
                shutil.rmtree(work_dir, ignore_errors=True)
            with self._lock:
                self._cancel_events.pop(video_id, None)

    def _render_pass(
        self, source: str, quality: str, cancel_event: threading.Event
    ) -> RenderOutput:
        return self.renderer.render(
            source=source,
            quality=quality,
            timeout=float(self.config.defaults.video_timeout_s),
            cancel=cancel_event.is_set,
            config_quality=self.config.defaults.video_quality,
        )

    def _stage(self, run_id: int, video_id: int, job_id: int, progress: int, message: str) -> None:
        with session_scope() as session:
            video = VideoRepository(session, self.tenant_id).get(video_id)
            if video is not None:
                VideoRepository(session, self.tenant_id).update(video, progress=progress)
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(job, progress=progress)
            EventRepository(session, self.tenant_id).append(
                "video.progress",
                entity="run",
                entity_id=str(run_id),
                payload={"video_id": video_id, "progress": progress, "message": message},
            )

    def _finish(
        self,
        run_id: int,
        video_id: int,
        job_id: int,
        *,
        duration_s: float | None,
        logs_key: str | None,
        payload: dict[str, Any],
    ) -> None:
        with session_scope() as session:
            video = VideoRepository(session, self.tenant_id).get(video_id)
            if video is not None:
                VideoRepository(session, self.tenant_id).update(
                    video,
                    status="ready",
                    progress=100,
                    duration_s=duration_s,
                    logs_key=logs_key,
                    clear_error=True,
                )
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(
                    job, status="completed", progress=100
                )
            EventRepository(session, self.tenant_id).append(
                "video.ready",
                entity="run",
                entity_id=str(run_id),
                payload=payload,
            )

    def _fail(
        self,
        video_id: int,
        job_id: int,
        error: str,
        *,
        run_id: int | None = None,
        logs: list[str] | None = None,
    ) -> None:
        logs_key = None
        if run_id is not None and logs:
            logs_key = self._save_logs(run_id, video_id, logs)
        with session_scope() as session:
            video = VideoRepository(session, self.tenant_id).get(video_id)
            if video is None:
                return
            run_id = run_id if run_id is not None else video.run_id
            VideoRepository(session, self.tenant_id).update(
                video, status="failed", error=error[:2000], logs_key=logs_key
            )
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(
                    job, status="failed", error=error[:2000]
                )
            EventRepository(session, self.tenant_id).append(
                "video.failed",
                entity="run",
                entity_id=str(run_id),
                payload={"video_id": video_id, "error": error[:500]},
            )

    def _key(self, run_id: int, video_id: int, name: str) -> str:
        return f"videos/{run_id}/{video_id}/{name}"

    def _save_logs(self, run_id: int, video_id: int, logs: list[str]) -> str | None:
        if not logs:
            return None
        key = self._key(run_id, video_id, "render.log")
        self.assets.put(key, "\n\n".join(logs).encode("utf-8"))
        return key
