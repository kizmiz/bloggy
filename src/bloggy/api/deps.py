"""FastAPI dependencies: session and local token auth."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

from bloggy.core.db import session_scope
from bloggy.core.security import verify_token
from bloggy.services.audio import AudioService
from bloggy.services.figures import FigureService
from bloggy.services.performance import PerformanceService
from bloggy.services.research import ResearchService
from bloggy.services.telegram import TelegramService
from bloggy.services.video import VideoService


def get_session() -> Iterator[Session]:
    session = session_scope()
    try:
        yield session
    finally:
        session.close()


def get_research_service(request: Request) -> ResearchService:
    service = getattr(request.app.state, "research_service", None)
    if service is None:
        service = ResearchService()
        request.app.state.research_service = service
    return service


def get_video_service(request: Request) -> VideoService:
    service = getattr(request.app.state, "video_service", None)
    if service is None:
        service = VideoService()
        request.app.state.video_service = service
    return service


def get_audio_service(request: Request) -> AudioService:
    service = getattr(request.app.state, "audio_service", None)
    if service is None:
        service = AudioService()
        request.app.state.audio_service = service
    return service


def get_figure_service(request: Request) -> FigureService:
    service = getattr(request.app.state, "figure_service", None)
    if service is None:
        service = FigureService()
        request.app.state.figure_service = service
    return service


def get_performance_service(request: Request) -> PerformanceService:
    service = getattr(request.app.state, "performance_service", None)
    if service is None:
        service = PerformanceService()
        request.app.state.performance_service = service
    return service


def get_telegram_service(request: Request) -> TelegramService:
    service = getattr(request.app.state, "telegram_service", None)
    if service is None:
        service = TelegramService()
        request.app.state.telegram_service = service
    return service


def require_auth(request: Request) -> str:
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else None
    if not token:
        token = request.cookies.get("bloggy_token")
    if not verify_token(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Bloggy token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return "local"
