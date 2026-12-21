"""HTTP API for the Bloggy daemon."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from bloggy.api.deps import (
    get_audio_service,
    get_figure_service,
    get_performance_service,
    get_research_service,
    get_session,
    get_telegram_service,
    get_video_service,
    require_auth,
)
from bloggy.core.assets import get_asset_store
from bloggy.core.config import ensure_home, load_config, save_config
from bloggy.core.db import get_engine, session_scope
from bloggy.core.feedback_taxonomy import list_feedback_categories
from bloggy.core.repositories import (
    ArticleRepository,
    EventRepository,
    ProfileRepository,
    event_to_dict,
    profile_to_dict,
)
from bloggy.core.secrets import get_key
from bloggy.services.audio import AudioService
from bloggy.services.figures import FigureService
from bloggy.services.performance import PerformanceService
from bloggy.services.research import (
    InvalidState,
    NotFound,
    ResearchService,
    error_message,
)
from bloggy.services.telegram import TelegramService
from bloggy.services.training import build_dataset
from bloggy.services.video import VideoService

log = logging.getLogger("bloggy.api")
router = APIRouter()
STARTED_AT = time.time()
API_VERSION = "0.1.0"


class ProfileUpdate(BaseModel):
    name: str | None = None
    about: str | None = None
    interests: list[str] | None = None
    audience: str | None = None
    website: str | None = None
    publisher: str | None = None
    tone: str | None = None


class PingRequest(BaseModel):
    message: str = "hello"


class RunCreate(BaseModel):
    topic: str
    references: list[str] = Field(default_factory=list)
    direct_draft: bool = False


class BriefScopesUpdate(BaseModel):
    category: str | None = None
    tags: list[str] | None = None


class ResearchVerdict(BaseModel):
    categories: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    comment: str | None = None


class SourceUpdate(BaseModel):
    status: str
    note: str | None = None
    categories: list[str] = Field(default_factory=list)


class VideoRenderRequest(BaseModel):
    quality: str = "final"
    # None = auto: pair the render with the run's narration voice when one is ready.
    include_audio: bool | None = None
    tts_provider: str | None = None
    voice_id: str | None = None


class AudioScriptRequest(BaseModel):
    provider: str | None = None
    voice: str | None = None


class AudioScriptUpdate(BaseModel):
    script: str


class AudioRenderRequest(BaseModel):
    provider: str | None = None
    voice: str | None = None
    script: str | None = None
    format: str = "mp3"


class TrainExportRequest(BaseModel):
    format: str = "jsonl"
    status: str = "approved"


class FragmentCreateRequest(BaseModel):
    agent_role: str = "drafter"
    text: str
    scope_type: str = "global"
    scope_value: str = ""


class FragmentEditRequest(BaseModel):
    text: str


class WordPressConnectRequest(BaseModel):
    url: str | None = None
    username: str | None = None
    app_password: str | None = None
    mode: str = "rest"
    path: str | None = None
    ssh: str | None = None
    # REST credentials are checked against the site before they are saved.
    verify: bool = True


class PublishRequest(BaseModel):
    target: str = "wordpress"
    mode: str = "draft"
    url: str | None = None
    # None: the narration player goes on top unless a voiced video on top already carries it.
    include_audio: bool | None = None
    include_video: bool = False
    # With mode "schedule": when WordPress should publish the post (ISO 8601; UTC if no zone).
    publish_at: datetime | None = None
    # "video" (voiced video on top), "audio" (narration player on top) or "text". Overrides
    # the include flags and is remembered on the run; omitted, the run's saved format applies.
    post_format: str | None = None


class ArticleEditRequest(BaseModel):
    # The article as the editor sees it: Markdown without section markers or the storyboard.
    markdown: str
    title: str | None = None
    # What they changed and why; it teaches the drafter. Blank: Bloggy summarises the edit.
    note: str = ""


class PostFormatRequest(BaseModel):
    # "video", "audio" or "text"; null clears the choice so Bloggy suggests one again.
    post_format: str | None = None


class ElevenLabsConnectRequest(BaseModel):
    api_key: str = ""
    voice: str | None = None
    # Use ELEVENLABS_API_KEY straight from a .env file instead of pasting a key.
    from_dotenv: bool = False


class MetricsRequest(BaseModel):
    views: int = 0
    clicks: int = 0
    impressions: int = 0
    ctr: float | None = None
    avg_position: float | None = None
    refresh: bool = False


class FeedbackCreate(BaseModel):
    run_id: int
    target_type: str = "article"
    target_id: str | None = None
    verdict: str = "note"
    categories: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    quote: str = ""
    section: str | None = None
    comment: str = ""
    run_ids: list[int] | None = None


class CombinedResearchFeedbackCreate(BaseModel):
    run_ids: list[int]
    verdict: str = "note"
    categories: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    comment: str = ""


class CheckoutRequest(BaseModel):
    commit_id: int


class TagRequest(BaseModel):
    commit_id: int
    name: str


class RefineRequest(BaseModel):
    run_id: int


def _service_error(exc: Exception) -> None:
    if isinstance(exc, (NotFound, LookupError)):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, InvalidState):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    message = error_message(exc)
    if message.startswith("Unexpected error:"):
        log.exception("Unexpected API error")
        raise HTTPException(
            status_code=500, detail="Unexpected server error; see ~/.bloggy/daemon.log."
        ) from exc
    raise HTTPException(status_code=400, detail=message) from exc


@router.get("/health")
def health() -> dict[str, Any]:
    engine = get_engine()
    return {
        "status": "ok",
        "app": "bloggy",
        "version": API_VERSION,
        "uptime_seconds": round(time.time() - STARTED_AT, 1),
        "database": engine.dialect.name,
    }


@router.get("/api/v1/config")
def read_config(tenant: str = Depends(require_auth)) -> dict[str, Any]:
    config = load_config()
    return {
        "provider": config.provider,
        "model": config.model,
        "search_provider": config.search_provider,
        "decision_model": config.decision_model,
        "decision_model_ready": bool(config.decision_model and get_key("openrouter")),
        "defaults": config.defaults.model_dump(),
        "voice_consent": config.voice_consent,
        "database": get_engine().dialect.name,
        "tenant": tenant,
    }


class VoiceConsentUpdate(BaseModel):
    consent: bool


class TTSVoiceUpdate(BaseModel):
    voice: str


@router.post("/api/v1/config/voice-consent")
def set_voice_consent(
    body: VoiceConsentUpdate, tenant: str = Depends(require_auth)
) -> dict[str, Any]:
    config = load_config()
    config.voice_consent = body.consent
    save_config(config)
    return {"voice_consent": config.voice_consent}


@router.get("/api/v1/profile")
def get_profile(
    session: Session = Depends(get_session), tenant: str = Depends(require_auth)
) -> dict[str, Any]:
    profile = ProfileRepository(session, tenant).get()
    if profile is None:
        return {"name": "", "about": "", "interests": [], "audience": "", "tone": ""}
    return profile_to_dict(profile)


@router.put("/api/v1/profile")
def update_profile(
    body: ProfileUpdate,
    session: Session = Depends(get_session),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    profile = ProfileRepository(session, tenant).upsert(**body.model_dump(exclude_none=True))
    EventRepository(session, tenant).append(
        "profile.updated", entity="profile", entity_id=str(profile.id)
    )
    return profile_to_dict(profile)


@router.get("/api/v1/events/recent")
def recent_events(
    after: int = 0,
    limit: int = 100,
    latest: bool = False,
    session: Session = Depends(get_session),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    repo = EventRepository(session, tenant)
    events = (
        repo.latest(limit=min(limit, 500))
        if latest
        else repo.since(after, limit=min(limit, 500))
    )
    return {"events": [event_to_dict(e) for e in events]}


@router.post("/api/v1/ping")
def ping(
    body: PingRequest,
    session: Session = Depends(get_session),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    event = EventRepository(session, tenant).append(
        "ping", entity="system", payload={"message": body.message}
    )
    return event_to_dict(event)


def _asset_response(
    location: str,
    media_type: str,
    *,
    filename: str | None = None,
    disposition: str = "inline",
    headers: dict[str, str] | None = None,
    request: Request | None = None,
) -> Response:
    """Serve a local file or stream an S3 asset through the configured store."""
    from urllib.parse import quote

    response_headers = dict(headers or {})
    if location.startswith("s3://"):
        store = get_asset_store()
        raw_location = location[len("s3://") :]
        _, _, key = raw_location.partition("/")
        prefix = getattr(store, "prefix", "")
        if prefix and key.startswith(prefix + "/"):
            key = key[len(prefix) + 1 :]
        range_header = request.headers.get("range") if request is not None else None
        status_code = 200
        if range_header:
            s3 = store._s3()
            try:
                remote = s3.get_object(
                    Bucket=store.bucket, Key=store._key(key), Range=range_header
                )
            except Exception as exc:  # noqa: BLE001 - map unsatisfiable ranges to 416
                error = getattr(exc, "response", {}) or {}
                status = error.get("ResponseMetadata", {}).get("HTTPStatusCode")
                code = error.get("Error", {}).get("Code")
                if status == 416 or code in ("416", "InvalidRange"):
                    size_headers = {"Accept-Ranges": "bytes"}
                    try:
                        head = s3.head_object(Bucket=store.bucket, Key=store._key(key))
                        if head.get("ContentLength") is not None:
                            size_headers["Content-Range"] = f"bytes */{head['ContentLength']}"
                    except Exception:  # noqa: BLE001
                        pass
                    return Response(status_code=416, headers=size_headers)
                raise
            body = remote["Body"]
            status_code = 206
            response_headers["Accept-Ranges"] = "bytes"
            content_range = remote.get("ContentRange") or remote.get("Content-Range")
            if content_range:
                response_headers["Content-Range"] = str(content_range)
            if remote.get("ContentLength") is not None:
                response_headers["Content-Length"] = str(remote["ContentLength"])
        else:
            body = store.open(key)
            response_headers["Accept-Ranges"] = "bytes"

        def chunks():
            try:
                while True:
                    chunk = body.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                close = getattr(body, "close", None)
                if close:
                    close()

        if filename:
            response_headers["Content-Disposition"] = (
                f'{disposition}; filename="{quote(filename)}"'
            )
        return StreamingResponse(
            chunks(),
            status_code=status_code,
            media_type=media_type,
            headers=response_headers,
        )
    if filename:
        return FileResponse(
            location,
            media_type=media_type,
            filename=filename,
            content_disposition_type=disposition,
            headers=response_headers,
        )
    return FileResponse(location, media_type=media_type, headers=response_headers)


def _download_stem(run_id: int, tenant: str) -> str:
    """Name downloads after the article so they are recognisable outside Bloggy."""
    from bloggy.services.export import file_stem

    with session_scope() as session:
        article = ArticleRepository(session, tenant).get_for_run(run_id)
        return file_stem(article.title if article else "", run_id)


MAX_UPLOAD_BYTES = 25 * 1024 * 1024


@router.post("/api/v1/uploads", status_code=201)
async def upload_reference(
    file: UploadFile = File(...),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    """Store a reference file sent from the browser; returns a path usable in runs."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Files can be up to 25 MB.")
    if not data:
        raise HTTPException(status_code=400, detail="That file is empty.")
    name = Path(file.filename or "upload").name or "upload"
    if name in (".", ".."):
        name = "upload"
    upload_dir = ensure_home() / "uploads" / tenant / uuid.uuid4().hex
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / name
    target.write_bytes(data)
    return {
        "path": str(target),
        "filename": name,
        "size": len(data),
        "content_type": file.content_type or "application/octet-stream",
    }


@router.post("/api/v1/runs", status_code=201)
def create_run(
    body: RunCreate,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        run = service.create_run(
            body.topic, body.references, direct_draft=body.direct_draft
        )
    except Exception as exc:  # noqa: BLE001 - mapped to HTTP status
        _service_error(exc)
        raise  # unreachable
    service.start_async(run["id"])
    return run


@router.get("/api/v1/runs")
def list_runs(
    status: str | None = None,
    category: str | None = None,
    tag: str | None = None,
    verdict: str | None = None,
    limit: int = 50,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return {
            "runs": service.list_runs(
                status=status,
                limit=min(limit, 200),
                category=category,
                tag=tag,
                verdict=verdict,
            )
        }
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/taxonomy")
def get_taxonomy(
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.taxonomy()


@router.patch("/api/v1/runs/{run_id}/brief")
def update_brief_scopes(
    run_id: int,
    body: BriefScopesUpdate,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.update_brief_scopes(run_id, body.category, body.tags)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}")
def get_run(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.get_run(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/video")
def get_video(
    run_id: int,
    service: VideoService = Depends(get_video_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.get_video(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/video", status_code=201)
def render_video(
    run_id: int,
    body: VideoRenderRequest | None = None,
    service: VideoService = Depends(get_video_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    quality = (body.quality if body else "final") or "final"
    include_audio = body.include_audio if body else None
    tts_provider = body.tts_provider if body else None
    voice_id = body.voice_id if body else None
    try:
        return service.start_render(
            run_id,
            quality=quality,
            include_audio=include_audio,
            tts_provider=tts_provider,
            voice_id=voice_id,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/video/cancel")
def cancel_video(
    run_id: int,
    service: VideoService = Depends(get_video_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.cancel(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/video/file")
def video_file(
    run_id: int,
    request: Request,
    kind: str = "final",
    download: bool = False,
    service: VideoService = Depends(get_video_service),
    tenant: str = Depends(require_auth),
) -> Response:
    try:
        path, media_type = service.file_path(run_id, kind)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    if kind == "subtitles":
        return _asset_response(
            path,
            media_type,
            filename=f"{_download_stem(run_id, tenant)}.srt",
            disposition="attachment",
            request=request,
        )
    if download and kind == "final":
        return _asset_response(
            path,
            media_type,
            filename=f"{_download_stem(run_id, tenant)}.mp4",
            disposition="attachment",
            request=request,
        )
    return _asset_response(path, media_type, request=request)


@router.get("/api/v1/runs/{run_id}/export")
def export_run(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> PlainTextResponse:
    try:
        document = service.export_article(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    return PlainTextResponse(
        document,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{_download_stem(run_id, tenant)}.md"'
        },
    )


@router.get("/api/v1/runs/{run_id}/export/bundle")
def export_bundle(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> Response:
    try:
        bundle = service.export_bundle(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    return Response(
        content=bundle,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_download_stem(run_id, tenant)}-bundle.zip"'
            )
        },
    )


@router.post("/api/v1/runs/{run_id}/article/accept")
def accept_article(
    run_id: int,
    body: ResearchVerdict | None = None,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.decide_article(
            run_id,
            "accept",
            categories=body.categories if body else None,
            reasons=body.reasons if body else None,
            comment=body.comment if body else None,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/article/reject")
def reject_article(
    run_id: int,
    body: ResearchVerdict,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.decide_article(
            run_id,
            "reject",
            categories=body.categories,
            reasons=body.reasons,
            comment=body.comment,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/feedback/categories")
def feedback_categories(
    stage: str | None = None,
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"categories": list_feedback_categories(stage)}


@router.post("/api/v1/feedback", status_code=201)
def submit_feedback(
    body: FeedbackCreate,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.submit_feedback(
            body.run_id,
            target_type=body.target_type,
            target_id=body.target_id,
            verdict=body.verdict,
            categories=body.categories,
            reasons=body.reasons,
            quote=body.quote,
            section=body.section,
            comment=body.comment,
            run_ids=body.run_ids,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/research/feedback", status_code=201)
def submit_combined_research_feedback(
    body: CombinedResearchFeedbackCreate,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.submit_combined_research_feedback(
            body.run_ids,
            verdict=body.verdict,
            categories=body.categories,
            reasons=body.reasons,
            comment=body.comment,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/versions")
def list_versions(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"versions": service.versions(run_id)}


@router.post("/api/v1/runs/{run_id}/draft")
def retry_draft(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.retry_draft(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.delete("/api/v1/runs/{run_id}")
def delete_run(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.delete_run(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/research/retry")
def retry_research(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.retry_research(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


class RedraftRequest(BaseModel):
    note: str | None = None
    categories: list[str] = Field(default_factory=list)


@router.put("/api/v1/runs/{run_id}/article")
def edit_article(
    run_id: int,
    body: ArticleEditRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        result = service.edit_article(
            run_id, markdown=body.markdown, title=body.title, note=body.note
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    return {**result, "run": service.get_run(run_id)}


@router.post("/api/v1/runs/{run_id}/article/redo")
def redo_article(
    run_id: int,
    body: RedraftRequest | None = None,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.redo_article(
            run_id,
            note=body.note if body else None,
            categories=body.categories if body else None,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/references/{ref_id}/file")
def reference_file(
    run_id: int,
    ref_id: int,
    request: Request,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> Response:
    try:
        path, media_type, filename = service.reference_file(run_id, ref_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    inline_types = {
        "image/png",
        "image/jpeg",
        "image/gif",
        "image/webp",
        "application/pdf",
        "text/plain",
    }
    base_type = media_type.split(";")[0].strip().lower()
    inline = base_type in inline_types
    headers = {"X-Content-Type-Options": "nosniff"}
    if base_type != "application/pdf":
        headers["Content-Security-Policy"] = "sandbox"
    return _asset_response(
        path,
        base_type if inline else "application/octet-stream",
        filename=filename,
        disposition="inline" if inline else "attachment",
        headers=headers,
        request=request,
    )


@router.get("/api/v1/runs/{run_id}/references/{ref_id}/text")
def reference_text(
    run_id: int,
    ref_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.reference_text(run_id, ref_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/research/redo")
def redo_research(
    run_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.redo_research(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/research/accept")
def accept_research(
    run_id: int,
    body: ResearchVerdict | None = None,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.decide_research(
            run_id,
            "accept",
            categories=body.categories if body else None,
            reasons=body.reasons if body else None,
            comment=body.comment if body else None,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/research/reject")
def reject_research(
    run_id: int,
    body: ResearchVerdict,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.decide_research(
            run_id,
            "reject",
            categories=body.categories,
            reasons=body.reasons,
            comment=body.comment,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.patch("/api/v1/runs/{run_id}/sources/{source_id}")
def update_source(
    run_id: int,
    source_id: int,
    body: SourceUpdate,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.update_source(
            run_id,
            source_id,
            status=body.status,
            note=body.note,
            categories=body.categories,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/prompts")
def list_fragments(
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"fragments": service.prompts.snapshot()}


@router.get("/api/v1/prompts/timeline")
def prompts_timeline(
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"commits": service.prompts.timeline()}


@router.get("/api/v1/prompts/diff")
def prompts_diff(
    a: int,
    b: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return {"diff": service.prompts.diff(a, b)}
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/prompts/checkout")
def prompts_checkout(
    body: CheckoutRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.prompts.checkout(body.commit_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/prompts/tag")
def prompts_tag(
    body: TagRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.prompts.tag(body.commit_id, body.name)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/prompts/fragments", status_code=201)
def prompts_add_fragment(
    body: FragmentCreateRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.edit_instruction(
            op="add",
            text=body.text,
            agent_role=body.agent_role,
            scope_type=body.scope_type,
            scope_value=body.scope_value,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/prompts/fragments/{fragment_id}")
def prompts_fragment_history(
    fragment_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.prompts.fragment_history(fragment_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.patch("/api/v1/prompts/fragments/{fragment_id}")
def prompts_edit_fragment(
    fragment_id: int,
    body: FragmentEditRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.edit_instruction(op="revise", fragment_id=fragment_id, text=body.text)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.delete("/api/v1/prompts/fragments/{fragment_id}")
def prompts_retire_fragment(
    fragment_id: int,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.edit_instruction(op="retire", fragment_id=fragment_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/prompts/learning")
def prompts_learning_status(
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.learning_status()


@router.post("/api/v1/prompts/refine")
def prompts_refine(
    body: RefineRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    service.refine_async(body.run_id, "manual", force=True)
    return {"queued": True}


@router.post("/api/v1/prompts/refine/preview")
def prompts_refine_preview(
    body: RefineRequest,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.refine_preview(body.run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/costs")
def costs(
    days: int = 30,
    service: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.costs(days=days)


def _fetch_events(after: int, tenant: str) -> list[dict[str, Any]]:
    with session_scope() as session:
        events = EventRepository(session, tenant).since(after)
        return [event_to_dict(e) for e in events]


@router.get("/api/v1/events")
async def stream_events(
    request: Request, after: int = 0, tenant: str = Depends(require_auth)
) -> StreamingResponse:
    last_event_id = request.headers.get("last-event-id")
    if last_event_id and last_event_id.isdigit():
        after = int(last_event_id)

    from bloggy.api.events import EventHub

    hub: EventHub | None = getattr(request.app.state, "event_hub", None)
    if hub is None:
        hub = EventHub(_fetch_events)
        request.app.state.event_hub = hub
    queue = await hub.subscribe(tenant, after)

    async def generator():
        last = after
        idle_ticks = 0
        yield "retry: 2000\n\n"
        try:
            while True:
                if await request.is_disconnected():
                    break
                if queue.empty():
                    await asyncio.sleep(0.2)
                    idle_ticks += 1
                    if idle_ticks >= 25:
                        idle_ticks = 0
                        yield ": keepalive\n\n"
                    continue
                event = queue.get_nowait()
                if int(event["id"]) <= last:
                    continue
                last = int(event["id"])
                idle_ticks = 0
                yield f"id: {last}\ndata: {json.dumps(event, default=str)}\n\n"
        finally:
            hub.unsubscribe(tenant, queue)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---- M6 integrations: audio, training, WordPress, performance, Telegram ----


@router.get("/api/v1/runs/{run_id}/audio")
def get_audio(
    run_id: int,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.get_audio(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/audio/script")
def generate_audio_script(
    run_id: int,
    body: AudioScriptRequest | None = None,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.generate_script(
            run_id,
            provider=body.provider if body else None,
            voice=body.voice if body else None,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.patch("/api/v1/runs/{run_id}/audio/script")
def update_audio_script(
    run_id: int,
    body: AudioScriptUpdate,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.update_script(run_id, body.script)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/runs/{run_id}/audio", status_code=201)
def synthesize_audio(
    run_id: int,
    body: AudioRenderRequest | None = None,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.start_synthesis(
            run_id,
            provider=body.provider if body else None,
            voice=body.voice if body else None,
            script=body.script if body else None,
            fmt=body.format if body else "mp3",
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/audio/file")
def audio_file(
    run_id: int,
    request: Request,
    download: bool = False,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> Response:
    if download:
        # Downloads are podcast-ready: the MP3 carries title, author, summary, link and
        # cover art as ID3 tags.
        try:
            data, media_type, ext = service.download(run_id)
        except Exception as exc:  # noqa: BLE001
            _service_error(exc)
            raise
        from urllib.parse import quote

        filename = f"{_download_stem(run_id, tenant)}-narration.{ext}"
        return Response(
            content=data,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{quote(filename)}"'},
        )
    try:
        path, media_type = service.file_path(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    return _asset_response(path, media_type, request=request)


class FigureRegenerateRequest(BaseModel):
    prompt: str | None = None


@router.get("/api/v1/runs/{run_id}/figures")
def list_figures(
    run_id: int,
    service: FigureService = Depends(get_figure_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"figures": service.list(run_id)}


@router.post("/api/v1/runs/{run_id}/figures/{key}/regenerate")
def regenerate_figure(
    run_id: int,
    key: str,
    body: FigureRegenerateRequest | None = None,
    service: FigureService = Depends(get_figure_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.regenerate(run_id, key, prompt=body.prompt if body else None)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/figures/{key}/file")
def figure_file(
    run_id: int,
    key: str,
    request: Request,
    download: bool = False,
    service: FigureService = Depends(get_figure_service),
    tenant: str = Depends(require_auth),
) -> Response:
    try:
        path, media_type = service.file_path(run_id, key)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    if download:
        ext = path.rsplit(".", 1)[-1]
        return _asset_response(
            path,
            media_type,
            filename=f"{_download_stem(run_id, tenant)}-{key}.{ext}",
            disposition="attachment",
            request=request,
        )
    return _asset_response(path, media_type, request=request)


@router.post("/api/v1/train/export")
def export_training(
    body: TrainExportRequest,
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return build_dataset(fmt=body.format, status=body.status, tenant_id=tenant)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/wordpress/status")
def wordpress_status(
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.wordpress_status()


@router.post("/api/v1/wordpress/connect")
def wordpress_connect(
    body: WordPressConnectRequest,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.wordpress_connect(
            body.url,
            body.username,
            body.app_password,
            mode=body.mode,
            path=body.path,
            ssh=body.ssh,
            validate=body.verify,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/wordpress/check")
def wordpress_check(
    refresh: bool = False,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.wordpress_check(refresh=refresh)


@router.get("/api/v1/wordpress/authorize")
def wordpress_authorize(
    url: str | None = None,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.wordpress_authorize(url)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.delete("/api/v1/wordpress/connect")
def wordpress_disconnect(
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.wordpress_disconnect()


@router.get("/api/v1/runs/{run_id}/publication")
def get_publication(
    run_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"publication": service.publication(run_id)}


@router.post("/api/v1/runs/{run_id}/publish")
def publish_run(
    run_id: int,
    body: PublishRequest,
    service: PerformanceService = Depends(get_performance_service),
    research: ResearchService = Depends(get_research_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        result = service.publish(
            run_id,
            target=body.target,
            mode=body.mode,
            url=body.url,
            include_audio=body.include_audio,
            include_video=body.include_video,
            publish_at=body.publish_at,
            post_format=body.post_format,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    if result.get("newly_published"):
        research.refine_async(run_id, "published")
    return result


@router.put("/api/v1/runs/{run_id}/post-format")
def set_post_format(
    run_id: int,
    body: PostFormatRequest,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.set_post_format(run_id, body.post_format)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/metrics")
def get_metrics(
    run_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.metrics(run_id)


@router.post("/api/v1/runs/{run_id}/metrics", status_code=201)
def record_metrics(
    run_id: int,
    body: MetricsRequest,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        if body.refresh:
            return service.refresh_metrics(run_id)
        return service.record_metrics(
            run_id,
            views=body.views,
            clicks=body.clicks,
            impressions=body.impressions,
            ctr=body.ctr,
            avg_position=body.avg_position,
        )
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/metrics/refresh")
def refresh_all_metrics(
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.refresh_all_metrics()
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/runs/{run_id}/proposals")
def list_proposals(
    run_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return {"proposals": service.list_proposals(run_id)}


@router.post("/api/v1/runs/{run_id}/proposals")
def generate_proposals(
    run_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.generate_proposals(run_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/proposals/{proposal_id}")
def get_proposal(
    proposal_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.get_proposal(proposal_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/proposals/{proposal_id}/apply")
def apply_proposal(
    proposal_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.apply_proposal(proposal_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/proposals/{proposal_id}/dismiss")
def dismiss_proposal(
    proposal_id: int,
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.dismiss_proposal(proposal_id)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/digest")
def get_digest(
    service: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    return service.digest()


@router.get("/api/v1/telegram/status")
def telegram_status(
    service: TelegramService = Depends(get_telegram_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.status()
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.post("/api/v1/telegram/link")
def telegram_link(
    service: TelegramService = Depends(get_telegram_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.link()
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.delete("/api/v1/telegram/unlink")
def telegram_unlink(
    service: TelegramService = Depends(get_telegram_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return service.unlink()
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.get("/api/v1/connectors")
def connectors_status(
    performance: PerformanceService = Depends(get_performance_service),
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    from bloggy.services.connectors import elevenlabs_status

    return {
        "elevenlabs": elevenlabs_status(),
        "wordpress": performance.wordpress_status(),
        "voice_consent": load_config().voice_consent,
    }


@router.post("/api/v1/connectors/elevenlabs")
def connect_elevenlabs(
    body: ElevenLabsConnectRequest,
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    from bloggy.services.connectors import connect_elevenlabs as do_connect

    try:
        return do_connect(body.api_key, body.voice, from_dotenv=body.from_dotenv)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


@router.delete("/api/v1/connectors/elevenlabs")
def disconnect_elevenlabs(tenant: str = Depends(require_auth)) -> dict[str, Any]:
    from bloggy.services.connectors import disconnect_elevenlabs as do_disconnect

    return do_disconnect()


@router.get("/api/v1/connectors/tts/voices")
def list_tts_voices(
    provider: str | None = None,
    tenant: str = Depends(require_auth),
) -> dict[str, Any]:
    from bloggy.services.connectors import list_tts_voices as do_list_voices

    try:
        return do_list_voices(provider)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise


class TTSVoicePreviewRequest(BaseModel):
    voice: str
    provider: str | None = None


@router.post("/api/v1/connectors/tts/preview")
def preview_tts_voice(
    body: TTSVoicePreviewRequest,
    service: AudioService = Depends(get_audio_service),
    tenant: str = Depends(require_auth),
) -> Response:
    try:
        audio_bytes, fmt = service.preview_voice(body.voice, body.provider)
    except Exception as exc:  # noqa: BLE001
        _service_error(exc)
        raise
    media_type = "audio/wav" if fmt == "wav" else "audio/mpeg"
    return Response(
        content=audio_bytes,
        media_type=media_type,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/api/v1/connectors/tts/voice")
def set_tts_voice(body: TTSVoiceUpdate, tenant: str = Depends(require_auth)) -> dict[str, Any]:
    from bloggy.services.connectors import set_tts_voice as do_set_voice

    return do_set_voice(body.voice)
