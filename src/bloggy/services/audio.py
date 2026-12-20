"""Audio narration service: script generation, TTS jobs, cost cap and storage."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from bloggy.agents.narrator import NarratorError, narrator_system_prompt, run_narrator
from bloggy.agents.schemas import NarrationScript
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
    FigureRepository,
    JobRepository,
    ProfileRepository,
    PublicationRepository,
    RunRepository,
    VideoRepository,
    audio_to_dict,
    profile_to_dict,
)
from bloggy.core.secrets import default_tts_voice
from bloggy.core.telemetry import span
from bloggy.providers.tts import (
    TTSError,
    capabilities_for,
    get_tts_provider,
    verify_tts_voice,
)
from bloggy.services.export import display_markdown, figure_keys_in
from bloggy.services.id3 import tag_mp3
from bloggy.services.prompts import PromptStore
from bloggy.services.research import InvalidState, NotFound
from bloggy.video.renderer import probe_duration

log = logging.getLogger("bloggy.audio")


def _total_cost(
    agent_usage: dict[str, Any] | None, *, exclude: tuple[str, ...] = ()
) -> float:
    return sum(
        float((value or {}).get("cost_usd") or 0)
        for agent, value in (agent_usage or {}).items()
        if agent not in exclude
    )


class AudioService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        narrator: Callable[..., tuple[NarrationScript, dict]] | None = None,
        provider_factory: Callable[[str, Config], Any] | None = None,
        assets: LocalAssetStore | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.narrator = narrator or run_narrator
        self.provider_factory = provider_factory or get_tts_provider
        self.assets = assets or get_asset_store(self.config)
        self.prompts = PromptStore(tenant_id)
        self._lock = threading.Lock()

    # ---- public API -----------------------------------------------------

    def _downloadable(
        self, session, run_id: int
    ) -> tuple[str | None, str | None, str | None]:
        """Return (asset key, format, source) for the run's downloadable audio file."""
        audio = AudioRepository(session, self.tenant_id).latest_ready_for_run(run_id)
        if audio is not None and audio.audio_key:
            return audio.audio_key, audio.format or "mp3", "narration"
        # No standalone narration, but a ready video render may carry its synced
        # voice-over: that track is the run's downloadable audio.
        rows = VideoRepository(session, self.tenant_id).list_for_run(run_id)
        for row in rows:
            if row.status != "ready":
                continue
            candidate = row.audio_key or f"videos/{run_id}/{row.id}/audio.mp3"
            if self.assets.exists(candidate):
                return candidate, "mp3", "video"
        return None, None, None

    def get_audio(self, run_id: int) -> dict:
        with session_scope() as session:
            repo = AudioRepository(session, self.tenant_id)
            audio = repo.latest_for_run(run_id)
            latest = audio_to_dict(audio) if audio else None
            if audio is not None and latest is not None and not audio.audio_key:
                ready = repo.latest_ready_for_run(run_id)
                if ready is not None:
                    latest = {
                        **latest,
                        "has_audio": True,
                        "ready_id": ready.id,
                        # The downloadable file comes from the ready track, so report its
                        # format rather than the pending/failed row's.
                        "format": ready.format or latest.get("format"),
                        "duration_s": ready.duration_s,
                    }
            provider = (
                audio.provider
                if audio
                else (self.config.tts_provider or "elevenlabs")
            )
            if latest is not None and latest.get("has_audio"):
                download_format: str | None = latest.get("format") or "mp3"
                download_source: str | None = "narration"
            else:
                _, download_format, download_source = self._downloadable(session, run_id)
        try:
            capability = capabilities_for(provider)
            per_char = capability.per_char_cost
            formats = list(capability.formats)
        except ValueError:
            per_char = 0.0
            formats = ["mp3"]
        return {
            "audio": latest,
            "download_format": download_format,
            "download_source": download_source,
            "per_char_cost": per_char,
            "formats": formats,
            "cost_cap_usd": self.config.defaults.cost_cap_usd,
        }

    # The one line a voice preview speaks: enough to judge the voice, cheap to synthesize.
    PREVIEW_TEXT = "Hello. This is how your article will sound."

    def preview_voice(self, voice: str, provider: str | None = None) -> tuple[bytes, str]:
        """Synthesize a short sample so the editor can hear a voice before committing."""
        self._refresh_config()
        voice_id = (voice or "").strip()
        if not voice_id:
            raise ValueError("Pick a voice to preview.")
        provider_name = (
            (provider or "").strip()
            or (self.config.tts_provider or "").strip()
            or "elevenlabs"
        )
        client, matched, _ = verify_tts_voice(
            provider_name,
            voice_id,
            config=self.config,
            provider_factory=self.provider_factory,
        )
        result = client.synthesize(self.PREVIEW_TEXT, matched.id, "mp3")
        return result.audio, result.format or "mp3"

    def _refresh_config(self) -> None:
        if self._config_is_default:
            self.config = load_config()

    def generate_script(
        self,
        run_id: int,
        *,
        provider: str | None = None,
        voice: str | None = None,
    ) -> dict:
        self._refresh_config()
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before writing a narration script.")
            repo = AudioRepository(session, self.tenant_id)
            if repo.active_for_run(run_id) is not None:
                raise InvalidState("An audio job is already running for this run.")
            audio = repo.create(
                run_id,
                article.id,
                provider=provider or load_config().tts_provider or "elevenlabs",
                voice=voice or self._default_voice(provider),
            )
            repo.update(audio, status="scripting")
            job = JobRepository(session, self.tenant_id).create(
                "audio.script", {"audio_id": audio.id, "run_id": run_id}
            )
            EventRepository(session, self.tenant_id).append(
                "audio.script_queued",
                entity="run",
                entity_id=str(run_id),
                payload={"audio_id": audio.id},
            )
            result = audio_to_dict(audio)
            audio_id, job_id = audio.id, job.id
        thread = threading.Thread(
            target=self._script_safe, args=(audio_id, job_id), daemon=True
        )
        thread.start()
        return result

    def update_script(self, run_id: int, script: str) -> dict:
        script = script.strip()
        if not script:
            raise ValueError("Script cannot be empty.")
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before editing a narration script.")
            repo = AudioRepository(session, self.tenant_id)
            audio = repo.latest_for_run(run_id)
            if audio is None:
                audio = repo.create(
                    run_id,
                    article.id,
                    provider=load_config().tts_provider or "elevenlabs",
                    voice=self._default_voice(None),
                    script=script,
                )
            if audio.status in ("queued", "synthesizing", "scripting"):
                raise InvalidState("Wait for the audio job to finish before editing the script.")
            if audio.audio_key or audio.status == "ready":
                # Keep the finished track playable; the edit becomes a new script draft.
                audio = repo.create(
                    run_id,
                    article.id,
                    provider=audio.provider,
                    voice=audio.voice,
                    script=script,
                )
            repo.update(
                audio,
                script=script,
                chars=len(script),
                status="script_ready",
                error=None,
            )
            EventRepository(session, self.tenant_id).append(
                "audio.script_updated",
                entity="run",
                entity_id=str(run_id),
                payload={"audio_id": audio.id, "chars": len(script)},
            )
            return audio_to_dict(audio)

    def start_synthesis(
        self,
        run_id: int,
        *,
        provider: str | None = None,
        voice: str | None = None,
        script: str | None = None,
        fmt: str = "mp3",
    ) -> dict:
        self._refresh_config()
        if fmt not in ("mp3", "wav"):
            raise ValueError("format must be 'mp3' or 'wav'")
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before synthesizing audio.")
            repo = AudioRepository(session, self.tenant_id)
            if repo.active_for_run(run_id) is not None:
                raise InvalidState("An audio job is already running for this run.")
            latest = repo.latest_for_run(run_id)
            resolved_provider = (
                provider
                or (latest.provider if latest else None)
                or load_config().tts_provider
                or "elevenlabs"
            )
            resolved_voice = (
                voice
                or (latest.voice if latest else None)
                or self._default_voice(resolved_provider)
            )
            if not resolved_voice:
                raise ValueError(
                    "No voice id configured. Pass --voice or set tts_voice in `bloggy init`."
                )
            capability = capabilities_for(resolved_provider)
            if capability.cloning and not self.config.voice_consent:
                raise InvalidState(
                    "Voice synthesis needs explicit consent. Run "
                    "`bloggy init --voice-consent` to confirm the voice is yours or licensed."
                )
            script_text = (
                script.strip()
                if script is not None
                else ((latest.script if latest else "") or "").strip()
            )
            estimated_chars = (
                len(script_text)
                if script_text
                else max(1000, len(article.markdown.split()) * 6)
            )
            estimated_cost = estimated_chars * capability.per_char_cost
            spent = _total_cost(run.agent_usage, exclude=("refiner",))
            cap = self.config.defaults.cost_cap_usd
            if spent + estimated_cost > cap:
                raise InvalidState(
                    f"Estimated narration ${estimated_cost:.2f} would exceed the "
                    f"${cap:.2f} cost cap (spent ${spent:.2f})."
                )
            audio = repo.create(
                run_id,
                article.id,
                provider=resolved_provider,
                voice=resolved_voice,
                script=script_text,
                fmt=fmt,
            )
            repo.update(audio, status="queued")
            job = JobRepository(session, self.tenant_id).create(
                "audio.synthesize", {"audio_id": audio.id, "run_id": run_id}
            )
            EventRepository(session, self.tenant_id).append(
                "audio.queued",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "audio_id": audio.id,
                    "provider": resolved_provider,
                    "chars": estimated_chars,
                    "estimated_cost_usd": round(estimated_cost, 6),
                },
            )
            result = audio_to_dict(audio)
            audio_id, job_id = audio.id, job.id
        thread = threading.Thread(
            target=self._synthesize_safe, args=(audio_id, job_id), daemon=True
        )
        thread.start()
        return result

    def file_path(self, run_id: int) -> tuple[str, str]:
        with session_scope() as session:
            key, fmt, _ = self._downloadable(session, run_id)
        if key is None:
            raise NotFound(f"No audio for run {run_id}")
        if not self.assets.exists(key):
            raise NotFound(f"No audio file for run {run_id}")
        media_type = "audio/mpeg" if fmt == "mp3" else "audio/wav"
        return self.assets.location(key), media_type

    @staticmethod
    def _default_voice(provider: str | None) -> str:
        """The voice for a new narration: config's tts_voice, else ELEVENLABS_VOICE_ID."""
        config = load_config()
        return default_tts_voice(provider or config.tts_provider, config.tts_voice)

    def download(self, run_id: int) -> tuple[bytes, str, str]:
        """The run's audio file as a ready podcast episode: (bytes, media type, format).

        An MP3 gets ID3 tags: the article title, the author or publication, the summary,
        the live post's link and the article's first figure (or the video still) as cover
        art. A WAV file is returned as it is.
        """
        cover: bytes | None = None
        cover_mime = "image/png"
        with session_scope() as session:
            key, fmt, _ = self._downloadable(session, run_id)
            if key is None or not self.assets.exists(key):
                raise NotFound(f"No audio for run {run_id}")
            with self.assets.open(key) as handle:
                data = handle.read()
            if fmt != "mp3":
                return data, "audio/wav", fmt or "wav"
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            profile = ProfileRepository(session, self.tenant_id).get()
            pub = PublicationRepository(session, self.tenant_id).latest_wordpress_for_run(
                run_id
            )
            live_url = pub.url if pub is not None and pub.status == "published" else ""
            figures = {
                row.key: row
                for row in FigureRepository(session, self.tenant_id).list_for_run(run_id)
                if row.status == "ready" and row.asset_key
            }
            cover_key = ""
            for fig_key in figure_keys_in(article.markdown if article else ""):
                row = figures.get(fig_key)
                if row is not None and row.asset_key.rsplit(".", 1)[-1].lower() in (
                    "png",
                    "jpg",
                    "jpeg",
                ):
                    cover_key = row.asset_key
                    break
            if not cover_key:
                video = VideoRepository(session, self.tenant_id).latest_ready_for_run(run_id)
                cover_key = (video.thumbnail_key or "") if video is not None else ""
            if cover_key and self.assets.exists(cover_key):
                with self.assets.open(cover_key) as handle:
                    cover = handle.read()
                if cover_key.lower().endswith((".jpg", ".jpeg")):
                    cover_mime = "image/jpeg"
            title = article.title if article else ""
            summary = (article.summary or "") if article else ""
            author = (profile.name or "") if profile else ""
            publisher = (profile.publisher or "") if profile else ""
            created = article.created_at if article else None
        tagged = tag_mp3(
            data,
            title=title,
            artist=author or publisher,
            album=publisher or author,
            comment=summary,
            url=live_url or "",
            year=str(created.year) if created else "",
            cover=cover,
            cover_mime=cover_mime,
        )
        return tagged, "audio/mpeg", "mp3"

    def recover_incomplete(self) -> int:
        with session_scope() as session:
            rows = AudioRepository(session, self.tenant_id).incomplete()
            for audio in rows:
                AudioRepository(session, self.tenant_id).update(
                    audio,
                    status="failed",
                    error="Audio job interrupted when the daemon restarted.",
                )
                EventRepository(session, self.tenant_id).append(
                    "audio.failed",
                    entity="run",
                    entity_id=str(audio.run_id),
                    payload={"audio_id": audio.id, "error": audio.error},
                )
            return len(rows)

    # ---- workers --------------------------------------------------------

    def _script_safe(self, audio_id: int, job_id: int) -> None:
        with span("audio.script", audio_id=audio_id):
            try:
                self._script(audio_id, job_id)
            except Exception:  # noqa: BLE001
                log.exception("Narration script %s failed", audio_id)
                self._fail(audio_id, job_id, "Unexpected script error.")

    def _synthesize_safe(self, audio_id: int, job_id: int) -> None:
        with span("audio.synthesize", audio_id=audio_id):
            try:
                self._synthesize(audio_id, job_id)
            except Exception:  # noqa: BLE001
                log.exception("Audio synthesis %s failed", audio_id)
                self._fail(audio_id, job_id, "Unexpected synthesis error.")

    def _generate_script_text(self, run_id: int) -> tuple[str, dict]:
        with session_scope() as session:
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            profile = ProfileRepository(session, self.tenant_id).get()
            profile_dict = profile_to_dict(profile) if profile else None
            article_dict = {
                "title": article.title if article else "",
                "summary": article.summary if article else "",
                "markdown": display_markdown(article.markdown) if article else "",
            }
            category = article.category if article else ""
            tags = list(article.tags or []) if article else []
        # Narration notes teach the narrator: its learned fragments follow the article's scope.
        system_text, fragment_ids = self.prompts.assemble(
            narrator_system_prompt(profile_dict), "narrator", category, tags
        )
        script, usage = self.narrator(
            article=article_dict,
            profile=profile_dict,
            config=self.config,
            system_prompt=system_text,
        )
        text = script.script.strip() if hasattr(script, "script") else str(script).strip()
        return text, usage

    def _script(self, audio_id: int, job_id: int) -> None:
        with session_scope() as session:
            audio = AudioRepository(session, self.tenant_id).get(audio_id)
            if audio is None:
                return
            run_id = audio.run_id
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(job, status="running", progress=10)
        try:
            text, usage = self._generate_script_text(run_id)
            self._record_agent(run_id, "narrator", usage)
            with session_scope() as session:
                audio = AudioRepository(session, self.tenant_id).get(audio_id)
                if audio is not None:
                    AudioRepository(session, self.tenant_id).update(
                        audio,
                        script=text,
                        chars=len(text),
                        status="script_ready",
                        error=None,
                    )
                job = JobRepository(session, self.tenant_id).get(job_id)
                if job is not None:
                    JobRepository(session, self.tenant_id).update(
                        job, status="completed", progress=100
                    )
                EventRepository(session, self.tenant_id).append(
                    "audio.script_ready",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"audio_id": audio_id, "chars": len(text)},
                )
        except (NarratorError, Exception) as exc:  # noqa: BLE001
            self._fail(audio_id, job_id, str(exc))

    def _synthesize(self, audio_id: int, job_id: int) -> None:
        with session_scope() as session:
            audio = AudioRepository(session, self.tenant_id).get(audio_id)
            if audio is None:
                return
            run_id = audio.run_id
            script_text = audio.script.strip()
            AudioRepository(session, self.tenant_id).update(audio, status="synthesizing")
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(job, status="running", progress=15)
            EventRepository(session, self.tenant_id).append(
                "audio.started",
                entity="run",
                entity_id=str(run_id),
                payload={"audio_id": audio_id, "provider": audio.provider},
            )
        try:
            if not script_text:
                text, usage = self._generate_script_text(run_id)
                self._record_agent(run_id, "narrator", usage)
                script_text = text
                with session_scope() as session:
                    audio = AudioRepository(session, self.tenant_id).get(audio_id)
                    if audio is not None:
                        AudioRepository(session, self.tenant_id).update(
                            audio, script=text, chars=len(text)
                        )
                    EventRepository(session, self.tenant_id).append(
                        "audio.script_ready",
                        entity="run",
                        entity_id=str(run_id),
                        payload={"audio_id": audio_id, "chars": len(text)},
                    )
            with session_scope() as session:
                audio = AudioRepository(session, self.tenant_id).get(audio_id)
                if audio is None:
                    return
                provider_name, voice, fmt = audio.provider, audio.voice, audio.format
            actual_cost = len(script_text) * capabilities_for(provider_name).per_char_cost
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                spent = _total_cost(run.agent_usage, exclude=("refiner",)) if run else 0.0
            if spent + actual_cost > self.config.defaults.cost_cap_usd:
                raise TTSError(
                    f"Generated narration ${actual_cost:.2f} would exceed the "
                    f"${self.config.defaults.cost_cap_usd:.2f} cost cap "
                    f"(spent ${spent:.2f})."
                )
            provider = self.provider_factory(provider_name, self.config)
            result = provider.synthesize(script_text, voice, fmt)
            key = f"audio/{run_id}/{audio_id}/narration.{fmt}"
            self.assets.put(key, result.audio)
            self._record_agent(
                run_id,
                "audio",
                {
                    "cost_usd": float(result.cost_usd),
                    "total_tokens": 0,
                    "chars": result.chars or len(script_text),
                },
            )
            duration = result.duration_s
            if duration is None:
                with self.assets.open(key) as handle:
                    tmp = handle.read()
                import tempfile
                from pathlib import Path

                with tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / f"narration.{fmt}"
                    path.write_bytes(tmp)
                    duration = probe_duration(path)
            chars = result.chars or len(script_text)
            with session_scope() as session:
                audio = AudioRepository(session, self.tenant_id).get(audio_id)
                if audio is not None:
                    AudioRepository(session, self.tenant_id).update(
                        audio,
                        status="ready",
                        audio_key=key,
                        duration_s=duration,
                        chars=chars,
                        cost_usd=float(result.cost_usd),
                        error=None,
                    )
                job = JobRepository(session, self.tenant_id).get(job_id)
                if job is not None:
                    JobRepository(session, self.tenant_id).update(
                        job, status="completed", progress=100
                    )
                EventRepository(session, self.tenant_id).append(
                    "audio.ready",
                    entity="run",
                    entity_id=str(run_id),
                    payload={
                        "audio_id": audio_id,
                        "duration_s": duration,
                        "cost_usd": float(result.cost_usd),
                    },
                )
        except (TTSError, Exception) as exc:  # noqa: BLE001
            self._fail(audio_id, job_id, str(exc))

    def _record_agent(self, run_id: int, agent: str, usage: dict[str, Any]) -> None:
        with USAGE_LOCK, session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                return
            agent_usage = dict(run.agent_usage or {})
            agent_usage[agent] = jsonable(merge_usage(agent_usage.get(agent), usage))
            RunRepository(session, self.tenant_id).update(
                run,
                agent_usage=jsonable(agent_usage),
                usage=jsonable(merge_usage(*agent_usage.values())),
            )

    def _fail(self, audio_id: int, job_id: int, error: str) -> None:
        with session_scope() as session:
            audio = AudioRepository(session, self.tenant_id).get(audio_id)
            if audio is None:
                return
            AudioRepository(session, self.tenant_id).update(
                audio, status="failed", error=error[:2000]
            )
            job = JobRepository(session, self.tenant_id).get(job_id)
            if job is not None:
                JobRepository(session, self.tenant_id).update(
                    job, status="failed", error=error[:2000]
                )
            EventRepository(session, self.tenant_id).append(
                "audio.failed",
                entity="run",
                entity_id=str(audio.run_id),
                payload={"audio_id": audio_id, "error": error[:500]},
            )
