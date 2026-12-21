"""Video rendering service: jobs, progress events, cancel and graceful failure."""

from __future__ import annotations

import logging
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from bloggy.agents.usage import USAGE_LOCK, merge_usage
from bloggy.core.assets import LocalAssetStore, get_asset_store
from bloggy.core.config import Config, load_config
from bloggy.core.db import session_scope
from bloggy.core.jsonutil import jsonable
from bloggy.core.models import DEFAULT_TENANT
from bloggy.core.repositories import (
    ArticleRepository,
    AudioRepository,
    EventRepository,
    JobRepository,
    RunRepository,
    VideoRepository,
    video_to_dict,
)
from bloggy.core.telemetry import span
from bloggy.providers.tts import (
    TTSError,
    capabilities_for,
    get_tts_provider,
    resolve_connected_tts_provider,
    verify_tts_voice,
)
from bloggy.services.research import InvalidState, NotFound
from bloggy.video.compiler import compile_storyboard
from bloggy.video.renderer import (
    ManimRenderer,
    RenderCancelled,
    RenderError,
    RenderOutput,
    build_synced_audio_track,
    extract_thumbnail,
    mux_audio_into_video,
    probe_duration,
    tex_available,
)
from bloggy.video.storyboard import (
    MIN_SCENE_SECONDS,
    SCENE_TAIL_PAD_SECONDS,
    TITLE_DURATION_SECONDS,
    StoryboardError,
    clean_narration_for_tts,
    estimate_duration,
    render_srt,
    validate_storyboard,
)

log = logging.getLogger("bloggy.video")


class VideoService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        renderer: Any | None = None,
        assets: LocalAssetStore | None = None,
        tts_factory: Callable[[str, Config], Any] | None = None,
        audio_builder: Callable[[list[tuple[Path, float, float]], float, Path], Path]
        | None = None,
        audio_muxer: Callable[[Path, Path, Path], Path] | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.renderer = renderer or ManimRenderer()
        self.assets = assets or get_asset_store(self.config)
        self._custom_tts_factory = tts_factory is not None
        self.tts_factory = tts_factory or get_tts_provider
        self.audio_builder = audio_builder or build_synced_audio_track
        self.audio_muxer = audio_muxer or mux_audio_into_video
        self._cancel_events: dict[int, threading.Event] = {}
        self._lock = threading.Lock()
        self._render_sem = threading.BoundedSemaphore(1)

    # ---- public API -----------------------------------------------------

    def start_render(
        self,
        run_id: int,
        quality: str = "final",
        *,
        include_audio: bool | None = False,
        tts_provider: str | None = None,
        voice_id: str | None = None,
    ) -> dict:
        """Queue a render.

        ``include_audio=None`` means auto: voice and video go hand in hand, so when the run
        already has ready article narration the render syncs a voice-over in that same voice,
        and a run whose post format is video gets a voice-over in the default voice.
        If pairing is not possible (no TTS connected, no consent, over the cost cap), auto mode
        falls back to a silent render and reports why in ``audio_skipped_reason``.
        """
        if self._config_is_default:
            self.config = load_config()
        if quality not in ("draft", "final"):
            raise ValueError("quality must be 'draft' or 'final'")
        resolved_provider: str | None = None
        resolved_voice: str | None = None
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
            audio_repo = AudioRepository(session, self.tenant_id)
            latest_audio = audio_repo.latest_for_run(run_id)
            latest_audio_voice = latest_audio.voice if latest_audio else ""
            ready_audio = audio_repo.latest_ready_for_run(run_id)
            narration_voice = (ready_audio.voice or "").strip() if ready_audio else ""
            narration_provider = (ready_audio.provider or "").strip() if ready_audio else ""
            # A video post carries its own voice-over, so it is voiced even before narration.
            video_post = (run.config or {}).get("post_format") == "video"
            spent = sum(
                float((val or {}).get("cost_usd") or 0)
                for agent, val in (run.agent_usage or {}).items()
                if agent != "refiner"
            )
            video_repo = VideoRepository(session, self.tenant_id)
            active = video_repo.active_for_run(run_id)
            if active is not None:
                raise InvalidState(f"Video {active.id} is already rendering for this run.")

        auto_audio = include_audio is None
        audio_skipped_reason: str | None = None
        if auto_audio:
            include_audio = bool(narration_voice) or video_post
            if include_audio and not tts_provider and narration_provider:
                tts_provider = narration_provider
            if include_audio and not (voice_id or "").strip():
                voice_id = narration_voice
        if include_audio:
            try:
                try:
                    resolved_provider = resolve_connected_tts_provider(
                        self.config,
                        tts_provider,
                        require_key=not self._custom_tts_factory,
                    )
                except TTSError as exc:
                    raise InvalidState(str(exc)) from exc
                capability = capabilities_for(resolved_provider)
                if capability.cloning and not self.config.voice_consent:
                    raise InvalidState(
                        "Voice synthesis needs explicit consent before attaching audio to video. "
                        "Run `bloggy init --voice-consent` or enable voice consent in Connectors."
                    )
                from bloggy.core.secrets import default_tts_voice

                candidate_voice = (
                    (voice_id or "").strip()
                    or default_tts_voice(resolved_provider, self.config.tts_voice)
                    or (latest_audio_voice or "").strip()
                )
                try:
                    _, matched_voice, _ = verify_tts_voice(
                        resolved_provider,
                        candidate_voice,
                        config=self.config,
                        provider_factory=self.tts_factory,
                    )
                except TTSError as exc:
                    raise InvalidState(str(exc)) from exc
                resolved_voice = matched_voice.id
                total_chars = sum(
                    len(clean_narration_for_tts(scene.get("narration") or ""))
                    for scene in storyboard["scenes"]
                )
                if total_chars <= 0:
                    raise ValueError(
                        "Cannot attach audio to video: storyboard scenes have no narration text."
                    )
                estimated_cost = total_chars * capability.per_char_cost
                cap = self.config.defaults.cost_cap_usd
                if spent + estimated_cost > cap:
                    raise InvalidState(
                        f"Estimated synced narration ${estimated_cost:.2f} would exceed the "
                        f"${cap:.2f} cost cap (spent ${spent:.2f})."
                    )
            except Exception as exc:  # noqa: BLE001 - auto pairing must not break a silent render
                if not auto_audio:
                    raise
                include_audio = False
                resolved_provider = None
                resolved_voice = None
                audio_skipped_reason = str(exc) or exc.__class__.__name__

        with session_scope() as session:
            article_repo = ArticleRepository(session, self.tenant_id)
            article = article_repo.get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before rendering a video.")
            # Storing the normalized storyboard is bookkeeping, not an edit to the article:
            # touching it would mark narration and earlier renders as out of date.
            article_repo.update(article, storyboard=storyboard, touch=False)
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
            job_payload: dict[str, Any] = {
                "video_id": video.id,
                "run_id": run_id,
                "quality": quality,
                "include_audio": bool(include_audio),
            }
            if include_audio:
                job_payload["tts_provider"] = resolved_provider
                job_payload["voice_id"] = resolved_voice
            job = JobRepository(session, self.tenant_id).create("video.render", job_payload)
            EventRepository(session, self.tenant_id).append(
                "video.queued",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "video_id": video.id,
                    "quality": quality,
                    "scenes": len(storyboard["scenes"]),
                    "include_audio": bool(include_audio),
                    "voice_id": resolved_voice,
                },
            )
            result = {
                **video_to_dict(video),
                "include_audio": bool(include_audio),
                "voice_id": resolved_voice,
                "audio_auto": auto_audio,
                "audio_skipped_reason": audio_skipped_reason,
            }
            video_id, job_id = video.id, job.id
        audio_opts = (
            {"provider": resolved_provider, "voice_id": resolved_voice}
            if include_audio and resolved_provider and resolved_voice
            else None
        )
        self._cancel_events[video_id] = threading.Event()
        thread = threading.Thread(
            target=self._render_bounded,
            args=(video_id, job_id, audio_opts),
            daemon=True,
        )
        thread.start()
        return result

    def _render_bounded(
        self,
        video_id: int,
        job_id: int,
        audio_opts: dict[str, str] | None = None,
    ) -> None:
        with self._render_sem:
            self._render_safe(video_id, job_id, audio_opts)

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
            "subtitles": "application/x-subrip; charset=utf-8",
            "audio": "audio/mpeg",
        }
        if kind not in media_types:
            raise ValueError("Unknown video file kind")
        if kind == "audio":
            with session_scope() as session:
                rows = VideoRepository(session, self.tenant_id).list_for_run(run_id)
                for row in rows:
                    audio_key = self._key(run_id, row.id, "audio.mp3")
                    if self.assets.exists(audio_key):
                        return self.assets.location(audio_key), media_types[kind]
            raise NotFound(f"No synced audio file for run {run_id}")
        if kind == "subtitles":
            with session_scope() as session:
                rows = VideoRepository(session, self.tenant_id).list_for_run(run_id)
                for row in rows:
                    srt_key = self._key(run_id, row.id, "subtitles.srt")
                    if self.assets.exists(srt_key):
                        return self.assets.location(srt_key), media_types[kind]
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if article is None:
                    raise NotFound(f"Run {run_id} has no article yet")
                srt = render_srt(article.storyboard or {})
                if not srt:
                    raise NotFound(f"No subtitles available for run {run_id}")
                fallback_key = f"videos/{run_id}/subtitles.srt"
                self.assets.put(fallback_key, srt.encode("utf-8"))
                return self.assets.location(fallback_key), media_types[kind]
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

    def backfill_legacy_audio(self) -> int:
        """Link ready renders made before audio_key existed to their synced track on disk."""
        updated = 0
        with session_scope() as session:
            repo = VideoRepository(session, self.tenant_id)
            for video in repo.ready_without_audio_key():
                legacy_key = self._key(video.run_id, video.id, "audio.mp3")
                if self.assets.exists(legacy_key):
                    repo.update(video, audio_key=legacy_key)
                    updated += 1
        return updated

    # ---- worker ---------------------------------------------------------

    def _render_safe(
        self,
        video_id: int,
        job_id: int,
        audio_opts: dict[str, str] | None = None,
    ) -> None:
        with span("video.render", video_id=video_id):
            try:
                self._render(video_id, job_id, audio_opts)
            except Exception:  # noqa: BLE001 - never let a worker thread die silently
                log.exception("Video render %s failed unexpectedly", video_id)
                self._fail(video_id, job_id, "Unexpected render error.")

    def _synthesize_synced_audio(
        self,
        run_id: int,
        video_id: int,
        storyboard: dict[str, Any],
        *,
        provider_name: str,
        voice_id: str,
        work_dir: Path,
        cancel_event: threading.Event,
    ) -> tuple[dict[str, Any], Path]:
        """Synthesize per-scene narration clips and align scene durations to exact audio."""
        tts = self.tts_factory(provider_name, self.config)
        cursor = TITLE_DURATION_SECONDS if storyboard.get("title") else 0.0
        clips: list[tuple[Path, float, float]] = []
        total_cost = 0.0
        total_chars = 0

        for idx, scene in enumerate(storyboard["scenes"]):
            if cancel_event.is_set():
                raise RenderCancelled("Render cancelled.")
            spoken = clean_narration_for_tts(scene.get("narration") or "")
            if not spoken:
                scene_dur = float(scene.get("duration") or MIN_SCENE_SECONDS)
                scene["audio_start_s"] = round(cursor, 3)
                cursor += scene_dur
                continue
            tts_result = tts.synthesize(spoken, voice_id, "mp3")
            clip_ext = tts_result.format or "mp3"
            clip_path = work_dir / f"scene_{idx:02d}.{clip_ext}"
            clip_path.write_bytes(tts_result.audio)
            clip_dur = tts_result.duration_s
            if clip_dur is None:
                clip_dur = probe_duration(clip_path)
            if clip_dur is None or clip_dur <= 0:
                clip_dur = estimate_duration(spoken, scene.get("visual") or "")
            clip_dur = round(float(clip_dur), 3)
            scene_dur = round(max(MIN_SCENE_SECONDS, clip_dur + SCENE_TAIL_PAD_SECONDS), 3)
            scene["audio_start_s"] = round(cursor, 3)
            scene["audio_duration_s"] = clip_dur
            scene["duration"] = scene_dur
            clips.append((clip_path, round(cursor, 3), scene_dur))
            cursor += scene_dur
            total_cost += float(tts_result.cost_usd or 0.0)
            total_chars += int(tts_result.chars or len(spoken))

        if not clips:
            raise RenderError("No narrated scenes available to synthesize synced audio.")

        synced_path = work_dir / "audio.mp3"
        self.audio_builder(clips, round(cursor, 3), synced_path)
        audio_key = self._key(run_id, video_id, "audio.mp3")
        self.assets.put(audio_key, synced_path.read_bytes())

        if total_cost > 0 or total_chars > 0:
            with USAGE_LOCK, session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None:
                    agent_usage = dict(run.agent_usage or {})
                    agent_usage["video_audio"] = jsonable(
                        merge_usage(
                            agent_usage.get("video_audio"),
                            {
                                "cost_usd": round(total_cost, 6),
                                "total_tokens": 0,
                                "chars": total_chars,
                            },
                        )
                    )
                    RunRepository(session, self.tenant_id).update(
                        run,
                        agent_usage=jsonable(agent_usage),
                        usage=jsonable(merge_usage(*agent_usage.values())),
                    )
        return storyboard, synced_path

    def _render(
        self,
        video_id: int,
        job_id: int,
        audio_opts: dict[str, str] | None = None,
    ) -> None:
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
        synced_audio_path: Path | None = None
        try:
            storyboard = validate_storyboard(
                article_storyboard, fallback_title=article_title
            )
            if audio_opts:
                self._stage(run_id, video_id, job_id, 10, "Synthesizing synced scene audio")
                audio_work_dir = Path(tempfile.mkdtemp(prefix=f"video-audio-{video_id}-"))
                work_dirs.append(audio_work_dir)
                storyboard, synced_audio_path = self._synthesize_synced_audio(
                    run_id,
                    video_id,
                    storyboard,
                    provider_name=audio_opts["provider"],
                    voice_id=audio_opts["voice_id"],
                    work_dir=audio_work_dir,
                    cancel_event=cancel_event,
                )
                logs.append(
                    f"[audio]\nSynced {len(storyboard['scenes'])} scenes with "
                    f"{audio_opts['provider']}:{audio_opts['voice_id']}"
                )
            with session_scope() as session:
                article_repo = ArticleRepository(session, self.tenant_id)
                article = article_repo.get_for_run(run_id)
                if article is not None:
                    # Synced timings, not an edit: the voiced render must not call itself stale.
                    article_repo.update(article, storyboard=storyboard, touch=False)
                if synced_audio_path is not None:
                    video = VideoRepository(session, self.tenant_id).get(video_id)
                    if video is not None:
                        VideoRepository(session, self.tenant_id).update(
                            video, audio_key=self._key(run_id, video_id, "audio.mp3")
                        )
            compiled = compile_storyboard(
                storyboard, title=article_title, use_tex=tex_available()
            )
            source_key = self._key(run_id, video_id, "scene.py")
            self.assets.put(source_key, compiled.source.encode("utf-8"))
            srt_text = render_srt(storyboard)
            if srt_text:
                srt_key = self._key(run_id, video_id, "subtitles.srt")
                self.assets.put(srt_key, srt_text.encode("utf-8"))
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
            draft_media = draft_output.path
            if synced_audio_path is not None:
                muxed_draft = draft_output.path.parent / "preview_synced.mp4"
                draft_media = self.audio_muxer(draft_output.path, synced_audio_path, muxed_draft)
            preview_key = self._key(run_id, video_id, "preview.mp4")
            self.assets.put(preview_key, draft_media.read_bytes())
            with session_scope() as session:
                video = VideoRepository(session, self.tenant_id).get(video_id)
                if video is not None:
                    VideoRepository(session, self.tenant_id).update(
                        video, preview_key=preview_key
                    )
            if quality == "draft":
                duration = probe_duration(draft_media) or compiled.duration_s
                logs_key = self._save_logs(run_id, video_id, logs)
                self._finish(
                    run_id,
                    video_id,
                    job_id,
                    duration_s=duration,
                    logs_key=logs_key,
                    payload={
                        "video_id": video_id,
                        "quality": "draft",
                        "has_audio": synced_audio_path is not None,
                    },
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
            final_media = final_output.path
            if synced_audio_path is not None:
                muxed_final = final_output.path.parent / "final_synced.mp4"
                final_media = self.audio_muxer(final_output.path, synced_audio_path, muxed_final)
            final_key = self._key(run_id, video_id, "final.mp4")
            self.assets.put(final_key, final_media.read_bytes())
            thumbnail_key = None
            with tempfile.TemporaryDirectory() as tmp:
                thumb_path = Path(tmp) / "thumbnail.png"
                if extract_thumbnail(final_media, thumb_path):
                    thumbnail_key = self._key(run_id, video_id, "thumbnail.png")
                    self.assets.put(thumbnail_key, thumb_path.read_bytes())
            duration = probe_duration(final_media) or compiled.duration_s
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
                    "has_audio": synced_audio_path is not None,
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
