"""Tenant-scoped repositories. The only layer that knows SQL or the storage engine."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from bloggy.core.feedback_taxonomy import category_labels
from bloggy.core.models import (
    DEFAULT_TENANT,
    Article,
    ArticleVersion,
    AudioTrack,
    ChannelLink,
    EditProposal,
    Event,
    Feedback,
    Figure,
    Job,
    PerformanceMetric,
    Profile,
    PromptCommit,
    PromptFragment,
    PromptFragmentVersion,
    PromptSnapshot,
    Publication,
    Reference,
    ResearchBrief,
    Run,
    Source,
    Video,
    utcnow,
)


class ProfileRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def get(self) -> Profile | None:
        return self.session.scalar(select(Profile).where(Profile.tenant_id == self.tenant_id))

    def upsert(
        self,
        *,
        name: str | None = None,
        about: str | None = None,
        interests: list[str] | None = None,
        audience: str | None = None,
        website: str | None = None,
        publisher: str | None = None,
        tone: str | None = None,
    ) -> Profile:
        profile = self.get()
        if profile is None:
            profile = Profile(tenant_id=self.tenant_id)
            self.session.add(profile)
        if name is not None:
            profile.name = name
        if about is not None:
            profile.about = about
        if interests is not None:
            profile.interests = interests
        if audience is not None:
            profile.audience = audience
        if website is not None:
            profile.website = website
        if publisher is not None:
            profile.publisher = publisher
        if tone is not None:
            profile.tone = tone
        self.session.commit()
        self.session.refresh(profile)
        return profile


class EventRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def append(
        self,
        type: str,
        *,
        entity: str | None = None,
        entity_id: str | None = None,
        payload: dict | None = None,
        commit: bool = True,
    ) -> Event:
        event = Event(
            tenant_id=self.tenant_id,
            type=type,
            entity=entity,
            entity_id=entity_id,
            payload=payload or {},
        )
        self.session.add(event)
        if commit:
            self.session.commit()
            self.session.refresh(event)
        return event

    def since(self, after_id: int, limit: int = 200) -> list[Event]:
        stmt = (
            select(Event)
            .where(Event.tenant_id == self.tenant_id, Event.id > after_id)
            .order_by(Event.id)
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def latest(self, limit: int = 200) -> list[Event]:
        stmt = (
            select(Event)
            .where(Event.tenant_id == self.tenant_id)
            .order_by(Event.id.desc())
            .limit(limit)
        )
        return list(reversed(list(self.session.scalars(stmt))))

    def latest_id(self) -> int:
        value = self.session.scalar(
            select(Event.id)
            .where(Event.tenant_id == self.tenant_id)
            .order_by(Event.id.desc())
            .limit(1)
        )
        return int(value or 0)

    def latest_of_types(self, types: tuple[str, ...]) -> Event | None:
        return self.session.scalar(
            select(Event)
            .where(Event.tenant_id == self.tenant_id, Event.type.in_(types))
            .order_by(Event.id.desc())
            .limit(1)
        )


class JobRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(self, type: str, payload: dict | None = None) -> Job:
        job = Job(tenant_id=self.tenant_id, type=type, payload=payload or {})
        self.session.add(job)
        self.session.commit()
        self.session.refresh(job)
        return job

    def get(self, job_id: int) -> Job | None:
        return self.session.scalar(
            select(Job).where(Job.tenant_id == self.tenant_id, Job.id == job_id)
        )

    def update(
        self,
        job: Job,
        *,
        status: str | None = None,
        progress: int | None = None,
        error: str | None = None,
        payload: dict | None = None,
    ) -> Job:
        if status is not None:
            job.status = status
        if progress is not None:
            job.progress = progress
        if error is not None:
            job.error = error
        if payload is not None:
            job.payload = payload
        job.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(job)
        return job

    def list(self, status: str | None = None) -> list[Job]:
        stmt = select(Job).where(Job.tenant_id == self.tenant_id)
        if status:
            stmt = stmt.where(Job.status == status)
        return list(self.session.scalars(stmt.order_by(Job.id.desc())))


def event_to_dict(event: Event) -> dict:
    return {
        "id": event.id,
        "type": event.type,
        "entity": event.entity,
        "entity_id": event.entity_id,
        "payload": event.payload or {},
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


def profile_to_dict(profile: Profile) -> dict:
    return {
        "name": profile.name,
        "about": profile.about,
        "interests": profile.interests or [],
        "audience": profile.audience,
        "website": profile.website or "",
        "publisher": profile.publisher or "",
        "tone": profile.tone,
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


class RunRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(self, topic: str, config: dict | None = None) -> Run:
        run = Run(tenant_id=self.tenant_id, topic=topic, config=config or {}, usage={})
        self.session.add(run)
        self.session.commit()
        self.session.refresh(run)
        return run

    def get(self, run_id: int, *, include_deleted: bool = False) -> Run | None:
        stmt = select(Run).where(Run.tenant_id == self.tenant_id, Run.id == run_id)
        if not include_deleted:
            stmt = stmt.where(Run.deleted_at.is_(None))
        return self.session.scalar(stmt)

    def list(
        self,
        status: str | None = None,
        limit: int = 50,
        *,
        include_deleted: bool = False,
        offset: int = 0,
    ) -> list[Run]:
        stmt = select(Run).where(Run.tenant_id == self.tenant_id)
        if not include_deleted:
            stmt = stmt.where(Run.deleted_at.is_(None))
        if status:
            stmt = stmt.where(Run.status == status)
        stmt = stmt.order_by(Run.id.desc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt))

    def soft_delete(self, run: Run) -> Run:
        run.deleted_at = utcnow()
        self.session.commit()
        self.session.refresh(run)
        return run

    def update(
        self,
        run: Run,
        *,
        status: str | None = None,
        usage: dict | None = None,
        agent_usage: dict | None = None,
        verdict: str | None = None,
        verdict_reason: str | None = None,
        verdict_comment: str | None = None,
        error: str | None = None,
        clear_error: bool = False,
        config: dict | None = None,
    ) -> Run:
        if config is not None:
            run.config = config
        if status is not None:
            run.status = status
        if usage is not None:
            run.usage = usage
        if agent_usage is not None:
            run.agent_usage = agent_usage
        if verdict is not None:
            run.verdict = verdict
        if verdict_reason is not None:
            run.verdict_reason = verdict_reason
        if verdict_comment is not None:
            run.verdict_comment = verdict_comment
        if clear_error:
            run.error = None
        elif error is not None:
            run.error = error
        run.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(run)
        return run


class BriefRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        angle: str,
        thesis: str,
        outline: list,
        key_claims: list,
        open_questions: list,
        uncertainties: list,
        suggested_feedback: list,
        category: str = "",
        tags: list | None = None,
    ) -> ResearchBrief:
        brief = ResearchBrief(
            tenant_id=self.tenant_id,
            run_id=run_id,
            angle=angle,
            thesis=thesis,
            outline=outline,
            key_claims=key_claims,
            open_questions=open_questions,
            uncertainties=uncertainties,
            suggested_feedback=suggested_feedback,
            category=category,
            tags=tags or [],
        )
        self.session.add(brief)
        self.session.commit()
        self.session.refresh(brief)
        return brief

    def get_for_run(self, run_id: int) -> ResearchBrief | None:
        return self.session.scalar(
            select(ResearchBrief).where(
                ResearchBrief.tenant_id == self.tenant_id,
                ResearchBrief.run_id == run_id,
            )
        )

    def taxonomy(self, *, include_deleted: bool = False) -> list[tuple[int, str, list]]:
        stmt = select(
            ResearchBrief.run_id, ResearchBrief.category, ResearchBrief.tags
        ).join(Run, Run.id == ResearchBrief.run_id).where(
            ResearchBrief.tenant_id == self.tenant_id, Run.tenant_id == self.tenant_id
        )
        if not include_deleted:
            stmt = stmt.where(Run.deleted_at.is_(None))
        rows = self.session.execute(stmt).all()
        return [
            (int(run_id), category or "", list(tags or []))
            for run_id, category, tags in rows
        ]

    def list_for_runs(self, run_ids: list[int]) -> list[ResearchBrief]:
        if not run_ids:
            return []
        return list(
            self.session.scalars(
                select(ResearchBrief).where(
                    ResearchBrief.tenant_id == self.tenant_id,
                    ResearchBrief.run_id.in_(run_ids),
                )
            )
        )

    def summaries_for_runs(self, run_ids: list[int]) -> list[tuple[int, str, list]]:
        if not run_ids:
            return []
        rows = self.session.execute(
            select(ResearchBrief.run_id, ResearchBrief.category, ResearchBrief.tags).where(
                ResearchBrief.tenant_id == self.tenant_id,
                ResearchBrief.run_id.in_(run_ids),
            )
        ).all()
        return [
            (int(run_id), category or "", list(tags or []))
            for run_id, category, tags in rows
        ]

    def update(self, brief: ResearchBrief, **fields) -> ResearchBrief:  # type: ignore[no-untyped-def]
        for key, value in fields.items():
            if value is not None and hasattr(brief, key):
                setattr(brief, key, value)
        self.session.commit()
        self.session.refresh(brief)
        return brief


class SourceRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create_many(self, run_id: int, brief_id: int, sources: list[dict]) -> list[Source]:
        rows = [
            Source(
                tenant_id=self.tenant_id,
                run_id=run_id,
                brief_id=brief_id,
                position=index,
                url=source["url"],
                title=source.get("title", ""),
                snippet=source.get("snippet", ""),
                page_age=source.get("page_age"),
            )
            for index, source in enumerate(sources)
        ]
        self.session.add_all(rows)
        self.session.commit()
        for row in rows:
            self.session.refresh(row)
        return rows

    def list_for_run(self, run_id: int) -> list[Source]:
        stmt = (
            select(Source)
            .where(Source.tenant_id == self.tenant_id, Source.run_id == run_id)
            .order_by(Source.position, Source.id)
        )
        return list(self.session.scalars(stmt))

    def get(self, source_id: int) -> Source | None:
        return self.session.scalar(
            select(Source).where(Source.tenant_id == self.tenant_id, Source.id == source_id)
        )

    def update(
        self, source: Source, *, status: str | None = None, note: str | None = None
    ) -> Source:
        if status is not None:
            source.status = status
        if note is not None:
            source.note = note
        self.session.commit()
        self.session.refresh(source)
        return source


class ReferenceRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        filename: str,
        asset_key: str,
        content_type: str,
        size: int,
        text: str | None,
    ) -> Reference:
        row = Reference(
            tenant_id=self.tenant_id,
            run_id=run_id,
            filename=filename,
            asset_key=asset_key,
            content_type=content_type,
            size=size,
            text=text,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def list_for_run(self, run_id: int) -> list[Reference]:
        stmt = (
            select(Reference)
            .where(Reference.tenant_id == self.tenant_id, Reference.run_id == run_id)
            .order_by(Reference.id)
        )
        return list(self.session.scalars(stmt))


class SnapshotRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self, run_id: int, agent: str, text: str, meta: dict | None = None
    ) -> PromptSnapshot:
        row = PromptSnapshot(
            tenant_id=self.tenant_id,
            run_id=run_id,
            agent=agent,
            text=text,
            meta=meta or {},
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def list_for_run(self, run_id: int) -> list[PromptSnapshot]:
        stmt = (
            select(PromptSnapshot)
            .where(PromptSnapshot.tenant_id == self.tenant_id, PromptSnapshot.run_id == run_id)
            .order_by(PromptSnapshot.id)
        )
        return list(self.session.scalars(stmt))


class ArticleRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        title: str,
        markdown: str,
        summary: str = "",
        category: str = "",
        tags: list | None = None,
        storyboard: dict | None = None,
        seo_review: dict | None = None,
        blocks: list | None = None,
    ) -> Article:
        row = Article(
            tenant_id=self.tenant_id,
            run_id=run_id,
            title=title,
            markdown=markdown,
            summary=summary,
            category=category,
            tags=tags or [],
            storyboard=storyboard or {},
            seo_review=seo_review or {},
            blocks=blocks or [],
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get_for_run(self, run_id: int) -> Article | None:
        return self.session.scalar(
            select(Article).where(
                Article.tenant_id == self.tenant_id, Article.run_id == run_id
            )
        )

    def taxonomy(self, *, include_deleted: bool = False) -> list[tuple[int, str, list]]:
        stmt = select(Article.run_id, Article.category, Article.tags).join(
            Run, Run.id == Article.run_id
        ).where(Article.tenant_id == self.tenant_id, Run.tenant_id == self.tenant_id)
        if not include_deleted:
            stmt = stmt.where(Run.deleted_at.is_(None))
        rows = self.session.execute(stmt).all()
        return [
            (int(run_id), category or "", list(tags or []))
            for run_id, category, tags in rows
        ]

    def list_for_runs(self, run_ids: list[int]) -> list[Article]:
        if not run_ids:
            return []
        return list(
            self.session.scalars(
                select(Article).where(
                    Article.tenant_id == self.tenant_id, Article.run_id.in_(run_ids)
                )
            )
        )

    def summaries_for_runs(
        self, run_ids: list[int]
    ) -> list[tuple[int, str, list, str, str]]:
        if not run_ids:
            return []
        rows = self.session.execute(
            select(
                Article.run_id, Article.category, Article.tags, Article.status, Article.title
            ).where(Article.tenant_id == self.tenant_id, Article.run_id.in_(run_ids))
        ).all()
        return [
            (int(run_id), category or "", list(tags or []), status or "", title or "")
            for run_id, category, tags, status, title in rows
        ]

    def update(  # type: ignore[no-untyped-def]
        self, article: Article, *, touch: bool = True, **fields
    ) -> Article:
        for key, value in fields.items():
            if value is not None and hasattr(article, key):
                setattr(article, key, value)
        # A status-only change (marking it published) or bookkeeping (a stored storyboard) is
        # not an edit to the article. The column's onupdate would stamp any change as one, so
        # without touch the current time is written back explicitly.
        if touch:
            article.updated_at = utcnow()
        else:
            flag_modified(article, "updated_at")
        self.session.commit()
        self.session.refresh(article)
        return article

    def add_version(
        self,
        run_id: int,
        *,
        title: str,
        markdown: str,
        author: str = "drafter",
        note: str = "",
    ) -> ArticleVersion:
        latest = self.session.scalar(
            select(ArticleVersion.version)
            .where(ArticleVersion.tenant_id == self.tenant_id, ArticleVersion.run_id == run_id)
            .order_by(ArticleVersion.version.desc())
            .limit(1)
        )
        row = ArticleVersion(
            tenant_id=self.tenant_id,
            run_id=run_id,
            version=int(latest or 0) + 1,
            title=title,
            markdown=markdown,
            author=author,
            note=note,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def versions(self, run_id: int) -> list[ArticleVersion]:
        stmt = (
            select(ArticleVersion)
            .where(
                ArticleVersion.tenant_id == self.tenant_id, ArticleVersion.run_id == run_id
            )
            .order_by(ArticleVersion.version)
        )
        return list(self.session.scalars(stmt))


class VideoRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        article_id: int,
        *,
        quality: str = "final",
        scene_count: int = 0,
    ) -> Video:
        row = Video(
            tenant_id=self.tenant_id,
            run_id=run_id,
            article_id=article_id,
            quality=quality,
            scene_count=scene_count,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get(self, video_id: int) -> Video | None:
        return self.session.scalar(
            select(Video).where(Video.tenant_id == self.tenant_id, Video.id == video_id)
        )

    def latest_for_run(self, run_id: int) -> Video | None:
        return self.session.scalar(
            select(Video)
            .where(Video.tenant_id == self.tenant_id, Video.run_id == run_id)
            .order_by(Video.id.desc())
            .limit(1)
        )

    def list_for_run(self, run_id: int) -> list[Video]:
        stmt = (
            select(Video)
            .where(Video.tenant_id == self.tenant_id, Video.run_id == run_id)
            .order_by(Video.id.desc())
        )
        return list(self.session.scalars(stmt))

    def ready_run_ids(self, run_ids: list[int]) -> set[int]:
        """Runs among `run_ids` that have a finished video render."""
        if not run_ids:
            return set()
        rows = self.session.execute(
            select(Video.run_id).where(
                Video.tenant_id == self.tenant_id,
                Video.run_id.in_(run_ids),
                Video.status == "ready",
            )
        ).scalars()
        return {int(run_id) for run_id in rows}

    def incomplete(self) -> list[Video]:
        return list(
            self.session.scalars(
                select(Video).where(
                    Video.tenant_id == self.tenant_id,
                    Video.status.in_(("queued", "rendering", "preview_ready")),
                )
            )
        )

    def ready_without_audio_key(self) -> list[Video]:
        """Ready renders whose audio_key is still empty (made before the column existed)."""
        return list(
            self.session.scalars(
                select(Video).where(
                    Video.tenant_id == self.tenant_id,
                    Video.status == "ready",
                    or_(Video.audio_key == "", Video.audio_key.is_(None)),
                )
            )
        )

    def latest_ready_for_run(self, run_id: int) -> Video | None:
        return self.session.scalar(
            select(Video)
            .where(
                Video.tenant_id == self.tenant_id,
                Video.run_id == run_id,
                Video.status == "ready",
            )
            .order_by(Video.id.desc())
            .limit(1)
        )

    def active_for_run(self, run_id: int) -> Video | None:
        return self.session.scalar(
            select(Video)
            .where(
                Video.tenant_id == self.tenant_id,
                Video.run_id == run_id,
                Video.status.in_(("queued", "rendering", "preview_ready")),
            )
            .order_by(Video.id.desc())
            .limit(1)
        )

    def update(
        self,
        video: Video,
        *,
        status: str | None = None,
        progress: int | None = None,
        preview_key: str | None = None,
        final_key: str | None = None,
        thumbnail_key: str | None = None,
        source_key: str | None = None,
        logs_key: str | None = None,
        audio_key: str | None = None,
        error: str | None = None,
        duration_s: float | None = None,
        scene_count: int | None = None,
        clear_error: bool = False,
    ) -> Video:
        if status is not None:
            video.status = status
        if progress is not None:
            video.progress = progress
        if preview_key is not None:
            video.preview_key = preview_key
        if final_key is not None:
            video.final_key = final_key
        if thumbnail_key is not None:
            video.thumbnail_key = thumbnail_key
        if source_key is not None:
            video.source_key = source_key
        if logs_key is not None:
            video.logs_key = logs_key
        if audio_key is not None:
            video.audio_key = audio_key
        if error is not None:
            video.error = error
        if clear_error:
            video.error = None
        if duration_s is not None:
            video.duration_s = duration_s
        if scene_count is not None:
            video.scene_count = scene_count
        video.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(video)
        return video


def video_to_dict(video: Video) -> dict:
    return {
        "id": video.id,
        "run_id": video.run_id,
        "article_id": video.article_id,
        "status": video.status,
        "quality": video.quality,
        "progress": video.progress,
        "error": video.error,
        "duration_s": video.duration_s,
        "scene_count": video.scene_count,
        "has_preview": bool(video.preview_key),
        "has_final": bool(video.final_key),
        "has_thumbnail": bool(video.thumbnail_key),
        "has_audio": bool(video.audio_key),
        "preview_key": video.preview_key,
        "final_key": video.final_key,
        "thumbnail_key": video.thumbnail_key,
        "audio_key": video.audio_key or None,
        "source_key": video.source_key,
        "logs_key": video.logs_key,
        "created_at": video.created_at.isoformat() if video.created_at else None,
        "updated_at": video.updated_at.isoformat() if video.updated_at else None,
    }


RESEARCH_TARGET_TYPES = {"research", "source"}


def infer_feedback_stage(target_type: str, stage: str | None = None) -> str:
    cleaned = (stage or "").strip().lower()
    if cleaned in ("research", "draft"):
        return cleaned
    return "research" if (target_type or "").strip().lower() in RESEARCH_TARGET_TYPES else "draft"


class FeedbackRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        target_type: str,
        target_id: str | None,
        verdict: str,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        quote: str = "",
        comment: str = "",
        stage: str | None = None,
        related_run_ids: list[int] | None = None,
        weight: float = 1.0,
        weight_source: str = "default",
        weight_model: str | None = None,
        weight_meta: dict | None = None,
    ) -> Feedback:
        row = Feedback(
            tenant_id=self.tenant_id,
            run_id=run_id,
            stage=infer_feedback_stage(target_type, stage),
            target_type=target_type,
            target_id=target_id,
            related_run_ids=[int(rid) for rid in (related_run_ids or [])],
            verdict=verdict,
            categories=list(categories or []),
            reasons=reasons or [],
            quote=quote or "",
            comment=comment,
            weight=float(weight),
            weight_source=weight_source,
            weight_model=weight_model,
            weight_meta=dict(weight_meta or {}),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def for_run(self, run_id: int) -> list[Feedback]:
        stmt = (
            select(Feedback)
            .where(
                Feedback.tenant_id == self.tenant_id,
                or_(Feedback.run_id == run_id, Feedback.target_id.like("runs:%")),
            )
            .order_by(Feedback.id)
        )
        rows = list(self.session.scalars(stmt))
        return [
            row
            for row in rows
            if row.run_id == run_id or run_id in (row.related_run_ids or [])
        ]

    def by_ids(self, feedback_ids: list[int]) -> list[Feedback]:
        if not feedback_ids:
            return []
        return list(
            self.session.scalars(
                select(Feedback).where(
                    Feedback.tenant_id == self.tenant_id, Feedback.id.in_(feedback_ids)
                )
            )
        )

    def waiting_since(
        self, *, learned_ids: list[int] | None, since: datetime | None
    ) -> list[Feedback]:
        """Decisions made after the last instruction update.

        Newer updates record the ids they looked at; older ones only have a timestamp.
        """
        rows = list(
            self.session.scalars(
                select(Feedback)
                .where(Feedback.tenant_id == self.tenant_id)
                .order_by(Feedback.id)
            )
        )
        if learned_ids is not None:
            top = max(learned_ids, default=0)
            return [row for row in rows if row.id > top]
        if since is None:
            return rows
        cutoff = since if since.tzinfo else since.replace(tzinfo=UTC)

        def when(row: Feedback) -> datetime:
            value = row.created_at
            return value if value.tzinfo else value.replace(tzinfo=UTC)

        return [row for row in rows if when(row) > cutoff]

    def delete_for_target(self, run_id: int, target_type: str, target_id: str) -> int:
        rows = list(
            self.session.scalars(
                select(Feedback).where(
                    Feedback.tenant_id == self.tenant_id,
                    Feedback.run_id == run_id,
                    Feedback.target_type == target_type,
                    Feedback.target_id == target_id,
                )
            )
        )
        for row in rows:
            self.session.delete(row)
        if rows:
            self.session.commit()
        return len(rows)

    def recent(self, limit: int = 20) -> list[Feedback]:
        stmt = (
            select(Feedback)
            .where(Feedback.tenant_id == self.tenant_id)
            .order_by(Feedback.id.desc())
            .limit(limit)
        )
        return list(reversed(list(self.session.scalars(stmt))))

    def recent_balanced(self, limit: int = 20, *, max_sources: int = 8) -> list[Feedback]:
        base = select(Feedback).where(Feedback.tenant_id == self.tenant_id)
        verdicts = list(
            self.session.scalars(
                base.where(Feedback.target_type != "source")
                .order_by(Feedback.id.desc())
                .limit(limit)
            )
        )
        sources = list(
            self.session.scalars(
                base.where(Feedback.target_type == "source")
                .order_by(Feedback.id.desc())
                .limit(max_sources)
            )
        )
        return sorted(verdicts + sources, key=lambda row: row.id)

    @staticmethod
    def _select_weighted(rows: list[Feedback], limit: int) -> list[Feedback]:
        if len(rows) <= limit:
            return rows
        # Keep the newest half for recency, then fill with the heaviest remaining signals so a
        # burst of low-weight toggles cannot push a final rejection out of the window.
        recent_quota = max(1, limit // 2)
        chosen = {row.id: row for row in rows[:recent_quota]}
        remaining = [row for row in rows if row.id not in chosen]
        remaining.sort(
            key=lambda row: (
                0 if (row.weight_meta or {}).get("scope") == "run_only" else 1,
                float(row.weight or 0.0),
                row.id,
            ),
            reverse=True,
        )
        for row in remaining:
            if len(chosen) >= limit:
                break
            chosen[row.id] = row
        return list(chosen.values())

    def recent_for_learning(self, limit: int = 20, *, max_sources: int = 8) -> list[Feedback]:
        """Recent feedback with room for older high-weight decisions.

        Fetch a wider candidate pool and keep both the newest decisions and the strongest
        decisions, while preserving the separate quota for low-weight source toggles.
        """
        base = select(Feedback).where(Feedback.tenant_id == self.tenant_id)
        non_sources = list(
            self.session.scalars(
                base.where(Feedback.target_type != "source")
                .order_by(Feedback.id.desc())
                .limit(max(limit * 4, 60))
            )
        )
        sources = list(
            self.session.scalars(
                base.where(Feedback.target_type == "source")
                .order_by(Feedback.id.desc())
                .limit(max(max_sources * 4, 24))
            )
        )
        chosen = self._select_weighted(non_sources, limit) + self._select_weighted(
            sources, max_sources
        )
        return sorted(chosen, key=lambda row: row.id)


class PromptRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    # fragments
    def fragments(self, active_only: bool = True) -> list[PromptFragment]:
        stmt = select(PromptFragment).where(PromptFragment.tenant_id == self.tenant_id)
        if active_only:
            stmt = stmt.where(PromptFragment.active.is_(True))
        return list(self.session.scalars(stmt.order_by(PromptFragment.id)))

    def fragment(self, fragment_id: int) -> PromptFragment | None:
        return self.session.scalar(
            select(PromptFragment).where(
                PromptFragment.tenant_id == self.tenant_id,
                PromptFragment.id == fragment_id,
            )
        )

    def create_fragment(
        self,
        *,
        scope_type: str,
        scope_value: str,
        agent_role: str,
        text: str,
        rationale: str = "",
        provenance: list[int] | None = None,
        named_sources: bool = False,
        version: int = 1,
    ) -> PromptFragment:
        fragment = PromptFragment(
            tenant_id=self.tenant_id,
            scope_type=scope_type,
            scope_value=scope_value,
            agent_role=agent_role,
            text=text,
        )
        self.session.add(fragment)
        self.session.flush()
        self.session.add(
            PromptFragmentVersion(
                tenant_id=self.tenant_id,
                fragment_id=fragment.id,
                version=version,
                text=text,
                rationale=rationale,
                provenance=provenance or [],
                named_sources=named_sources,
            )
        )
        self.session.commit()
        self.session.refresh(fragment)
        return fragment

    def revise_fragment(
        self,
        fragment: PromptFragment,
        *,
        text: str,
        rationale: str = "",
        provenance: list[int] | None = None,
        named_sources: bool = False,
    ) -> PromptFragment:
        fragment.text = text
        fragment.updated_at = utcnow()
        latest = self.session.scalar(
            select(PromptFragmentVersion.version)
            .where(
                PromptFragmentVersion.tenant_id == self.tenant_id,
                PromptFragmentVersion.fragment_id == fragment.id,
            )
            .order_by(PromptFragmentVersion.version.desc())
            .limit(1)
        )
        self.session.add(
            PromptFragmentVersion(
                tenant_id=self.tenant_id,
                fragment_id=fragment.id,
                version=int(latest or 0) + 1,
                text=text,
                rationale=rationale,
                provenance=provenance or [],
                named_sources=named_sources,
            )
        )
        self.session.commit()
        self.session.refresh(fragment)
        return fragment

    def latest_version(self, fragment_id: int) -> int:
        value = self.session.scalar(
            select(PromptFragmentVersion.version)
            .where(
                PromptFragmentVersion.tenant_id == self.tenant_id,
                PromptFragmentVersion.fragment_id == fragment_id,
            )
            .order_by(PromptFragmentVersion.version.desc())
            .limit(1)
        )
        return int(value or 0)

    def versions(self, fragment_id: int) -> list[PromptFragmentVersion]:
        """Every revision of an instruction, newest first."""
        return list(
            self.session.scalars(
                select(PromptFragmentVersion)
                .where(
                    PromptFragmentVersion.tenant_id == self.tenant_id,
                    PromptFragmentVersion.fragment_id == fragment_id,
                )
                .order_by(PromptFragmentVersion.version.desc())
            )
        )

    def latest_version_row(self, fragment_id: int) -> PromptFragmentVersion | None:
        return self.session.scalar(
            select(PromptFragmentVersion)
            .where(
                PromptFragmentVersion.tenant_id == self.tenant_id,
                PromptFragmentVersion.fragment_id == fragment_id,
            )
            .order_by(PromptFragmentVersion.version.desc())
            .limit(1)
        )

    def retire_fragment(self, fragment: PromptFragment) -> PromptFragment:
        fragment.active = False
        fragment.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(fragment)
        return fragment

    # commits
    def commits(self, limit: int = 100) -> list[PromptCommit]:
        stmt = (
            select(PromptCommit)
            .where(PromptCommit.tenant_id == self.tenant_id)
            .order_by(PromptCommit.id.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt))

    def commit(self, commit_id: int) -> PromptCommit | None:
        return self.session.scalar(
            select(PromptCommit).where(
                PromptCommit.tenant_id == self.tenant_id, PromptCommit.id == commit_id
            )
        )

    def latest_commit(self) -> PromptCommit | None:
        return self.session.scalar(
            select(PromptCommit)
            .where(PromptCommit.tenant_id == self.tenant_id)
            .order_by(PromptCommit.id.desc())
            .limit(1)
        )

    def add_commit(
        self,
        *,
        message: str,
        snapshot: list,
        parent_id: int | None = None,
        tag: str | None = None,
    ) -> PromptCommit:
        commit = PromptCommit(
            tenant_id=self.tenant_id,
            parent_id=parent_id,
            message=message,
            snapshot=snapshot,
            tag=tag,
        )
        self.session.add(commit)
        self.session.commit()
        self.session.refresh(commit)
        return commit

    def set_tag(self, commit: PromptCommit, tag: str) -> PromptCommit:
        commit.tag = tag
        self.session.commit()
        self.session.refresh(commit)
        return commit


class AudioRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        article_id: int,
        *,
        provider: str,
        voice: str,
        script: str = "",
        fmt: str = "mp3",
    ) -> AudioTrack:
        row = AudioTrack(
            tenant_id=self.tenant_id,
            run_id=run_id,
            article_id=article_id,
            provider=provider,
            voice=voice,
            script=script,
            format=fmt,
            chars=len(script),
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get(self, audio_id: int) -> AudioTrack | None:
        return self.session.scalar(
            select(AudioTrack).where(
                AudioTrack.tenant_id == self.tenant_id, AudioTrack.id == audio_id
            )
        )

    def latest_for_run(self, run_id: int) -> AudioTrack | None:
        return self.session.scalar(
            select(AudioTrack)
            .where(AudioTrack.tenant_id == self.tenant_id, AudioTrack.run_id == run_id)
            .order_by(AudioTrack.id.desc())
            .limit(1)
        )

    def latest_ready_for_run(self, run_id: int) -> AudioTrack | None:
        return self.session.scalar(
            select(AudioTrack)
            .where(
                AudioTrack.tenant_id == self.tenant_id,
                AudioTrack.run_id == run_id,
                AudioTrack.status == "ready",
                AudioTrack.audio_key.is_not(None),
            )
            .order_by(AudioTrack.id.desc())
            .limit(1)
        )

    def ready_run_ids(self, run_ids: list[int]) -> set[int]:
        """Runs among `run_ids` that have a synthesized narration ready to play."""
        if not run_ids:
            return set()
        rows = self.session.execute(
            select(AudioTrack.run_id).where(
                AudioTrack.tenant_id == self.tenant_id,
                AudioTrack.run_id.in_(run_ids),
                AudioTrack.status == "ready",
                AudioTrack.audio_key.is_not(None),
            )
        ).scalars()
        return {int(run_id) for run_id in rows}

    def active_for_run(self, run_id: int) -> AudioTrack | None:
        return self.session.scalar(
            select(AudioTrack)
            .where(
                AudioTrack.tenant_id == self.tenant_id,
                AudioTrack.run_id == run_id,
                AudioTrack.status.in_(("queued", "synthesizing", "scripting")),
            )
            .order_by(AudioTrack.id.desc())
            .limit(1)
        )

    def incomplete(self) -> list[AudioTrack]:
        return list(
            self.session.scalars(
                select(AudioTrack).where(
                    AudioTrack.tenant_id == self.tenant_id,
                    AudioTrack.status.in_(("queued", "synthesizing", "scripting")),
                )
            )
        )

    def update(self, audio: AudioTrack, **fields) -> AudioTrack:
        for key, value in fields.items():
            if hasattr(audio, key):
                setattr(audio, key, value)
        audio.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(audio)
        return audio


class FigureRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def list_for_run(self, run_id: int) -> list[Figure]:
        return list(
            self.session.scalars(
                select(Figure)
                .where(Figure.tenant_id == self.tenant_id, Figure.run_id == run_id)
                .order_by(Figure.id)
            )
        )

    def get(self, run_id: int, key: str) -> Figure | None:
        return self.session.scalar(
            select(Figure).where(
                Figure.tenant_id == self.tenant_id,
                Figure.run_id == run_id,
                Figure.key == key,
            )
        )

    def sync_specs(self, run_id: int, article_id: int, specs: list[dict]) -> list[str]:
        """Make the run's figures match the drafter's latest requests.

        A figure whose request did not change keeps its finished image, so a redraft does
        not pay to regenerate it. Changed requests start over; dropped ones are removed.
        Returns the keys that need generating.
        """
        existing = {row.key: row for row in self.list_for_run(run_id)}
        wanted: list[str] = []
        pending: list[str] = []
        for spec in specs:
            key = str(spec.get("id") or "").strip()
            if not key or key in wanted:
                continue
            wanted.append(key)
            values = {
                "engine": spec.get("engine") or "image",
                "alt": spec.get("alt") or "",
                "caption": spec.get("caption") or "",
                "prompt": spec.get("prompt") or "",
                "aspect_ratio": spec.get("aspect_ratio") or "16:9",
                "scene": spec.get("scene") or None,
            }
            row = existing.get(key)
            if row is None:
                row = Figure(
                    tenant_id=self.tenant_id,
                    run_id=run_id,
                    article_id=article_id,
                    key=key,
                    status="pending",
                    **values,
                )
                self.session.add(row)
                pending.append(key)
                continue
            row.article_id = article_id
            changed = any(
                getattr(row, field) != values[field]
                for field in ("engine", "prompt", "aspect_ratio", "scene")
            )
            row.alt = values["alt"]
            row.caption = values["caption"]
            if changed:
                for field in ("engine", "prompt", "aspect_ratio", "scene"):
                    setattr(row, field, values[field])
                row.status = "pending"
                row.asset_key = None
                row.error = None
            if row.status != "ready":
                pending.append(key)
        for key, row in existing.items():
            if key not in wanted:
                self.session.delete(row)
        self.session.commit()
        return pending

    def update(self, figure: Figure, **fields) -> Figure:  # type: ignore[no-untyped-def]
        for key, value in fields.items():
            if hasattr(figure, key):
                setattr(figure, key, value)
        figure.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(figure)
        return figure

    def stuck(self) -> list[Figure]:
        """Figures left generating by a daemon that stopped mid-way."""
        return list(
            self.session.scalars(
                select(Figure).where(
                    Figure.tenant_id == self.tenant_id, Figure.status == "generating"
                )
            )
        )


class PublicationRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        article_id: int,
        *,
        target: str,
        mode: str,
        status: str,
        wp_post_id: int | None = None,
        url: str | None = None,
        site_url: str = "",
        published_at=None,
        article_updated_at=None,
    ) -> Publication:
        row = Publication(
            tenant_id=self.tenant_id,
            run_id=run_id,
            article_id=article_id,
            target=target,
            mode=mode,
            status=status,
            wp_post_id=wp_post_id,
            url=url,
            site_url=site_url or "",
            published_at=published_at if published_at is not None else (
                utcnow() if status == "published" else None
            ),
            article_updated_at=article_updated_at,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get(self, publication_id: int) -> Publication | None:
        return self.session.scalar(
            select(Publication).where(
                Publication.tenant_id == self.tenant_id, Publication.id == publication_id
            )
        )

    def latest_for_run(self, run_id: int) -> Publication | None:
        return self.session.scalar(
            select(Publication)
            .where(Publication.tenant_id == self.tenant_id, Publication.run_id == run_id)
            .order_by(Publication.id.desc())
            .limit(1)
        )

    def latest_wordpress_for_run(self, run_id: int) -> Publication | None:
        return self.session.scalar(
            select(Publication)
            .where(
                Publication.tenant_id == self.tenant_id,
                Publication.run_id == run_id,
                Publication.target == "wordpress",
                Publication.wp_post_id.is_not(None),
            )
            .order_by(Publication.id.desc())
            .limit(1)
        )

    def uploaded_audio(self, run_id: int, audio_key: str, site_url: str) -> Publication | None:
        """The latest successful post of this run that already carries this narration file."""
        if not audio_key:
            return None
        return self.session.scalar(
            select(Publication)
            .where(
                Publication.tenant_id == self.tenant_id,
                Publication.run_id == run_id,
                Publication.target == "wordpress",
                Publication.status.in_(("draft", "scheduled", "published")),
                Publication.audio_key == audio_key,
                Publication.audio_url.is_not(None),
                Publication.site_url == site_url,
            )
            .order_by(Publication.id.desc())
            .limit(1)
        )

    def scheduled(self) -> list[Publication]:
        """WordPress posts waiting for their scheduled time."""
        return list(
            self.session.scalars(
                select(Publication).where(
                    Publication.tenant_id == self.tenant_id,
                    Publication.target == "wordpress",
                    Publication.status == "scheduled",
                )
            )
        )

    def uploaded_video(self, run_id: int, video_key: str, site_url: str) -> Publication | None:
        """The latest successful post of this run that already carries this video file."""
        if not video_key:
            return None
        return self.session.scalar(
            select(Publication)
            .where(
                Publication.tenant_id == self.tenant_id,
                Publication.run_id == run_id,
                Publication.target == "wordpress",
                Publication.status.in_(("draft", "scheduled", "published")),
                Publication.video_key == video_key,
                Publication.video_url.is_not(None),
                Publication.site_url == site_url,
            )
            .order_by(Publication.id.desc())
            .limit(1)
        )

    def has_published_for_run(self, run_id: int) -> bool:
        """True when the run has a live publication (not a draft or failed attempt)."""
        return (
            self.session.scalar(
                select(Publication.id)
                .where(
                    Publication.tenant_id == self.tenant_id,
                    Publication.run_id == run_id,
                    Publication.status == "published",
                )
                .limit(1)
            )
            is not None
        )

    def published_wordpress_run_ids(self) -> list[int]:
        """Runs whose latest WordPress publication is a live post with a known post id."""
        rows = self.session.scalars(
            select(Publication)
            .where(
                Publication.tenant_id == self.tenant_id,
                Publication.target == "wordpress",
                Publication.wp_post_id.is_not(None),
            )
            .order_by(Publication.id.desc())
        )
        seen: set[int] = set()
        live: list[int] = []
        for row in rows:
            if row.run_id in seen:
                continue
            seen.add(row.run_id)
            if row.status == "published":
                live.append(row.run_id)
        return sorted(live)

    def live_wordpress_posts(self, limit: int = 50) -> list[Publication]:
        """Each run's latest WordPress publication when it is live, newest first."""
        rows = self.session.scalars(
            select(Publication)
            .where(
                Publication.tenant_id == self.tenant_id,
                Publication.target == "wordpress",
            )
            .order_by(Publication.id.desc())
        )
        seen: set[int] = set()
        live: list[Publication] = []
        for row in rows:
            if row.run_id in seen:
                continue
            seen.add(row.run_id)
            if row.status == "published":
                live.append(row)
                if len(live) >= limit:
                    break
        return live

    def update(self, publication: Publication, **fields) -> Publication:
        for key, value in fields.items():
            if hasattr(publication, key):
                setattr(publication, key, value)
        publication.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(publication)
        return publication


class PerformanceRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        source: str = "manual",
        views: int = 0,
        clicks: int = 0,
        impressions: int = 0,
        ctr: float | None = None,
        avg_position: float | None = None,
        raw: dict | None = None,
    ) -> PerformanceMetric:
        row = PerformanceMetric(
            tenant_id=self.tenant_id,
            run_id=run_id,
            source=source,
            views=views,
            clicks=clicks,
            impressions=impressions,
            ctr=ctr,
            avg_position=avg_position,
            raw=raw or {},
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def latest_for_run(self, run_id: int) -> PerformanceMetric | None:
        return self.session.scalar(
            select(PerformanceMetric)
            .where(
                PerformanceMetric.tenant_id == self.tenant_id,
                PerformanceMetric.run_id == run_id,
            )
            .order_by(PerformanceMetric.id.desc())
            .limit(1)
        )

    def history(self, run_id: int, limit: int = 30) -> list[PerformanceMetric]:
        rows = list(
            self.session.scalars(
                select(PerformanceMetric)
                .where(
                    PerformanceMetric.tenant_id == self.tenant_id,
                    PerformanceMetric.run_id == run_id,
                )
                .order_by(PerformanceMetric.id.desc())
                .limit(limit)
            )
        )
        return list(reversed(rows))

    def latest_all(self) -> list[PerformanceMetric]:
        """Latest metric row per run."""
        rows = list(
            self.session.scalars(
                select(PerformanceMetric)
                .where(PerformanceMetric.tenant_id == self.tenant_id)
                .order_by(PerformanceMetric.id.desc())
            )
        )
        seen: set[int] = set()
        latest: list[PerformanceMetric] = []
        for row in rows:
            if row.run_id not in seen:
                seen.add(row.run_id)
                latest.append(row)
        return latest


class ProposalRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create(
        self,
        run_id: int,
        *,
        headline: str,
        rationale: str = "",
        evidence: str = "",
        proposed_markdown: str = "",
    ) -> EditProposal:
        row = EditProposal(
            tenant_id=self.tenant_id,
            run_id=run_id,
            headline=headline,
            rationale=rationale,
            evidence=evidence,
            proposed_markdown=proposed_markdown,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get(self, proposal_id: int) -> EditProposal | None:
        return self.session.scalar(
            select(EditProposal).where(
                EditProposal.tenant_id == self.tenant_id, EditProposal.id == proposal_id
            )
        )

    def for_run(self, run_id: int) -> list[EditProposal]:
        return list(
            self.session.scalars(
                select(EditProposal)
                .where(EditProposal.tenant_id == self.tenant_id, EditProposal.run_id == run_id)
                .order_by(EditProposal.id.desc())
            )
        )

    def pending(self) -> list[EditProposal]:
        return list(
            self.session.scalars(
                select(EditProposal)
                .where(
                    EditProposal.tenant_id == self.tenant_id,
                    EditProposal.status == "proposed",
                )
                .order_by(EditProposal.id.desc())
            )
        )

    def update(self, proposal: EditProposal, **fields) -> EditProposal:
        for key, value in fields.items():
            if hasattr(proposal, key):
                setattr(proposal, key, value)
        proposal.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(proposal)
        return proposal


class ChannelRepository:
    def __init__(self, session: Session, tenant_id: str = DEFAULT_TENANT) -> None:
        self.session = session
        self.tenant_id = tenant_id

    def create_pairing(
        self, channel: str, code: str, expires_at
    ) -> ChannelLink:  # type: ignore[no-untyped-def]
        row = ChannelLink(
            tenant_id=self.tenant_id,
            channel=channel,
            pairing_code=code,
            code_expires_at=expires_at,
        )
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def by_code(self, channel: str, code: str) -> ChannelLink | None:
        return self.session.scalar(
            select(ChannelLink).where(
                ChannelLink.tenant_id == self.tenant_id,
                ChannelLink.channel == channel,
                ChannelLink.pairing_code == code,
            )
        )

    def linked(self, channel: str) -> list[ChannelLink]:
        return list(
            self.session.scalars(
                select(ChannelLink).where(
                    ChannelLink.tenant_id == self.tenant_id,
                    ChannelLink.channel == channel,
                    ChannelLink.chat_id.is_not(None),
                )
            )
        )

    def is_linked(self, channel: str, chat_id: str) -> bool:
        return (
            self.session.scalar(
                select(ChannelLink.id).where(
                    ChannelLink.tenant_id == self.tenant_id,
                    ChannelLink.channel == channel,
                    ChannelLink.chat_id == chat_id,
                )
            )
            is not None
        )

    def link_chat(self, link: ChannelLink, chat_id: str, username: str | None) -> ChannelLink:
        link.chat_id = chat_id
        link.username = username
        link.pairing_code = None
        link.code_expires_at = None
        link.updated_at = utcnow()
        self.session.commit()
        self.session.refresh(link)
        return link

    def unlink_all(self, channel: str) -> int:
        rows = self.linked(channel)
        for row in rows:
            self.session.delete(row)
        self.session.commit()
        return len(rows)


def audio_to_dict(audio: AudioTrack) -> dict:
    return {
        "id": audio.id,
        "run_id": audio.run_id,
        "status": audio.status,
        "provider": audio.provider,
        "voice": audio.voice,
        "format": audio.format,
        "script": audio.script,
        "chars": audio.chars,
        "cost_usd": audio.cost_usd,
        "duration_s": audio.duration_s,
        "error": audio.error,
        "has_audio": bool(audio.audio_key),
        "audio_key": audio.audio_key,
        "created_at": audio.created_at.isoformat() if audio.created_at else None,
        "updated_at": audio.updated_at.isoformat() if audio.updated_at else None,
    }


def figure_spec(figure: Figure) -> dict:
    """The drafter's request for a figure, as the drafter wrote it."""
    spec = {
        "id": figure.key,
        "engine": figure.engine,
        "alt": figure.alt,
        "caption": figure.caption,
        "aspect_ratio": figure.aspect_ratio,
    }
    if figure.engine == "manim":
        spec["scene"] = figure.scene or {}
    else:
        spec["prompt"] = figure.prompt
    return spec


def figure_to_dict(figure: Figure) -> dict:
    return {
        "id": figure.id,
        "key": figure.key,
        "run_id": figure.run_id,
        "engine": figure.engine,
        "alt": figure.alt,
        "caption": figure.caption,
        "prompt": figure.prompt,
        "aspect_ratio": figure.aspect_ratio,
        "scene": figure.scene,
        "status": figure.status,
        "model": figure.model,
        "cost_usd": figure.cost_usd,
        "attempts": figure.attempts,
        "error": figure.error,
        "has_file": bool(figure.asset_key),
        # Changes whenever a new image is made, so the browser never shows a stale copy.
        "version": figure.attempts,
        "updated_at": figure.updated_at.isoformat() if figure.updated_at else None,
    }


def publication_to_dict(publication: Publication) -> dict:
    return {
        "id": publication.id,
        "run_id": publication.run_id,
        "target": publication.target,
        "mode": publication.mode,
        "status": publication.status,
        "wp_post_id": publication.wp_post_id,
        "url": publication.url,
        "site_url": publication.site_url or "",
        "audio_url": publication.audio_url or None,
        "video_url": publication.video_url or None,
        "video_poster_url": publication.video_poster_url or None,
        "article_updated_at": (
            publication.article_updated_at.isoformat() if publication.article_updated_at else None
        ),
        "error": publication.error,
        "published_at": (
            publication.published_at.isoformat() if publication.published_at else None
        ),
    }


def metric_to_dict(metric: PerformanceMetric) -> dict:
    return {
        "id": metric.id,
        "run_id": metric.run_id,
        "source": metric.source,
        "views": metric.views,
        "clicks": metric.clicks,
        "impressions": metric.impressions,
        "ctr": metric.ctr,
        "avg_position": metric.avg_position,
        "raw": metric.raw or {},
        # Jetpack Stats reports these alongside views; manual entries have none.
        "likes": int((metric.raw or {}).get("likes") or 0),
        "comments": int((metric.raw or {}).get("comments") or 0),
        "collected_at": metric.collected_at.isoformat() if metric.collected_at else None,
    }


def proposal_to_dict(proposal: EditProposal) -> dict:
    return {
        "id": proposal.id,
        "run_id": proposal.run_id,
        "status": proposal.status,
        "headline": proposal.headline,
        "rationale": proposal.rationale,
        "evidence": proposal.evidence,
        "proposed_markdown": proposal.proposed_markdown,
        "applied_version": proposal.applied_version,
        "created_at": proposal.created_at.isoformat() if proposal.created_at else None,
    }


def channel_to_dict(link: ChannelLink) -> dict:
    return {
        "id": link.id,
        "channel": link.channel,
        "chat_id": link.chat_id,
        "username": link.username,
        "linked": bool(link.chat_id),
        "pairing_code": link.pairing_code,
        "code_expires_at": link.code_expires_at.isoformat() if link.code_expires_at else None,
    }


def article_to_dict(article: Article) -> dict:
    return {
        "id": article.id,
        "title": article.title,
        "markdown": article.markdown,
        "summary": article.summary,
        "category": article.category,
        "tags": article.tags or [],
        "storyboard": article.storyboard or {},
        "seo_review": article.seo_review or {},
        "blocks": article.blocks or [],
        "status": article.status,
    }


def run_to_dict(run: Run) -> dict:
    return {
        "id": run.id,
        "topic": run.topic,
        "status": run.status,
        "usage": run.usage or {},
        "agent_usage": run.agent_usage or {},
        "verdict": run.verdict,
        "verdict_reason": run.verdict_reason,
        "verdict_comment": run.verdict_comment,
        "error": run.error,
        "redone_as": (run.config or {}).get("redone_as"),
        # The editor's chosen post format (video, audio or text), or None when not chosen.
        "post_format": (run.config or {}).get("post_format"),
        "redo_of": ((run.config or {}).get("prior_feedback") or {}).get("run_id"),
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "updated_at": run.updated_at.isoformat() if run.updated_at else None,
    }


def brief_to_dict(brief: ResearchBrief) -> dict:
    return {
        "id": brief.id,
        "angle": brief.angle,
        "thesis": brief.thesis,
        "outline": brief.outline or [],
        "key_claims": brief.key_claims or [],
        "open_questions": brief.open_questions or [],
        "uncertainties": brief.uncertainties or [],
        "suggested_feedback": brief.suggested_feedback or [],
        "category": brief.category or "",
        "tags": brief.tags or [],
        "scopes_locked": bool(brief.scopes_locked),
    }


def source_to_dict(source: Source) -> dict:
    return {
        "id": source.id,
        "url": source.url,
        "title": source.title,
        "snippet": source.snippet,
        "page_age": source.page_age,
        "status": source.status,
        "note": source.note,
    }


def feedback_to_dict(row: Feedback) -> dict:
    meta = dict(row.weight_meta or {})
    related = [int(rid) for rid in (row.related_run_ids or [])]
    run_ids = related if related else [row.run_id]
    cats = list(getattr(row, "categories", None) or [])
    return {
        "id": row.id,
        "run_id": row.run_id,
        "run_ids": run_ids,
        "is_combined": len(run_ids) > 1,
        "stage": infer_feedback_stage(row.target_type, getattr(row, "stage", None)),
        "target_type": row.target_type,
        "target_id": row.target_id,
        "section_heading": meta.get("section_heading") or None,
        "verdict": row.verdict,
        "categories": cats,
        "category_labels": category_labels(cats),
        "reasons": row.reasons,
        "quote": getattr(row, "quote", "") or "",
        "comment": row.comment,
        "weight": round(float(row.weight or 1.0), 3),
        "weight_source": row.weight_source or "default",
        "weight_model": row.weight_model,
        "weight_meta": meta,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def reference_to_dict(reference: Reference) -> dict:
    return {
        "id": reference.id,
        "filename": reference.filename,
        "content_type": reference.content_type,
        "size": reference.size,
        "has_text": bool(reference.text),
        "url": f"/api/v1/runs/{reference.run_id}/references/{reference.id}/file",
    }
