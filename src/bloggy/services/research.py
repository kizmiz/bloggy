"""Run orchestration: research, draft, SEO review, feedback, prompt learning and costs."""

from __future__ import annotations

import io
import json
import logging
import mimetypes
import os
import re
import threading
import time
import uuid
import zipfile
from collections import Counter
from collections.abc import Callable
from datetime import UTC
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from bloggy.agents.drafter import DraftError, drafter_system_prompt, run_drafter
from bloggy.agents.errors import clean_error_text
from bloggy.agents.managing_editor import ManagingEditorError
from bloggy.agents.narrator import NarratorError
from bloggy.agents.refiner import RefinerError, run_refiner
from bloggy.agents.researcher import ResearchError, run_researcher
from bloggy.agents.schemas import (
    ArticleDraft,
    RefinementProposal,
    SeoReview,
)
from bloggy.agents.schemas import ResearchBrief as BriefOutput
from bloggy.agents.seo import SeoError, run_seo, seo_system_prompt
from bloggy.agents.usage import USAGE_LOCK, merge_usage
from bloggy.core.assets import LocalAssetStore, get_asset_store
from bloggy.core.config import Config, bloggy_home, load_config
from bloggy.core.db import session_scope
from bloggy.core.feedback_taxonomy import category_labels, normalize_feedback_categories
from bloggy.core.jsonutil import jsonable
from bloggy.core.models import DEFAULT_TENANT, Feedback
from bloggy.core.prompts import researcher_system_prompt
from bloggy.core.repositories import (
    ArticleRepository,
    AudioRepository,
    BriefRepository,
    EventRepository,
    FeedbackRepository,
    FigureRepository,
    JobRepository,
    PerformanceRepository,
    ProfileRepository,
    ProposalRepository,
    PublicationRepository,
    ReferenceRepository,
    RunRepository,
    SnapshotRepository,
    SourceRepository,
    VideoRepository,
    article_to_dict,
    audio_to_dict,
    brief_to_dict,
    feedback_to_dict,
    figure_spec,
    figure_to_dict,
    infer_feedback_stage,
    metric_to_dict,
    profile_to_dict,
    proposal_to_dict,
    publication_to_dict,
    reference_to_dict,
    run_to_dict,
    source_to_dict,
    video_to_dict,
)
from bloggy.core.telemetry import span
from bloggy.providers.search import SearchError, get_search_provider
from bloggy.providers.search.base import url_key
from bloggy.providers.tts import TTSError
from bloggy.providers.wordpress import WordPressError
from bloggy.services.decision_weights import (
    DecisionWeight,
    coerce_decision_weight,
    heuristic_weight,
    weigh_decision,
)
from bloggy.services.export import (
    display_markdown,
    embed_storyboard,
    extract_structured_data,
    figure_keys_in,
    render_article_document,
    resolve_figure_refs,
    strip_block_markers,
    strip_script_blocks,
    strip_storyboard_fence,
)
from bloggy.services.post_format import (
    run_post_format,
    suggest_post_format_with_reason,
)
from bloggy.services.prompts import PromptStore
from bloggy.video.storyboard import MANIM_CREDIT, normalize_storyboard, render_srt

log = logging.getLogger("bloggy.research")

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".csv", ".json", ".yaml", ".yml"}
SUPPORTED_BINARY_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "application/pdf",
}


def extract_reference_text(filename: str, content_type: str, data: bytes) -> str | None:
    """Extract readable text from text, PDF and DOCX references (first 20k chars)."""
    suffix = Path(filename).suffix.lower()
    if suffix in TEXT_SUFFIXES or content_type.startswith("text/"):
        return data.decode("utf-8", errors="replace")[:20000]
    if suffix == ".pdf" or content_type == "application/pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            parts: list[str] = []
            for page in reader.pages[:25]:
                parts.append(page.extract_text() or "")
                if sum(len(part) for part in parts) >= 20000:
                    break
            text = "\n".join(parts).strip()
            return text[:20000] if text else None
        except Exception:  # noqa: BLE001 - unreadable PDF stays stored only
            return None
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
            texts = [
                node.text
                for node in root.iter()
                if node.tag.endswith("}t") and node.text
            ]
            text = " ".join(texts).strip()
            return text[:20000] if text else None
        except Exception:  # noqa: BLE001 - unreadable DOCX stays stored only
            return None
    return None
DRAFT_TERMINAL = {"research_ready", "research_rejected", "article_ready", "failed"}

_refine_lock = threading.Lock()
_refine_state_lock = threading.Lock()
_refine_active: set[int] = set()
_refine_queued: dict[int, str] = {}
_drafting_lock = threading.Lock()
_drafting_runs: set[int] = set()
_research_lock = threading.Lock()
_research_runs: set[int] = set()


def _run_bounded(semaphore: threading.BoundedSemaphore, target, *args) -> None:
    with semaphore:
        target(*args)


class NotFound(LookupError):
    pass


class InvalidState(RuntimeError):
    pass


def _cost(usage: dict[str, Any] | None) -> float:
    return float((usage or {}).get("cost_usd") or 0)


PRIOR_FEEDBACK_HEADER = "Previous brief on this topic was rejected by the editor."


def _prior_feedback_text(prior: dict[str, Any]) -> str:
    lines = [PRIOR_FEEDBACK_HEADER]
    if prior.get("angle"):
        lines.append(f"Rejected angle: {prior['angle']}")
    if prior.get("thesis"):
        lines.append(f"Rejected thesis: {prior['thesis']}")
    if prior.get("reasons"):
        lines.append(f"Why: {prior['reasons']}")
    if prior.get("comment"):
        lines.append(f"Editor note: {prior['comment']}")
    if prior.get("additional_notes"):
        lines.append("Additional research feedback:")
        for note in prior["additional_notes"]:
            lines.append(f"- {note}")
    if prior.get("rejected_urls"):
        lines.append("Do not use these rejected sources: " + ", ".join(prior["rejected_urls"]))
    lines.append("Take a different angle that addresses this feedback.")
    return "\n".join(lines)


def _source_evidence(source_repo, row) -> dict[str, Any]:  # type: ignore[no-untyped-def]
    if row.target_type != "source" or not row.target_id:
        return {}
    try:
        source = source_repo.get(int(row.target_id))
    except (TypeError, ValueError):
        return {}
    if source is None:
        return {}
    from urllib.parse import urlparse

    return {
        "source": {
            "url": source.url,
            "domain": urlparse(source.url).netloc,
            "title": source.title,
            "note": source.note or "",
        }
    }


def _redo_query(topic: str, prior: dict[str, Any]) -> str:
    parts = [topic]
    if prior.get("reasons"):
        parts.append(f"Previous research was rejected because: {prior['reasons']}")
    if prior.get("comment"):
        parts.append(f"Editor note: {prior['comment']}")
    if prior.get("angle"):
        parts.append(f"Take a different angle than: {prior['angle']}")
    return "\n".join(parts)


def _error_text(exc: Exception) -> str:
    return clean_error_text(str(exc)) or exc.__class__.__name__


def _total_cost(
    agent_usage: dict[str, Any] | None, *, exclude: tuple[str, ...] = ()
) -> float:
    return sum(
        _cost(value)
        for agent, value in (agent_usage or {}).items()
        if agent not in exclude
    )


def add_block_markers(
    markdown: str, keep: dict[str, str] | None = None
) -> tuple[str, list[dict[str, str]]]:
    """Wrap each H2 section in stable markers for section-level feedback.

    ``keep`` maps headings to existing block ids, so a section whose heading survives an
    edit keeps its id and the notes anchored to it.
    """
    reuse = dict(keep or {})
    lines = markdown.splitlines()
    out: list[str] = []
    blocks: list[dict[str, str]] = []
    open_block = False
    for line in lines:
        if line.startswith("## "):
            if open_block:
                out.append("<!-- /bloggy:block -->")
            heading = line[3:].strip()
            block_id = reuse.pop(heading, None) or uuid.uuid4().hex[:8]
            out.append(f"<!-- bloggy:block={block_id} -->")
            blocks.append({"id": block_id, "heading": heading})
            open_block = True
        out.append(line)
    if open_block:
        out.append("<!-- /bloggy:block -->")
    if not blocks:
        block_id = uuid.uuid4().hex[:8]
        out = [f"<!-- bloggy:block={block_id} -->", *out, "<!-- /bloggy:block -->"]
        blocks = [{"id": block_id, "heading": "Article"}]
    return "\n".join(out), blocks


_BLOCK_SPAN = re.compile(
    r"<!--\s*bloggy:block=([a-f0-9]+)\s*-->\s*(.*?)\s*<!--\s*/bloggy:block\s*-->",
    re.DOTALL,
)
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def _plain_text(markdown: str) -> str:
    text = _MD_LINK.sub(r"\1", markdown or "")
    text = re.sub(r"[`*_~#>\[\]]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_article_sections(
    markdown: str, blocks: list[dict[str, Any]] | None = None
) -> list[dict[str, str]]:
    """Return ordered article sections with stable id, heading, markdown and plain text."""
    body = strip_script_blocks(strip_storyboard_fence(markdown or "")).strip()
    if not body:
        return []
    headings_by_id = {
        str(block.get("id")): str(block.get("heading") or "")
        for block in (blocks or [])
        if isinstance(block, dict) and block.get("id")
    }
    sections: list[dict[str, str]] = []
    matches = list(_BLOCK_SPAN.finditer(body))
    if matches:
        preamble = body[: matches[0].start()].strip()
        if preamble:
            sections.append(
                {
                    "id": "lede",
                    "heading": "Opening / Lede",
                    "markdown": preamble,
                    "text": _plain_text(preamble),
                }
            )
        for match in matches:
            block_id = match.group(1)
            sec_md = match.group(2).strip()
            heading = headings_by_id.get(block_id) or ""
            if not heading:
                first_line = sec_md.splitlines()[0] if sec_md else ""
                heading = first_line[3:].strip() if first_line.startswith("## ") else "Section"
            sections.append(
                {
                    "id": block_id,
                    "heading": heading,
                    "markdown": sec_md,
                    "text": _plain_text(sec_md),
                }
            )
        return sections
    return [
        {
            "id": str((blocks or [{}])[0].get("id") or "article"),
            "heading": str((blocks or [{}])[0].get("heading") or "Article"),
            "markdown": body,
            "text": _plain_text(body),
        }
    ]


def _resolve_section_target(
    article,
    *,
    target_id: str | None = None,
    section: str | None = None,
    quote: str = "",
) -> tuple[str | None, str | None, bool]:
    """Resolve a section id & heading from target_id, section selector, or quoted text."""
    if article is None:
        return target_id, None, False
    sections = extract_article_sections(article.markdown, article.blocks)
    by_id = {sec["id"]: sec for sec in sections}
    clean_quote = (quote or "").strip()
    quote_norm = re.sub(r"\s+", " ", clean_quote).casefold()
    quote_plain = _plain_text(clean_quote).casefold()

    def _contains_quote(sec: dict[str, str]) -> bool:
        if not clean_quote:
            return False
        raw_norm = re.sub(r"\s+", " ", sec["markdown"]).casefold()
        if quote_norm and quote_norm in raw_norm:
            return True
        if quote_plain and quote_plain in sec["text"].casefold():
            return True
        return False

    if target_id and target_id in by_id:
        sec = by_id[target_id]
        return sec["id"], sec["heading"], _contains_quote(sec)

    if section:
        selector = section.strip()
        if selector in by_id:
            sec = by_id[selector]
            return sec["id"], sec["heading"], _contains_quote(sec)
        if selector.isdigit():
            idx = int(selector) - 1
            if 0 <= idx < len(sections):
                sec = sections[idx]
                return sec["id"], sec["heading"], _contains_quote(sec)
        low = selector.casefold()
        for sec in sections:
            if sec["heading"].strip().casefold() == low:
                return sec["id"], sec["heading"], _contains_quote(sec)
        for sec in sections:
            if low in sec["heading"].strip().casefold():
                return sec["id"], sec["heading"], _contains_quote(sec)
        available = ", ".join(f"{i + 1}: {s['heading']}" for i, s in enumerate(sections))
        raise ValueError(
            f"Section {section!r} not found. Available sections: {available or 'none'}"
        )

    if clean_quote:
        for sec in sections:
            if _contains_quote(sec):
                return sec["id"], sec["heading"], True

    return target_id, None, False


class ResearchService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        search_factory: Callable[[Config], Any] | None = None,
        researcher: Callable[..., tuple[BriefOutput, dict]] | None = None,
        drafter: Callable[..., tuple[ArticleDraft, dict]] | None = None,
        seo: Callable[..., tuple[SeoReview, dict]] | None = None,
        refiner: Callable[..., tuple[RefinementProposal, dict]] | None = None,
        weigher: Callable[..., tuple[DecisionWeight, dict[str, Any]]] | None = None,
        assets: LocalAssetStore | None = None,
        prompts: PromptStore | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.search_factory = search_factory or get_search_provider
        self.researcher = researcher or run_researcher
        self.drafter = drafter or run_drafter
        self.seo = seo or run_seo
        self.refiner = refiner or run_refiner
        self.weigher = weigher or weigh_decision
        self.assets = assets or get_asset_store(self.config)
        self.prompts = prompts or PromptStore(tenant_id)
        self.prompts.ensure_initial()
        cores = max(1, (os.cpu_count() or 2) // 2)
        limit = max(1, min(self.config.defaults.max_parallel_research, cores))
        self._parallel_limit = limit
        self._research_sem = threading.BoundedSemaphore(limit)
        self._draft_sem = threading.BoundedSemaphore(limit)
        # Called with the run id once a draft is saved; the app wires the figure service
        # here so the images the drafter asked for get made.
        self.on_article_ready: Callable[[int], None] | None = None

    # ---- creation -------------------------------------------------------

    def create_run(
        self,
        topic: str,
        reference_paths: list[str] | None = None,
        *,
        direct_draft: bool = False,
    ) -> dict:
        topic = topic.strip()
        if not topic:
            raise ValueError("Topic cannot be empty")
        prepared: list[tuple[str, bytes, str, str | None]] = []
        to_delete: list[Path] = []
        uploads_root = (bloggy_home() / "uploads").resolve()
        for raw_path in reference_paths or []:
            path = Path(raw_path).expanduser()
            if not path.is_file():
                raise ValueError(f"Reference not found: {path}")
            data = path.read_bytes()
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            text = extract_reference_text(path.name, content_type, data)
            prepared.append((path.name, data, content_type, text))
            try:
                if uploads_root in path.resolve().parents:
                    to_delete.append(path)
            except OSError:
                pass
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).create(
                topic,
                config={
                    "provider": self.config.provider,
                    "model": self.config.model,
                    "search_provider": self.config.search_provider,
                    "decision_model": self.config.decision_model,
                    "direct_draft": bool(direct_draft),
                },
            )
            for name, data, content_type, text in prepared:
                self._store_prepared_reference(session, run.id, name, data, content_type, text)
            EventRepository(session, self.tenant_id).append(
                "run.created",
                entity="run",
                entity_id=str(run.id),
                payload={"topic": topic, "references": len(reference_paths or [])},
            )
            result = self.detail(session, run)
        for path in to_delete:
            try:
                path.unlink()
            except OSError:
                pass
        return result

    def _store_prepared_reference(
        self,
        session,
        run_id: int,
        name: str,
        data: bytes,
        content_type: str,
        text: str | None,
    ) -> None:
        safe_name = name.replace("/", "_")
        asset_key = f"references/{run_id}/{uuid.uuid4().hex[:8]}-{safe_name}"
        self.assets.put(asset_key, data)
        ReferenceRepository(session, self.tenant_id).create(
            run_id,
            filename=name,
            asset_key=asset_key,
            content_type=content_type,
            size=len(data),
            text=text,
        )

    def _scope_rows(
        self, session, *, include_deleted: bool  # type: ignore[no-untyped-def]
    ) -> list[tuple[str, list]]:
        article_rows = ArticleRepository(session, self.tenant_id).taxonomy(
            include_deleted=include_deleted
        )
        brief_rows = BriefRepository(session, self.tenant_id).taxonomy(
            include_deleted=include_deleted
        )
        articles = {run_id: (category, tags) for run_id, category, tags in article_rows}
        briefs = {run_id: (category, tags) for run_id, category, tags in brief_rows}
        merged: list[tuple[str, list]] = []
        for run_id in set(articles) | set(briefs):
            a_category, a_tags = articles.get(run_id, ("", []))
            b_category, b_tags = briefs.get(run_id, ("", []))
            category = a_category or b_category
            tags = list(a_tags) if a_tags else list(b_tags)
            if category or tags:
                merged.append((category, tags))
        return merged

    def _known_scopes(self, session) -> dict[str, list[str]]:  # type: ignore[no-untyped-def]
        cat_counts: dict[str, Counter] = {}
        tag_counts: dict[str, Counter] = {}
        rows = self._scope_rows(session, include_deleted=False)
        for category, tags in rows:
            cleaned = (category or "").strip()
            if cleaned:
                bucket = cat_counts.setdefault(cleaned.casefold(), Counter())
                bucket[cleaned] += 1
            for tag in tags or []:
                cleaned_tag = str(tag).strip()
                if cleaned_tag:
                    bucket = tag_counts.setdefault(cleaned_tag.casefold(), Counter())
                    bucket[cleaned_tag] += 1

        def pick(counts: dict[str, Counter], cap: int) -> list[str]:
            ordered = sorted(
                counts.values(),
                key=lambda counter: (-sum(counter.values()), -max(counter.values())),
            )
            return [counter.most_common(1)[0][0] for counter in ordered[:cap]]

        return {"categories": pick(cat_counts, 20), "tags": pick(tag_counts, 40)}

    def _refresh_config(self) -> None:
        if self._config_is_default:
            self.config = load_config()
            cores = max(1, (os.cpu_count() or 2) // 2)
            limit = max(1, min(self.config.defaults.max_parallel_research, cores))
            if getattr(self, "_parallel_limit", limit) != limit:
                self._parallel_limit = limit
                self._research_sem = threading.BoundedSemaphore(limit)
                self._draft_sem = threading.BoundedSemaphore(limit)

    def _feedback_context(
        self,
        session,
        run,
        *,
        target_type: str,
        target_id: str | None,
        source_note_override: str | None = None,
        section_heading: str | None = None,
        categories: list[str] | None = None,
        quote: str = "",
    ) -> dict[str, Any]:
        stage = infer_feedback_stage(target_type)
        context: dict[str, Any] = {
            "run_id": run.id,
            "topic": run.topic,
            "run_status": run.status,
            "stage": stage,
        }
        if section_heading:
            context["section_heading"] = section_heading
        if categories:
            context["categories"] = list(categories)
            context["category_labels"] = category_labels(categories)
        if quote:
            context["quote"] = quote
        article = ArticleRepository(session, self.tenant_id).get_for_run(run.id)
        brief = BriefRepository(session, self.tenant_id).get_for_run(run.id)
        category = (
            (brief.category if stage == "research" and brief else "")
            or (article.category if article else "")
            or (brief.category if brief else "")
        )
        tags = list(
            (brief.tags if stage == "research" and brief and brief.tags else None)
            or (article.tags if article and article.tags else None)
            or (brief.tags if brief and brief.tags else None)
            or []
        )
        if category:
            context["category"] = category
        if tags:
            context["tags"] = tags
        if stage == "research":
            if brief is not None and brief.angle:
                context["brief_angle"] = brief.angle
            if brief is not None and brief.thesis:
                context["brief_thesis"] = brief.thesis
        else:
            if article is not None and article.title:
                context["article_title"] = article.title
            elif brief is not None and brief.angle:
                context["brief_angle"] = brief.angle
        if target_type == "source" and target_id:
            try:
                source = SourceRepository(session, self.tenant_id).get(int(target_id))
            except (TypeError, ValueError):
                source = None
            if source is not None:
                from urllib.parse import urlparse

                note_value = (
                    source_note_override
                    if source_note_override is not None
                    else (source.note or "")
                )
                context["source"] = {
                    "url": source.url,
                    "domain": urlparse(source.url).netloc,
                    "title": source.title,
                    "note": note_value,
                }
        return context

    def _weigh(
        self,
        *,
        target_type: str,
        verdict: str,
        reasons: list[str] | None,
        comment: str,
        context: dict[str, Any],
        categories: list[str] | None = None,
        quote: str = "",
    ) -> tuple[DecisionWeight, dict[str, Any]]:
        raw_count = context.get("run_count", 1)
        try:
            run_count = max(1, int(raw_count))
        except (TypeError, ValueError):
            run_count = 1
        weigh_context = dict(context)
        if categories:
            weigh_context["categories"] = list(categories)
            weigh_context["category_labels"] = category_labels(categories)
        if quote:
            weigh_context["quote"] = quote
        try:
            weight, usage = self.weigher(
                target_type=target_type,
                verdict=verdict,
                reasons=list(reasons or []),
                comment=comment or "",
                context=weigh_context,
                config=self.config,
            )
        except Exception as exc:  # noqa: BLE001 - weighting must not break a decision
            log.exception("Decision weigher failed; using heuristic weight")
            weight = heuristic_weight(
                target_type=target_type,
                verdict=verdict,
                reasons=reasons,
                comment=comment,
                run_count=run_count,
                categories=categories,
                quote=quote,
                error=_error_text(exc)[:300],
                attempted_model=self.config.decision_model or None,
            )
            usage = {}
        return coerce_decision_weight(weight, usage)

    def _store_feedback(
        self,
        session,
        run_id: int,
        *,
        target_type: str,
        target_id: str | None,
        verdict: str,
        weight: DecisionWeight,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        quote: str = "",
        comment: str = "",
        stage: str | None = None,
        related_run_ids: list[int] | None = None,
        extra_meta: dict[str, Any] | None = None,
    ) -> Feedback:
        meta = weight.to_meta()
        if extra_meta:
            meta.update(extra_meta)
        return FeedbackRepository(session, self.tenant_id).create(
            run_id,
            target_type=target_type,
            target_id=target_id,
            verdict=verdict,
            categories=categories,
            reasons=reasons,
            quote=quote,
            comment=comment,
            stage=stage,
            related_run_ids=related_run_ids,
            weight=weight.weight,
            weight_source=weight.source,
            weight_model=weight.model,
            weight_meta=meta,
        )

    def _create_feedback(
        self,
        session,
        run,
        *,
        target_type: str,
        target_id: str | None,
        verdict: str,
        reasons: list[str] | None = None,
        comment: str = "",
    ) -> tuple[Feedback, dict[str, Any]]:
        context = self._feedback_context(
            session, run, target_type=target_type, target_id=target_id
        )
        weight, usage = self._weigh(
            target_type=target_type,
            verdict=verdict,
            reasons=reasons,
            comment=comment,
            context=context,
        )
        row = self._store_feedback(
            session,
            run.id,
            target_type=target_type,
            target_id=target_id,
            verdict=verdict,
            weight=weight,
            reasons=reasons,
            comment=comment,
        )
        return row, usage

    def _record_weigher_usage(self, run_id: int, usage: dict[str, Any] | None) -> None:
        if not usage:
            return
        if any(
            isinstance(value, (int, float)) and value
            for value in usage.values()
        ):
            self._record_agent(run_id, "weigher", usage)

    def _wait_for_refines(self, timeout: float = 120.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with _refine_state_lock:
                if not _refine_active:
                    return
            time.sleep(0.5)

    # ---- execution ------------------------------------------------------

    def start_async(self, run_id: int) -> bool:
        self._refresh_config()
        with _research_lock:
            if run_id in _research_runs:
                return False
            _research_runs.add(run_id)
        thread = threading.Thread(
            target=self._research_then_draft,
            args=(run_id,),
            daemon=True,
        )
        thread.start()
        return True

    def _research_then_draft(self, run_id: int) -> None:
        with self._research_sem:
            self._execute_safe(run_id, auto_draft=False)
        try:
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                status = run.status if run else None
            if status == "drafting":
                self.start_draft_async(run_id)
        except Exception:  # noqa: BLE001 - never raise from the background wrapper
            log.exception("Could not start deferred draft for run %s", run_id)

    def _execute_safe(self, run_id: int, *, auto_draft: bool = True) -> None:
        try:
            with span("research.run", run_id=run_id):
                try:
                    self.execute(run_id, auto_draft=auto_draft)
                except Exception as exc:  # noqa: BLE001 - make sure the run never hangs
                    log.exception("Research run %s failed", run_id)
                    self._mark_stuck(
                        run_id,
                        stuck=("queued", "researching"),
                        status="failed",
                        exc=exc,
                        event="run.failed",
                    )
        finally:
            with _research_lock:
                _research_runs.discard(run_id)

    def _mark_stuck(
        self,
        run_id: int,
        *,
        stuck: tuple[str, ...],
        status: str,
        exc: Exception,
        event: str,
    ) -> None:
        """Move a run out of an in-flight status after an unexpected worker error."""
        message = _error_text(exc)
        try:
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is None or run.status not in stuck:
                    return
                RunRepository(session, self.tenant_id).update(
                    run, status=status, error=message[:2000]
                )
                for job in JobRepository(session, self.tenant_id).list():
                    if (job.payload or {}).get("run_id") == run_id and job.status in (
                        "queued",
                        "running",
                    ):
                        JobRepository(session, self.tenant_id).update(
                            job, status="failed", error=message[:2000]
                        )
                EventRepository(session, self.tenant_id).append(
                    event,
                    entity="run",
                    entity_id=str(run_id),
                    payload={"error": message[:500]},
                )
        except Exception:  # noqa: BLE001 - never raise from the safety net
            log.exception("Could not record failure for run %s", run_id)

    def execute(self, run_id: int, *, auto_draft: bool = True) -> None:
        self._refresh_config()
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status != "queued":
                return
            RunRepository(session, self.tenant_id).update(run, status="researching")
            job = JobRepository(session, self.tenant_id).create("research", {"run_id": run_id})
            EventRepository(session, self.tenant_id).append(
                "research.started", entity="run", entity_id=str(run_id)
            )
            topic = run.topic
            prior = (run.config or {}).get("prior_feedback") or {}
            ref_rows = ReferenceRepository(session, self.tenant_id).list_for_run(run_id)
            references = [ref.text for ref in ref_rows if ref.text]
            if prior:
                references.insert(0, _prior_feedback_text(prior))
            excluded_urls = set(prior.get("rejected_urls") or [])
            reference_files: list[dict[str, Any]] = []
            for ref in ref_rows:
                if ref.text or len(reference_files) >= 4:
                    continue
                if ref.content_type not in SUPPORTED_BINARY_TYPES:
                    continue
                if ref.size > 5 * 1024 * 1024:
                    continue
                try:
                    with self.assets.open(ref.asset_key) as handle:
                        data = handle.read()
                except Exception as exc:  # noqa: BLE001 - must not fail research
                    log.warning(
                        "Skipping binary reference %s for run %s: %s",
                        ref.asset_key,
                        run_id,
                        exc,
                    )
                    continue
                reference_files.append(
                    {
                        "filename": ref.filename,
                        "media_type": ref.content_type,
                        "data": data,
                    }
                )
            profile = ProfileRepository(session, self.tenant_id).get()
            profile_dict = profile_to_dict(profile) if profile else None
            known_scopes = self._known_scopes(session)

        try:
            search = self.search_factory(self.config)
            query = _redo_query(topic, prior) if prior else topic
            if excluded_urls:
                sources = search.search(query, exclude=excluded_urls)
                excluded_keys = {url_key(url) for url in excluded_urls}
                sources = [
                    source for source in sources if url_key(source.url) not in excluded_keys
                ]
            else:
                sources = search.search(query)
            search_usage = getattr(search, "last_usage", None)
            if not sources:
                if excluded_urls:
                    raise SearchError(
                        "Every source found was rejected earlier. Try a narrower topic."
                    )
                raise SearchError("No sources found for this topic")
            self._wait_for_refines()
            system_text, fragment_ids = self.prompts.assemble(
                researcher_system_prompt(profile_dict), "researcher"
            )
            brief, usage = self.researcher(
                topic=topic,
                sources=sources,
                references=references,
                reference_files=reference_files,
                profile=profile_dict,
                config=self.config,
                system_prompt=system_text,
                known_scopes=known_scopes,
            )
        except Exception as exc:  # noqa: BLE001 - surface on the run
            message = _error_text(exc)
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None:
                    RunRepository(session, self.tenant_id).update(
                        run, status="failed", error=message[:2000]
                    )
                job_row = JobRepository(session, self.tenant_id).get(job.id)
                if job_row is not None:
                    JobRepository(session, self.tenant_id).update(
                        job_row, status="failed", error=message[:2000]
                    )
                EventRepository(session, self.tenant_id).append(
                    "run.failed",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"error": message[:500]},
                )
            return

        capped = _cost(usage) >= self.config.defaults.cost_cap_usd
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            brief_row = BriefRepository(session, self.tenant_id).create(
                run_id,
                angle=brief.angle,
                thesis=brief.thesis,
                outline=brief.outline,
                key_claims=[claim.model_dump() for claim in brief.key_claims],
                open_questions=brief.open_questions,
                uncertainties=brief.uncertainties,
                suggested_feedback=[item.model_dump() for item in brief.suggested_feedback],
                category=brief.category[:120],
                tags=brief.tags,
            )
            SourceRepository(session, self.tenant_id).create_many(
                run_id,
                brief_row.id,
                [source.model_dump(exclude={"content"}) for source in sources],
            )
            SnapshotRepository(session, self.tenant_id).create(
                run_id,
                "researcher",
                system_text,
                {
                    "model": self.config.model,
                    "search_provider": self.config.search_provider,
                    "sources": len(sources),
                    "fragments": fragment_ids,
                },
            )
            direct = bool(run.config.get("direct_draft")) if run is not None else False
            agent_usage = {"research": jsonable(usage)}
            if search_usage:
                agent_usage["search"] = jsonable(search_usage)
            merged_usage = merge_usage(search_usage, jsonable(usage))
            if run is not None:
                RunRepository(session, self.tenant_id).update(
                    run,
                    status="drafting" if direct and not capped else "research_ready",
                    usage=merged_usage,
                    agent_usage=agent_usage,
                    error=(
                        f"Cost cap ${self.config.defaults.cost_cap_usd:.2f} reached during "
                        "research; drafting blocked."
                        if capped
                        else None
                    ),
                    clear_error=not capped,
                )
                if direct and not capped:
                    RunRepository(session, self.tenant_id).update(run, verdict="accept")
            job_row = JobRepository(session, self.tenant_id).get(job.id)
            if job_row is not None:
                JobRepository(session, self.tenant_id).update(
                    job_row, status="completed", progress=100
                )
            EventRepository(session, self.tenant_id).append(
                "research.ready",
                entity="run",
                entity_id=str(run_id),
                payload={"sources": len(sources), "cost_usd": _cost(usage)},
            )
            if direct and not capped:
                EventRepository(session, self.tenant_id).append(
                    "research.accepted",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"auto": True},
                )

        if direct and not capped and auto_draft:
            self._draft_safe(run_id)

    # ---- drafting -------------------------------------------------------

    def _claim_draft(self, run_id: int) -> bool:
        with _drafting_lock:
            if run_id in _drafting_runs:
                return False
            _drafting_runs.add(run_id)
            return True

    def _release_draft(self, run_id: int) -> None:
        with _drafting_lock:
            _drafting_runs.discard(run_id)

    def start_draft_async(self, run_id: int) -> bool:
        self._refresh_config()
        if not self._claim_draft(run_id):
            return False
        try:
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None and run.status in ("research_ready", "research_accepted"):
                    RunRepository(session, self.tenant_id).update(
                        run,
                        status="drafting",
                        verdict="accept" if run.status == "research_ready" else run.verdict,
                        clear_error=True,
                    )
        except Exception:
            self._release_draft(run_id)
            raise
        thread = threading.Thread(
            target=_run_bounded, args=(self._draft_sem, self._draft_safe, run_id, True), daemon=True
        )
        thread.start()
        return True

    def retry_draft(self, run_id: int) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status not in (
                "research_ready",
                "research_accepted",
                "drafting",
                "seo_review",
                "article_rejected",
            ):
                raise InvalidState(f"Run {run_id} is {run.status}, not ready to draft")
            if ArticleRepository(session, self.tenant_id).get_for_run(run_id) is not None:
                if run.status in ("article_rejected", "research_accepted"):
                    config = dict(run.config or {})
                    config["redraft"] = True
                    RunRepository(session, self.tenant_id).update(
                        run,
                        status="research_accepted",
                        config=config,
                        clear_error=True,
                    )
                else:
                    raise InvalidState(f"Run {run_id} already has a draft")
        if not self.start_draft_async(run_id):
            raise InvalidState(f"Run {run_id} is already drafting")
        return self.get_run(run_id)

    def retry_research(self, run_id: int) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status != "failed":
                raise InvalidState(f"Run {run_id} is {run.status}, not failed")
            if BriefRepository(session, self.tenant_id).get_for_run(run_id) is not None:
                raise InvalidState(f"Run {run_id} already has research; retry the draft instead")
            RunRepository(session, self.tenant_id).update(
                run, status="queued", clear_error=True
            )
            EventRepository(session, self.tenant_id).append(
                "research.retried", entity="run", entity_id=str(run_id)
            )
        if not self.start_async(run_id):
            raise InvalidState(f"Run {run_id} is already researching")
        return self.get_run(run_id)

    def redo_research(self, run_id: int) -> dict:
        """Start a fresh research run for a rejected brief, carrying the editor's notes."""
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status != "research_rejected":
                raise InvalidState(f"Run {run_id} is {run.status}, not research_rejected")
            old_config = dict(run.config or {})
            child_id = old_config.get("redone_as")
            if child_id and RunRepository(session, self.tenant_id).get(int(child_id)):
                raise InvalidState(f"Run {run_id} was already researched again as #{child_id}")
            brief = BriefRepository(session, self.tenant_id).get_for_run(run_id)
            earlier = (old_config.get("prior_feedback") or {}).get("rejected_urls") or []
            by_key: dict[str, str] = {url_key(url): url for url in earlier}
            for source in SourceRepository(session, self.tenant_id).list_for_run(run_id):
                if source.status == "rejected":
                    by_key.setdefault(url_key(source.url), source.url)
            rejected_urls = sorted(by_key.values())
            additional_notes: list[str] = []
            for fb in FeedbackRepository(session, self.tenant_id).for_run(run_id):
                if fb.target_type != "research":
                    continue
                if fb.verdict == "reject" and not (len(fb.related_run_ids or []) > 1):
                    continue
                cats = category_labels(getattr(fb, "categories", None) or [])
                parts = [
                    "; ".join(cats),
                    "; ".join(fb.reasons or []),
                    (fb.comment or "").strip(),
                ]
                text = " — ".join(part for part in parts if part)
                if text and text not in additional_notes:
                    additional_notes.append(text)
            prior = {
                "run_id": run_id,
                "angle": brief.angle if brief else "",
                "thesis": brief.thesis if brief else "",
                "reasons": run.verdict_reason or "",
                "comment": run.verdict_comment or "",
                "additional_notes": additional_notes,
                "rejected_urls": rejected_urls,
            }
            config = {k: v for k, v in old_config.items() if k != "redone_as"}
            config["prior_feedback"] = prior
            config["direct_draft"] = False
            new_run = RunRepository(session, self.tenant_id).create(run.topic, config=config)
            RunRepository(session, self.tenant_id).update(
                run, config={**old_config, "redone_as": new_run.id}
            )
            ref_repo = ReferenceRepository(session, self.tenant_id)
            for ref in ref_repo.list_for_run(run_id):
                ref_repo.create(
                    new_run.id,
                    filename=ref.filename,
                    asset_key=ref.asset_key,
                    content_type=ref.content_type,
                    size=ref.size,
                    text=ref.text,
                )
            EventRepository(session, self.tenant_id).append(
                "run.created",
                entity="run",
                entity_id=str(new_run.id),
                payload={"topic": run.topic, "redo_of": run_id},
            )
            new_id = new_run.id
        self.start_async(new_id)
        return self.get_run(new_id)

    def reference_file(self, run_id: int, ref_id: int) -> tuple[str, str, str]:
        with session_scope() as session:
            if RunRepository(session, self.tenant_id).get(run_id) is None:
                raise NotFound(f"Run {run_id} not found")
            ref = next(
                (
                    row
                    for row in ReferenceRepository(session, self.tenant_id).list_for_run(run_id)
                    if row.id == ref_id
                ),
                None,
            )
            if ref is None:
                raise NotFound(f"Reference {ref_id} not found on run {run_id}")
            key, media_type, filename = ref.asset_key, ref.content_type, ref.filename
        if not self.assets.exists(key):
            raise NotFound(f"Reference file {filename} is missing")
        return self.assets.location(key), media_type, filename

    def reference_text(self, run_id: int, ref_id: int) -> dict:
        with session_scope() as session:
            if RunRepository(session, self.tenant_id).get(run_id) is None:
                raise NotFound(f"Run {run_id} not found")
            ref = next(
                (
                    row
                    for row in ReferenceRepository(session, self.tenant_id).list_for_run(run_id)
                    if row.id == ref_id
                ),
                None,
            )
            if ref is None:
                raise NotFound(f"Reference {ref_id} not found on run {run_id}")
            return {
                "id": ref.id,
                "filename": ref.filename,
                "content_type": ref.content_type,
                "text": ref.text or "",
            }

    def redo_article(
        self,
        run_id: int,
        *,
        note: str | None = None,
        categories: list[str] | None = None,
    ) -> dict:
        """Redraft an article in place from the previous version.

        A rejected draft is redrafted from its rejection notes. An accepted (or still
        undecided) draft can be redrafted too, when the editor remembers something to add:
        the note says what, is recorded as draft feedback the agents learn from, and the
        drafter keeps everything else as it was.
        """
        clean_note = (note or "").strip()
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status not in ("article_rejected", "article_accepted", "article_ready"):
                raise InvalidState(
                    f"Run {run_id} is {run.status}; only a finished draft can be redrafted"
                )
            if ArticleRepository(session, self.tenant_id).get_for_run(run_id) is None:
                raise InvalidState(f"Run {run_id} has no draft to redo")
            revision = run.status != "article_rejected"
            if revision and not (clean_note or categories):
                raise InvalidState(
                    "Say what to add or change before redrafting a draft you have not rejected."
                )
        if clean_note or categories:
            # The addition is a draft note like any other: the drafter gets it now and the
            # refiner can learn from it.
            self.submit_feedback(
                run_id,
                target_type="article",
                target_id=None,
                verdict="note",
                categories=categories or [],
                comment=clean_note,
            )
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            config = dict(run.config or {})
            config["redraft"] = True
            if revision:
                config["redraft_revision"] = True
            else:
                config.pop("redraft_revision", None)
            RunRepository(session, self.tenant_id).update(
                run, status="research_accepted", config=config, clear_error=True
            )
            EventRepository(session, self.tenant_id).append(
                "article.redraft",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "reasons": "" if revision else (run.verdict_reason or ""),
                    "comment": clean_note if revision else (run.verdict_comment or ""),
                    "revision": revision,
                },
            )
        if not self.start_draft_async(run_id):
            raise InvalidState(f"Run {run_id} is already drafting")
        return self.get_run(run_id)

    def resume_incomplete(self) -> int:
        queued_ids: list[int] = []
        interrupted_ids: list[int] = []
        draft_ids: list[int] = []
        with session_scope() as session:
            run_repo = RunRepository(session, self.tenant_id)
            queued_ids = [run.id for run in run_repo.list(status="queued", limit=50)]
            interrupted_ids = [run.id for run in run_repo.list(status="researching", limit=50)]
            for status in ("drafting", "seo_review"):
                draft_ids.extend(run.id for run in run_repo.list(status=status, limit=50))
            article_repo = ArticleRepository(session, self.tenant_id)
            for run in run_repo.list(status="research_accepted", limit=50):
                if (
                    run.verdict == "accept"
                    and not run.error
                    and article_repo.get_for_run(run.id) is None
                ):
                    draft_ids.append(run.id)
            for run_id in interrupted_ids:
                run = run_repo.get(run_id)
                if run is not None:
                    run_repo.update(
                        run,
                        status="failed",
                        error="Research interrupted when the daemon restarted.",
                    )
                EventRepository(session, self.tenant_id).append(
                    "run.failed",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"error": "Research interrupted when the daemon restarted."},
                )
        started = 0
        for run_id in queued_ids:
            if self.start_async(run_id):
                started += 1
        for run_id in draft_ids:
            if self.start_draft_async(run_id):
                started += 1
        return started

    def _draft_safe(self, run_id: int, claimed: bool = False) -> None:
        if not claimed and not self._claim_draft(run_id):
            log.info("Run %s is already drafting; skipping duplicate", run_id)
            return
        with span("draft.run", run_id=run_id):
            try:
                self.draft(run_id)
            except Exception as exc:  # noqa: BLE001 - make sure the run never hangs
                log.exception("Drafting run %s failed", run_id)
                self._mark_stuck(
                    run_id,
                    stuck=("drafting", "seo_review"),
                    status="research_accepted",
                    exc=exc,
                    event="draft.failed",
                )
            finally:
                self._release_draft(run_id)

    def draft(self, run_id: int) -> None:
        self._refresh_config()
        cap = self.config.defaults.cost_cap_usd
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status not in (
                "research_ready",
                "research_accepted",
                "drafting",
                "seo_review",
            ):
                raise InvalidState(f"Run {run_id} is {run.status}, not ready to draft")
            if _total_cost(run.agent_usage, exclude=("refiner", "weigher")) >= cap:
                RunRepository(session, self.tenant_id).update(
                    run,
                    status="research_accepted",
                    error=f"Cost cap ${cap:.2f} reached; drafting blocked.",
                )
                EventRepository(session, self.tenant_id).append(
                    "draft.blocked",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"reason": "cost_cap"},
                )
                return
            RunRepository(session, self.tenant_id).update(
                run,
                status="drafting",
                verdict="accept" if run.status == "research_ready" else run.verdict,
                clear_error=True,
            )
            job = JobRepository(session, self.tenant_id).create("draft", {"run_id": run_id})
            EventRepository(session, self.tenant_id).append(
                "draft.started", entity="run", entity_id=str(run_id)
            )
            brief = BriefRepository(session, self.tenant_id).get_for_run(run_id)
            if brief is None:
                raise InvalidState(f"Run {run_id} has no research brief")
            brief_dict = brief_to_dict(brief)
            redraft_previous: dict[str, Any] | None = None
            existing_blocks: dict[str, str] = {}
            run_config = dict(run.config or {})
            revision_redraft = bool(run_config.get("redraft_revision"))
            if run_config.get("redraft"):
                existing_article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if existing_article is not None:
                    redraft_previous = {
                        "markdown": existing_article.markdown,
                        # Accepted drafts are revised, not rewritten: keep what is there.
                        "revision": revision_redraft,
                        "figures": [
                            figure_spec(row)
                            for row in FigureRepository(session, self.tenant_id).list_for_run(
                                run_id
                            )
                        ],
                    }
                    existing_blocks = {
                        str(block.get("id")): str(block.get("heading") or "")
                        for block in (existing_article.blocks or [])
                        if isinstance(block, dict) and block.get("id")
                    }
                run_config.pop("redraft", None)
                run_config.pop("redraft_revision", None)
                RunRepository(session, self.tenant_id).update(run, config=run_config)
            all_feedback = FeedbackRepository(session, self.tenant_id).for_run(run_id)
            research_fb: list[dict[str, Any]] = []
            draft_fb: list[dict[str, Any]] = []
            for fb in all_feedback:
                stage = infer_feedback_stage(fb.target_type, getattr(fb, "stage", None))
                cats = list(getattr(fb, "categories", None) or [])
                quoted = (getattr(fb, "quote", "") or "").strip()
                has_note = (
                    bool(fb.reasons)
                    or bool((fb.comment or "").strip())
                    or bool(cats)
                    or bool(quoted)
                )
                if not has_note:
                    continue
                if stage == "research" and fb.target_type == "research":
                    res_item: dict[str, Any] = {
                        "verdict": fb.verdict,
                        "reasons": list(fb.reasons or []),
                        "comment": fb.comment or "",
                        "combined": len(fb.related_run_ids or []) > 1,
                    }
                    if cats:
                        res_item["categories"] = category_labels(cats)
                    research_fb.append(res_item)
                elif stage == "draft" and fb.verdict != "published":
                    item: dict[str, Any] = {
                        "target_type": fb.target_type,
                        "verdict": fb.verdict,
                        "reasons": list(fb.reasons or []),
                        "comment": fb.comment or "",
                    }
                    if cats:
                        item["categories"] = category_labels(cats)
                    if quoted:
                        item["quote"] = quoted
                    section_heading = (fb.weight_meta or {}).get("section_heading")
                    if (fb.weight_meta or {}).get("figure"):
                        item["figure"] = fb.weight_meta["figure"]
                    if fb.target_id:
                        item["target_id"] = fb.target_id
                        if section_heading:
                            item["section"] = section_heading
                        elif fb.target_type == "section" and fb.target_id in existing_blocks:
                            item["section"] = existing_blocks[fb.target_id]
                    draft_fb.append(item)
            if research_fb:
                brief_dict["research_feedback"] = research_fb
            if draft_fb:
                brief_dict["draft_feedback"] = draft_fb
            if (run.verdict_reason or run.verdict_comment) and not revision_redraft:
                brief_dict["editor_notes"] = {
                    "reasons": run.verdict_reason or "",
                    "comment": run.verdict_comment or "",
                }
            elif research_fb or draft_fb:
                latest_fb = (draft_fb or research_fb)[-1]
                note_reasons = [
                    *(latest_fb.get("categories") or []),
                    *(latest_fb.get("reasons") or []),
                ]
                brief_dict["editor_notes"] = {
                    "reasons": "; ".join(note_reasons),
                    "comment": latest_fb.get("comment") or latest_fb.get("quote") or "",
                }
            reference_texts = [
                ref.text[:2000]
                for ref in ReferenceRepository(session, self.tenant_id).list_for_run(run_id)
                if ref.text
            ]
            if reference_texts:
                brief_dict["editor_references"] = reference_texts
            scopes_locked = bool(brief.scopes_locked)
            source_rows = SourceRepository(session, self.tenant_id).list_for_run(run_id)
            rejected_urls = {
                url_key(source.url) for source in source_rows if source.status == "rejected"
            }
            sources = [
                source_to_dict(source)
                for source in source_rows
                if source.status != "rejected"
            ]
            if rejected_urls:
                kept_claims = []
                for claim in brief_dict.get("key_claims") or []:
                    urls = [
                        url
                        for url in (claim.get("source_urls") or [])
                        if url_key(url) not in rejected_urls
                    ]
                    if urls or not claim.get("source_urls"):
                        kept_claims.append({**claim, "source_urls": urls})
                brief_dict["key_claims"] = kept_claims
            profile = ProfileRepository(session, self.tenant_id).get()
            profile_dict = profile_to_dict(profile) if profile else None
            topic = run.topic
            known_scopes = self._known_scopes(session)
            # The drafter writes for how the post will go out: the editor's choice, else
            # the format they usually publish this category in.
            format_run = RunRepository(session, self.tenant_id).get(run_id)
            post_format = (
                run_post_format(
                    session, self.tenant_id, format_run, brief_dict.get("category") or ""
                )
                if format_run is not None
                else "text"
            )

        try:
            self._wait_for_refines(30)
            system_text, fragment_ids = self.prompts.assemble(
                drafter_system_prompt(profile_dict),
                "drafter",
                category=brief_dict.get("category") or None,
                tags=brief_dict.get("tags") or None,
            )
            extra: dict[str, Any] = {"post_format": post_format}
            if redraft_previous is not None:
                extra["previous"] = redraft_previous
            current, usage = self.drafter(
                topic=topic,
                brief=brief_dict,
                sources=sources,
                profile=profile_dict,
                config=self.config,
                system_prompt=system_text,
                known_scopes=known_scopes,
                **extra,
            )
        except Exception as exc:  # noqa: BLE001 - surface on the run
            self._fail_draft(run_id, job.id, exc)
            return

        self._record_agent(run_id, "drafter", usage)
        with session_scope() as session:
            ArticleRepository(session, self.tenant_id).add_version(
                run_id, title=current.title, markdown=current.markdown, author="drafter"
            )
            SnapshotRepository(session, self.tenant_id).create(
                run_id,
                "drafter",
                system_text,
                {"model": self.config.model, "fragments": fragment_ids},
            )

        # The SEO specialist decides on its own whether the draft goes back to the drafter:
        # each send-back is redrafted and reviewed again, up to `seo_rounds` reviews in all.
        # A send-back on the last review reaches the editor as notes instead of a redraft.
        reviews: list[dict[str, Any]] = []
        cap_hit = False
        rounds = max(1, self.config.defaults.seo_rounds)
        last_review: dict[str, Any] | None = None
        for round_index in range(rounds):
            final_round = round_index == rounds - 1
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None:
                    RunRepository(session, self.tenant_id).update(run, status="seo_review")
                EventRepository(session, self.tenant_id).append(
                    "seo.started",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"round": round_index + 1},
                )
            try:
                if scopes_locked:
                    seo_category = brief_dict.get("category") or ""
                    seo_tags = list(brief_dict.get("tags") or [])
                else:
                    seo_category = current.category or brief_dict.get("category") or ""
                    seo_tags = list(current.tags) or list(brief_dict.get("tags") or [])
                seo_system, seo_fragments = self.prompts.assemble(
                    seo_system_prompt(profile_dict),
                    "seo",
                    category=seo_category,
                    tags=seo_tags,
                )
                review, seo_usage = self.seo(
                    topic=topic,
                    article={"markdown": current.markdown, "title": current.title},
                    brief=brief_dict,
                    sources=sources,
                    profile=profile_dict,
                    config=self.config,
                    system_prompt=seo_system,
                    previous_review=last_review,
                    final_round=final_round,
                )
            except Exception as exc:  # noqa: BLE001 - keep the draft
                message = _error_text(exc)
                reviews.append({"error": message[:500]})
                with session_scope() as session:
                    EventRepository(session, self.tenant_id).append(
                        "seo.failed",
                        entity="run",
                        entity_id=str(run_id),
                        payload={"error": message[:300]},
                    )
                break
            self._record_agent(run_id, "seo", seo_usage)
            review_dict = {**review.model_dump(), "round": round_index + 1}
            reviews.append(review_dict)
            last_review = review_dict
            sending_back = review.verdict == "send_back"
            notes = [
                issue.model_dump()
                for issue in review.issues
                if issue.severity in ("high", "medium")
            ] or [issue.model_dump() for issue in review.issues]
            if sending_back and not notes and not review.redraft_note.strip():
                # A send-back with nothing to act on cannot be redrafted from.
                sending_back = False
                review_dict["verdict"] = "pass"
            with session_scope() as session:
                SnapshotRepository(session, self.tenant_id).create(
                    run_id,
                    "seo",
                    seo_system,
                    {"model": self.config.model, "fragments": seo_fragments},
                )
                EventRepository(session, self.tenant_id).append(
                    "seo.reviewed",
                    entity="run",
                    entity_id=str(run_id),
                    payload={
                        "score": review.score,
                        "issues": len(review.issues),
                        "verdict": review_dict["verdict"],
                        "round": round_index + 1,
                    },
                )
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None:
                    RunRepository(session, self.tenant_id).update(run, status="drafting")
            if not sending_back:
                break
            if final_round:
                # Out of rounds: the editor gets the specialist's note instead of a redraft.
                review_dict["unresolved"] = True
                with session_scope() as session:
                    EventRepository(session, self.tenant_id).append(
                        "seo.unresolved",
                        entity="run",
                        entity_id=str(run_id),
                        payload={"rounds": rounds, "note": review.redraft_note[:300]},
                    )
                break
            if _total_cost(self._agent_usage(run_id), exclude=("refiner", "weigher")) >= cap:
                cap_hit = True
                review_dict["unresolved"] = True
                with session_scope() as session:
                    run = RunRepository(session, self.tenant_id).get(run_id)
                    if run is not None:
                        RunRepository(session, self.tenant_id).update(
                            run, error=f"Cost cap ${cap:.2f} reached during SEO review."
                        )
                break
            with session_scope() as session:
                EventRepository(session, self.tenant_id).append(
                    "seo.sent_back",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"round": round_index + 1, "note": review.redraft_note[:300]},
                )
            try:
                brief_category = brief_dict.get("category") or ""
                brief_tags = list(brief_dict.get("tags") or [])
                if scopes_locked:
                    union_category = brief_category
                    union_tags = list(brief_tags)
                else:
                    union_category = current.category or brief_category
                    union_tags = sorted({*brief_tags, *current.tags})
                if union_category or union_tags:
                    candidate_text, candidate_ids = self.prompts.assemble(
                        drafter_system_prompt(profile_dict),
                        "drafter",
                        category=union_category,
                        tags=union_tags,
                    )
                    if set(candidate_ids) > set(fragment_ids):
                        system_text, fragment_ids = candidate_text, candidate_ids
                        with session_scope() as session:
                            SnapshotRepository(session, self.tenant_id).create(
                                run_id,
                                "drafter",
                                system_text,
                                {
                                    "model": self.config.model,
                                    "fragments": fragment_ids,
                                    "revision": round_index + 1,
                                },
                            )
                revision, revision_usage = self.drafter(
                    topic=topic,
                    brief=brief_dict,
                    sources=sources,
                    profile=profile_dict,
                    config=self.config,
                    previous={
                        "markdown": current.markdown,
                        "figures": [figure.model_dump() for figure in current.figures],
                    },
                    seo_notes=notes,
                    seo_note=review.redraft_note.strip() or None,
                    post_format=post_format,
                    system_prompt=system_text,
                    known_scopes=known_scopes,
                )
            except Exception as exc:  # noqa: BLE001 - keep the current draft
                reviews.append({"revision_error": _error_text(exc)[:500]})
                break
            if not revision.category:
                revision.category = current.category
            if not revision.tags:
                revision.tags = current.tags
            # A revision that still places a figure but forgot to list it keeps the request.
            listed = {figure.id for figure in revision.figures}
            revision.figures = [
                *revision.figures,
                *(
                    figure
                    for figure in current.figures
                    if figure.id not in listed and figure.id in figure_keys_in(revision.markdown)
                ),
            ]
            current = revision
            self._record_agent(run_id, "drafter", revision_usage)
            with session_scope() as session:
                ArticleRepository(session, self.tenant_id).add_version(
                    run_id,
                    title=current.title,
                    markdown=current.markdown,
                    author="drafter",
                    note=f"SEO revision {round_index + 1}",
                )

        marked, blocks = add_block_markers(current.markdown)
        storyboard = normalize_storyboard(
            current.storyboard.model_dump(), fallback_title=current.title
        )
        with session_scope() as session:
            article_repo = ArticleRepository(session, self.tenant_id)
            existing = article_repo.get_for_run(run_id)
            brief_row = BriefRepository(session, self.tenant_id).get_for_run(run_id)
            brief_locked = bool(brief_row is not None and brief_row.scopes_locked)
            if brief_locked and brief_row is not None:
                final_category = brief_row.category or ""
                final_tags = list(brief_row.tags or [])
            else:
                final_category = current.category or (
                    brief_row.category if brief_row else ""
                )
                final_tags = list(current.tags) or (
                    list(brief_row.tags or []) if brief_row else []
                )
            payload = {
                "title": current.title,
                "markdown": embed_storyboard(marked, storyboard),
                "summary": current.summary,
                "category": final_category,
                "tags": final_tags,
                "storyboard": storyboard,
                "seo_review": {"reviews": reviews},
                "blocks": blocks,
            }
            if existing is None:
                article = article_repo.create(run_id, **payload)
            else:
                article = article_repo.update(existing, **payload)
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is not None:
                update_kwargs: dict[str, Any] = {
                    "status": "article_ready",
                    "usage": self._merged_usage(run_id),
                    "agent_usage": self._agent_usage(run_id),
                    "clear_error": not cap_hit,
                }
                if redraft_previous is not None:
                    update_kwargs.update(
                        verdict="", verdict_reason="", verdict_comment=""
                    )
                RunRepository(session, self.tenant_id).update(run, **update_kwargs)
            job_row = JobRepository(session, self.tenant_id).get(job.id)
            if job_row is not None:
                JobRepository(session, self.tenant_id).update(
                    job_row, status="completed", progress=100
                )
            # Only figures the article actually places are made, up to the configured cap.
            placed = figure_keys_in(current.markdown)
            figure_specs = [
                figure.model_dump()
                for figure in sorted(
                    (figure for figure in current.figures if figure.id in placed),
                    key=lambda figure: placed.index(figure.id),
                )
            ][: max(0, self.config.defaults.max_figures)]
            pending_figures = FigureRepository(session, self.tenant_id).sync_specs(
                run_id, article.id, figure_specs
            )
            EventRepository(session, self.tenant_id).append(
                "article.ready",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "title": article.title,
                    "blocks": len(blocks),
                    "figures": len(figure_specs),
                },
            )
        if pending_figures and self.on_article_ready is not None:
            try:
                self.on_article_ready(run_id)
            except Exception:  # noqa: BLE001 - figures must not undo a finished draft
                log.exception("Starting figures failed for run %s", run_id)

    def _fail_draft(self, run_id: int, job_id: int, exc: Exception) -> None:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            message = _error_text(exc)
            if run is not None:
                RunRepository(session, self.tenant_id).update(
                    run, status="research_accepted", error=message[:2000]
                )
            job_row = JobRepository(session, self.tenant_id).get(job_id)
            if job_row is not None:
                JobRepository(session, self.tenant_id).update(
                    job_row, status="failed", error=message[:2000]
                )
            EventRepository(session, self.tenant_id).append(
                "draft.failed",
                entity="run",
                entity_id=str(run_id),
                payload={"error": message[:500]},
            )

    # ---- usage and costs ------------------------------------------------

    def _agent_usage(self, run_id: int) -> dict[str, Any]:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            return dict(run.agent_usage or {}) if run else {}

    def _merged_usage(self, run_id: int) -> dict[str, Any]:
        return merge_usage(*self._agent_usage(run_id).values())

    def _record_agent(self, run_id: int, agent: str, usage: dict[str, Any]) -> None:
        with USAGE_LOCK, session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                return
            agent_usage = dict(run.agent_usage or {})
            agent_usage[agent] = merge_usage(agent_usage.get(agent), jsonable(usage))
            RunRepository(session, self.tenant_id).update(
                run,
                agent_usage=agent_usage,
                usage=merge_usage(*agent_usage.values()),
            )

    def costs(self, days: int = 30) -> dict[str, Any]:
        from datetime import datetime, timedelta

        cutoff = (
            datetime.now(UTC) - timedelta(days=max(1, days)) if days else None
        )
        with session_scope() as session:
            runs = RunRepository(session, self.tenant_id).list(include_deleted=True, limit=500)
            if cutoff is not None:
                runs = [
                    run
                    for run in runs
                    if run.created_at is None
                    or run.created_at.replace(tzinfo=None) >= cutoff.replace(tzinfo=None)
                ]
            agents: dict[str, dict[str, Any]] = {}
            rows = []
            for run in runs:
                usage = run.usage or {}
                agent_usage = run.agent_usage or {}
                for agent, value in agent_usage.items():
                    agents[agent] = merge_usage(agents.get(agent), value)
                rows.append(
                    {
                        "id": run.id,
                        "topic": run.topic,
                        "status": run.status,
                        "created_at": run.created_at.isoformat() if run.created_at else None,
                        "cost_usd": _cost(usage),
                        "tokens": usage.get("total_tokens") or 0,
                        "agents": {
                            agent: {
                                "cost_usd": _cost(value),
                                "tokens": (value or {}).get("total_tokens") or 0,
                            }
                            for agent, value in agent_usage.items()
                        },
                    }
                )
            totals = merge_usage(*[run.usage for run in runs])
            return {"totals": totals, "agents": agents, "runs": rows}

    # ---- prompt learning ------------------------------------------------

    def refine_async(self, run_id: int, reason: str, *, force: bool = False) -> None:
        self._refresh_config()
        if not force and not self.config.defaults.auto_refine:
            return
        with _refine_state_lock:
            _refine_queued[run_id] = reason
            if run_id in _refine_active:
                return
            _refine_active.add(run_id)
        thread = threading.Thread(target=self._refine_worker, args=(run_id,), daemon=True)
        thread.start()

    def _refine_safe(self, run_id: int, reason: str) -> None:
        with _refine_state_lock:
            _refine_queued[run_id] = reason
            if run_id in _refine_active:
                return
            _refine_active.add(run_id)
        self._refine_worker(run_id)

    def _refine_worker(self, run_id: int) -> None:
        try:
            while True:
                with _refine_state_lock:
                    reason = _refine_queued.pop(run_id, None)
                    if reason is None:
                        _refine_active.discard(run_id)
                        return
                with span("prompt.refine", run_id=run_id, reason=reason):
                    try:
                        self._refine_locked(run_id, reason)
                    except Exception:  # noqa: BLE001 - keep the worker alive for queued work
                        log.exception("Prompt refinement failed for run %s", run_id)
        except BaseException:
            with _refine_state_lock:
                _refine_active.discard(run_id)
            raise

    def _learned_boundary(self, session) -> tuple[list[int] | None, Any]:
        """Ids the last completed update learned from, or its timestamp when ids weren't kept."""
        done = EventRepository(session, self.tenant_id).latest_of_types(
            ("prompt.refined", "prompt.unchanged")
        )
        if done is None:
            return None, None
        payload = dict(done.payload or {})
        raw_ids = payload.get("feedback_ids")
        if isinstance(raw_ids, list):
            return [int(item) for item in raw_ids if str(item).isdigit()], None
        return None, done.created_at

    def _refine_context(
        self, session
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None, dict[str, Any]]:
        """Assemble the weighted decisions and current fragments the refiner sees."""
        feedback_rows = FeedbackRepository(
            session, self.tenant_id
        ).recent_for_learning(20, max_sources=8)
        # Say which decisions arrived since the last update, so the refiner
        # teaches them instead of re-reading everything as equally new.
        learned_ids, since = self._learned_boundary(session)
        new_ids = {
            row.id
            for row in FeedbackRepository(session, self.tenant_id).waiting_since(
                learned_ids=learned_ids, since=since
            )
        }
        source_repo = SourceRepository(session, self.tenant_id)
        run_ids_to_load: set[int] = set()
        for row in feedback_rows:
            run_ids_to_load.add(row.run_id)
            for rid in row.related_run_ids or []:
                run_ids_to_load.add(int(rid))
        evidence: dict[int, dict[str, Any]] = {}
        for rid in run_ids_to_load:
            run_row = RunRepository(session, self.tenant_id).get(
                rid, include_deleted=True
            )
            article_row = ArticleRepository(session, self.tenant_id).get_for_run(rid)
            brief_row = BriefRepository(session, self.tenant_id).get_for_run(rid)
            category = (
                (article_row.category if article_row else "")
                or (brief_row.category if brief_row else "")
            )
            tags = list(
                (article_row.tags if article_row and article_row.tags else None)
                or (brief_row.tags if brief_row and brief_row.tags else None)
                or []
            )
            evidence[rid] = {
                "topic": run_row.topic if run_row else "",
                "category": category,
                "tags": tags,
                "brief_angle": brief_row.angle if brief_row else "",
            }
        feedback = []
        for row in feedback_rows:
            meta = dict(row.weight_meta or {})
            stage = infer_feedback_stage(
                row.target_type, getattr(row, "stage", None)
            )
            related_ids = [int(rid) for rid in (row.related_run_ids or [])]
            is_combined = len(related_ids) > 1
            primary_ev = evidence.get(row.run_id, {})
            cats = list(getattr(row, "categories", None) or [])
            quoted = (getattr(row, "quote", "") or "").strip()
            entry: dict[str, Any] = {
                "id": row.id,
                "run_id": row.run_id,
                "new": row.id in new_ids,
                "stage": stage,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "verdict": row.verdict,
                "categories": cats,
                "category_labels": category_labels(cats),
                "reasons": row.reasons,
                "comment": row.comment,
                "weight": round(float(row.weight or 1.0), 3),
                "weight_source": row.weight_source or "default",
                "weight_basis": meta.get("rationale") or "",
                "scope_hint": meta.get("scope") or "global",
                "topic": primary_ev.get("topic", ""),
                "category": primary_ev.get("category", ""),
                "tags": primary_ev.get("tags", []),
                **_source_evidence(source_repo, row),
            }
            if quoted:
                entry["quote"] = quoted
            if meta.get("section_heading"):
                entry["section_heading"] = meta["section_heading"]
            if meta.get("figure"):
                entry["figure"] = meta["figure"]
            if meta.get("audio"):
                entry["audio"] = meta["audio"]
            if meta.get("packaging"):
                entry["packaging"] = meta["packaging"]
            if meta.get("diff"):
                entry["diff"] = meta["diff"]
            if is_combined:
                entry["is_combined"] = True
                entry["related_run_ids"] = related_ids
                entry["combined_runs"] = [
                    {
                        "run_id": rid,
                        "topic": evidence.get(rid, {}).get("topic", ""),
                        "category": evidence.get(rid, {}).get("category", ""),
                        "tags": evidence.get(rid, {}).get("tags", []),
                        "brief_angle": evidence.get(rid, {}).get("brief_angle", ""),
                    }
                    for rid in related_ids
                ]
            if meta.get("significance") is not None:
                entry["significance"] = meta["significance"]
            if meta.get("scope_confidence") is not None:
                entry["scope_confidence"] = meta["scope_confidence"]
            feedback.append(entry)
        known_scopes = self._known_scopes(session)
        profile = ProfileRepository(session, self.tenant_id).get()
        profile_dict = profile_to_dict(profile) if profile else None
        # Word counts let the refiner see which instructions have grown past one idea.
        fragments = [
            {**fragment, "words": len(str(fragment.get("text") or "").split())}
            for fragment in self.prompts.snapshot()
        ]
        return feedback, fragments, profile_dict, known_scopes

    def refine_preview(self, run_id: int) -> dict[str, Any]:
        """Ask the refiner what it would change, without touching the instructions."""
        self._refresh_config()
        with _refine_lock:
            with session_scope() as session:
                feedback, fragments, profile_dict, known_scopes = self._refine_context(session)
            proposal, usage = self.refiner(
                feedback=feedback,
                fragments=fragments,
                profile=profile_dict,
                config=self.config,
                known_scopes=known_scopes,
            )
        self._record_agent(run_id, "refiner", usage)
        snapshot_by_id = {int(item.get("id") or 0): item for item in fragments}
        operations = []
        for op in proposal.operations:
            current = snapshot_by_id.get(int(op.fragment_id or 0)) if op.fragment_id else None
            operations.append(
                {
                    "op": op.op,
                    "fragment_id": op.fragment_id,
                    "agent_role": op.agent_role,
                    "scope_type": op.scope_type,
                    "scope_value": op.scope_value,
                    "text": op.text,
                    "rationale": op.rationale,
                    "feedback_ids": list(op.feedback_ids),
                    "current_text": (current or {}).get("text") or "",
                }
            )
        return {
            "run_id": run_id,
            "message": proposal.message,
            "operations": operations,
            "new_decisions": sum(1 for item in feedback if item.get("new")),
        }

    def _refine_locked(self, run_id: int, reason: str) -> None:
        self._refresh_config()
        try:
            with _refine_lock:
                with session_scope() as session:
                    feedback, fragments, profile_dict, known_scopes = self._refine_context(
                        session
                    )
                proposal, usage = self.refiner(
                    feedback=feedback,
                    fragments=fragments,
                    profile=profile_dict,
                    config=self.config,
                    known_scopes=known_scopes,
                )
                self._record_agent(run_id, "refiner", usage)
                provenance = [item["id"] for item in feedback]
                # The store refuses to revise or retire the editor's own instructions;
                # count those attempts so the wire can say they were left alone.
                protected = {item["id"] for item in fragments if item.get("by_editor")}
                skipped_editor = sum(
                    1
                    for operation in proposal.operations
                    if operation.op in ("revise", "retire") and operation.fragment_id in protected
                )
                commit = self.prompts.apply(proposal, provenance)
                changes = list(commit.get("changes", [])) if commit else []
                with session_scope() as session:
                    EventRepository(session, self.tenant_id).append(
                        "prompt.refined" if commit else "prompt.unchanged",
                        entity="run",
                        entity_id=str(run_id),
                        payload={
                            "reason": reason,
                            "commit": commit["id"] if commit else None,
                            "message": proposal.message,
                            "feedback_ids": provenance,
                            "operations": len(proposal.operations),
                            "changes": changes[:20],
                            "added": sum(1 for c in changes if c["op"] == "added"),
                            "revised": sum(1 for c in changes if c["op"] == "revised"),
                            "retired": sum(1 for c in changes if c["op"] == "retired"),
                            "skipped_editor": skipped_editor,
                        },
                    )
        except Exception as exc:  # noqa: BLE001 - learning must not break the run
            log.exception("Prompt refinement failed")
            with session_scope() as session:
                EventRepository(session, self.tenant_id).append(
                    "prompt.failed",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"error": _error_text(exc)[:300]},
                )

    def learning_status(self) -> dict[str, Any]:
        """Decisions waiting to be learned from, and how the last instruction update went."""
        kinds = {
            "prompt.refined": "refined",
            "prompt.unchanged": "unchanged",
            "prompt.failed": "failed",
        }
        with session_scope() as session:
            events = EventRepository(session, self.tenant_id)
            last = events.latest_of_types(tuple(kinds))
            # A failed attempt learned nothing: what has been read is set by the last
            # update that actually ran.
            payload = dict(last.payload or {}) if last is not None else {}
            last_info: dict[str, Any] | None = None
            learned_ids: list[int] | None = None
            since = None
            if last is not None:
                raw_changes = payload.get("changes")
                last_info = {
                    "type": kinds[last.type],
                    "event_id": last.id,
                    "at": last.created_at.isoformat() if last.created_at else None,
                    "message": str(payload.get("message") or ""),
                    "error": str(payload.get("error") or ""),
                    "added": int(payload.get("added") or 0),
                    "revised": int(payload.get("revised") or 0),
                    "retired": int(payload.get("retired") or 0),
                    "skipped_editor": int(payload.get("skipped_editor") or 0),
                    "changes": [
                        {
                            "op": str(item.get("op") or ""),
                            "id": int(item.get("id") or 0),
                            "text": str(item.get("text") or ""),
                        }
                        for item in (raw_changes if isinstance(raw_changes, list) else [])
                        if isinstance(item, dict)
                    ],
                }
            learned_ids, since = self._learned_boundary(session)
            feedback = FeedbackRepository(session, self.tenant_id)
            waiting = feedback.waiting_since(learned_ids=learned_ids, since=since)
            # A manual update is filed under the run of the newest waiting decision,
            # or the newest decision of all when nothing new is waiting.
            latest = waiting or feedback.waiting_since(learned_ids=None, since=None)
            run_id = latest[-1].run_id if latest else None
            waiting_decisions = [
                {
                    "id": row.id,
                    "run_id": row.run_id,
                    "stage": row.stage,
                    "target_type": row.target_type,
                    "target_id": row.target_id,
                    "verdict": row.verdict,
                    "categories": list(row.categories or []),
                    "comment": (row.comment or "").strip()[:200],
                    "at": row.created_at.isoformat() if row.created_at else None,
                }
                # Newest first, so the freshest lesson leads the list.
                for row in reversed(waiting)
            ]
        return {
            "waiting": len(waiting),
            "waiting_ids": [row.id for row in waiting],
            "waiting_decisions": waiting_decisions,
            "run_id": run_id,
            "last": last_info,
        }

    def edit_instruction(
        self,
        *,
        op: str,
        fragment_id: int | None = None,
        text: str = "",
        agent_role: str = "drafter",
        scope_type: str = "global",
        scope_value: str = "",
    ) -> dict[str, Any]:
        """Let the editor write, reword or retire a learned instruction by hand."""
        # Wait for a running refinement so its result cannot overwrite the editor's change.
        if not _refine_lock.acquire(timeout=90):
            raise InvalidState(
                "Bloggy is updating its instructions right now. Try again in a moment."
            )
        try:
            commit = self.prompts.editor_change(
                op=op,
                fragment_id=fragment_id,
                text=text,
                agent_role=agent_role,
                scope_type=scope_type,
                scope_value=scope_value,
            )
        finally:
            _refine_lock.release()
        changes = list(commit.get("changes", []))
        with session_scope() as session:
            EventRepository(session, self.tenant_id).append(
                "prompt.edited",
                entity="prompt",
                entity_id=str(commit["id"]),
                payload={
                    "commit": commit["id"],
                    "message": commit["message"],
                    "changes": changes[:20],
                    "added": sum(1 for c in changes if c["op"] == "added"),
                    "revised": sum(1 for c in changes if c["op"] == "revised"),
                    "retired": sum(1 for c in changes if c["op"] == "retired"),
                },
            )
        return {"commit": commit, "fragments": self.prompts.snapshot()}

    # ---- review ---------------------------------------------------------

    def decide_research(
        self,
        run_id: int,
        verdict: str,
        *,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict:
        if verdict not in ("accept", "reject"):
            raise ValueError("verdict must be 'accept' or 'reject'")
        norm_cats = normalize_feedback_categories(categories)
        self._refresh_config()
        allowed = (
            ("research_ready",)
            if verdict == "accept"
            else ("research_ready", "article_ready", "article_rejected")
        )
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status not in allowed:
                raise InvalidState(
                    f"Run {run_id} is {run.status}, cannot {verdict} research now"
                )
            context = self._feedback_context(
                session,
                run,
                target_type="research",
                target_id=None,
                categories=norm_cats,
            )
        weight, weight_usage = self._weigh(
            target_type="research",
            verdict=verdict,
            reasons=reasons,
            comment=comment or "",
            context=context,
            categories=norm_cats,
        )
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status not in allowed:
                raise InvalidState(
                    f"Run {run_id} is {run.status}, cannot {verdict} research now"
                )
            status = "research_accepted" if verdict == "accept" else "research_rejected"
            combined_reasons = [*(reasons or [])]
            if norm_cats and not combined_reasons:
                combined_reasons = category_labels(norm_cats)
            RunRepository(session, self.tenant_id).update(
                run,
                status=status,
                verdict=verdict,
                verdict_reason="; ".join(combined_reasons),
                verdict_comment=comment or "",
            )
            row = self._store_feedback(
                session,
                run.id,
                target_type="research",
                target_id=None,
                verdict=verdict,
                weight=weight,
                categories=norm_cats,
                reasons=reasons,
                comment=comment or "",
                stage="research",
            )
            EventRepository(session, self.tenant_id).append(
                f"research.{verdict}ed",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "categories": norm_cats,
                    "reasons": reasons or [],
                    "comment": comment or "",
                    "weight": round(float(row.weight or 1.0), 3),
                    "weight_source": row.weight_source or "default",
                },
            )
            detail = self.detail(session, run)
        self._record_weigher_usage(run_id, weight_usage)
        if weight_usage:
            detail = self.get_run(run_id)

        if verdict == "accept":
            self.refine_async(run_id, f"research {verdict}")
            self.start_draft_async(run_id)
        else:
            self.refine_async(run_id, f"research {verdict}")
        return detail

    def decide_article(
        self,
        run_id: int,
        verdict: str,
        *,
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str | None = None,
    ) -> dict:
        if verdict not in ("accept", "reject"):
            raise ValueError("verdict must be 'accept' or 'reject'")
        norm_cats = normalize_feedback_categories(categories)
        self._refresh_config()
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status != "article_ready":
                raise InvalidState(f"Run {run_id} is {run.status}, not article_ready")
            context = self._feedback_context(
                session,
                run,
                target_type="article",
                target_id=None,
                categories=norm_cats,
            )
        weight, weight_usage = self._weigh(
            target_type="article",
            verdict=verdict,
            reasons=reasons,
            comment=comment or "",
            context=context,
            categories=norm_cats,
        )
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status != "article_ready":
                raise InvalidState(f"Run {run_id} is {run.status}, not article_ready")
            status = "article_accepted" if verdict == "accept" else "article_rejected"
            combined_reasons = [*(reasons or [])]
            if norm_cats and not combined_reasons:
                combined_reasons = category_labels(norm_cats)
            RunRepository(session, self.tenant_id).update(
                run,
                status=status,
                verdict=verdict,
                verdict_reason="; ".join(combined_reasons),
                verdict_comment=comment or "",
            )
            row = self._store_feedback(
                session,
                run.id,
                target_type="article",
                target_id=None,
                verdict=verdict,
                weight=weight,
                categories=norm_cats,
                reasons=reasons,
                comment=comment or "",
                stage="draft",
            )
            EventRepository(session, self.tenant_id).append(
                f"article.{verdict}ed",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "categories": norm_cats,
                    "reasons": reasons or [],
                    "comment": comment or "",
                    "weight": round(float(row.weight or 1.0), 3),
                    "weight_source": row.weight_source or "default",
                },
            )
            detail = self.detail(session, run)
        self._record_weigher_usage(run_id, weight_usage)
        if weight_usage:
            detail = self.get_run(run_id)
        self.refine_async(run_id, f"article {verdict}")
        return detail

    def edit_article(
        self,
        run_id: int,
        *,
        markdown: str,
        title: str | None = None,
        note: str = "",
    ) -> dict:
        """Save the editor's own edit of the draft as a new version, and learn from it.

        ``markdown`` is the article as the editor sees it, without section markers or the
        storyboard. Sections whose heading survives keep their block ids. The edit becomes a
        learning decision (verdict ``edited``) carrying a compact diff, so the drafter learns
        from how the editor rewrites its work.
        """
        clean = strip_block_markers(strip_storyboard_fence(markdown or "")).strip()
        if not clean:
            raise ValueError("The article can't be empty.")
        self._refresh_config()
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if run.status in ("queued", "researching", "drafting", "seo_review"):
                raise InvalidState("Wait for the drafter to finish before editing the article.")
            article_repo = ArticleRepository(session, self.tenant_id)
            article = article_repo.get_for_run(run_id)
            if article is None:
                raise InvalidState("There is no draft to edit yet.")
            before_title = article.title or ""
            before = display_markdown(article.markdown or "").strip()
            new_title = (title if title is not None else before_title).strip() or before_title
            if new_title == before_title and clean == before:
                return {"changed": False, "version": None, "feedback_id": None}
            keep = {
                str(block.get("heading")): str(block.get("id"))
                for block in (article.blocks or [])
                if block.get("heading") and block.get("id")
            }
            marked, blocks = add_block_markers(clean, keep=keep)
            article_repo.update(
                article,
                title=new_title,
                markdown=embed_storyboard(marked, article.storyboard or {}),
                blocks=blocks,
            )
            summary, diff = _hand_edit_summary(before_title, before, new_title, clean)
            version = article_repo.add_version(
                run_id,
                title=new_title,
                markdown=clean,
                author="editor",
                note=(note or "").strip() or summary,
            )
            EventRepository(session, self.tenant_id).append(
                "article.edited",
                entity="run",
                entity_id=str(run_id),
                payload={"version": version.version, "summary": summary[:300]},
            )
            context = self._feedback_context(
                session, run, target_type="article", target_id=None
            )
        comment = (note or "").strip() or summary
        weight, weight_usage = self._weigh(
            target_type="article",
            verdict="edited",
            reasons=["hand edit"],
            comment=comment,
            context={**context, "diff": diff},
        )
        with session_scope() as session:
            row = self._store_feedback(
                session,
                run_id,
                target_type="article",
                target_id=None,
                verdict="edited",
                weight=weight,
                reasons=["hand edit"],
                comment=comment,
                stage="draft",
                extra_meta={"diff": diff, "version": version.version},
            )
            EventRepository(session, self.tenant_id).append(
                "feedback.recorded",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "stage": "draft",
                    "target_type": "article",
                    "verdict": "edited",
                    "weight": round(float(row.weight or 1.0), 3),
                    "weight_source": row.weight_source or "default",
                },
            )
            feedback_id = row.id
        self._record_weigher_usage(run_id, weight_usage)
        self.refine_async(run_id, "feedback")
        return {"changed": True, "version": version.version, "feedback_id": feedback_id}

    def submit_feedback(
        self,
        run_id: int,
        *,
        target_type: str,
        target_id: str | None,
        verdict: str = "note",
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        quote: str = "",
        section: str | None = None,
        comment: str = "",
        run_ids: list[int] | None = None,
    ) -> dict:
        norm_cats = normalize_feedback_categories(categories)
        if run_ids:
            deduped = list(dict.fromkeys([int(rid) for rid in run_ids]))
            if len(deduped) >= 2:
                if target_type != "research":
                    raise ValueError(
                        "Combined multi-run feedback is only supported for target_type='research'"
                    )
                return self.submit_combined_research_feedback(
                    deduped,
                    verdict=verdict,
                    categories=norm_cats,
                    reasons=reasons,
                    comment=comment,
                )
        if target_type not in (
            "article",
            "section",
            "visual",
            "source",
            "research",
            "scene",
            "audio",
            "figure",
        ):
            raise ValueError("Unknown feedback target")
        if verdict not in ("note", "accept", "reject"):
            raise ValueError("verdict must be 'note', 'accept' or 'reject'")
        clean_quote = (quote or "").strip()
        self._refresh_config()
        resolved_target_type = target_type
        resolved_target_id = target_id
        section_heading: str | None = None
        quote_matched = False
        figure_info: dict[str, Any] | None = None
        audio_info: dict[str, Any] | None = None
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if target_type == "figure":
                figure_row = (
                    FigureRepository(session, self.tenant_id).get(run_id, target_id)
                    if target_id
                    else None
                )
                if figure_row is None:
                    raise NotFound(f"Figure {target_id} not found on run {run_id}")
                # What the figure was, so the drafter and refiner know what the note is about.
                figure_info = {
                    "key": figure_row.key,
                    "engine": figure_row.engine,
                    "alt": figure_row.alt,
                    "prompt": (figure_row.prompt or "")[:400],
                }
            if target_type == "audio":
                track = AudioRepository(session, self.tenant_id).latest_for_run(run_id)
                if track is None:
                    raise InvalidState(f"Run {run_id} has no narration to comment on yet.")
                # What the narration was, so the narrator and refiner know what the note is about.
                audio_info = {
                    "id": track.id,
                    "voice": track.voice,
                    "provider": track.provider,
                    "format": track.format,
                    "duration_s": track.duration_s,
                    "script": (track.script or "")[:600],
                }
                if not resolved_target_id:
                    resolved_target_id = str(track.id)
            if target_type in ("article", "section") and (
                target_id or section or clean_quote
            ):
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if article is not None:
                    matched_id, matched_heading, quote_matched = _resolve_section_target(
                        article,
                        target_id=target_id,
                        section=section,
                        quote=clean_quote,
                    )
                    if matched_id:
                        resolved_target_id = matched_id
                        section_heading = matched_heading
                        if section or quote_matched or target_type == "section":
                            resolved_target_type = "section"
                elif section:
                    raise InvalidState(f"Run {run_id} has no drafted article to select a section.")
            context = self._feedback_context(
                session,
                run,
                target_type=resolved_target_type,
                target_id=resolved_target_id,
                section_heading=section_heading,
                categories=norm_cats,
                quote=clean_quote,
            )
            if figure_info:
                context["figure"] = figure_info
            if audio_info:
                context["audio"] = audio_info
        weight, weight_usage = self._weigh(
            target_type=resolved_target_type,
            verdict=verdict,
            reasons=reasons,
            comment=comment,
            context=context,
            categories=norm_cats,
            quote=clean_quote,
        )
        extra_meta: dict[str, Any] = {}
        if section_heading:
            extra_meta["section_heading"] = section_heading
        if clean_quote:
            extra_meta["quote_matched"] = quote_matched
        if figure_info:
            extra_meta["figure"] = figure_info
        if audio_info:
            extra_meta["audio"] = audio_info
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            row = self._store_feedback(
                session,
                run.id,
                target_type=resolved_target_type,
                target_id=resolved_target_id,
                verdict=verdict,
                weight=weight,
                categories=norm_cats,
                reasons=reasons,
                quote=clean_quote,
                comment=comment,
                stage=infer_feedback_stage(resolved_target_type),
                extra_meta=extra_meta or None,
            )
            EventRepository(session, self.tenant_id).append(
                "feedback.recorded",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "stage": row.stage,
                    "target_type": resolved_target_type,
                    "section_heading": section_heading,
                    "categories": norm_cats,
                    "verdict": verdict,
                    "weight": round(float(row.weight or 1.0), 3),
                    "weight_source": row.weight_source or "default",
                },
            )
            result = feedback_to_dict(row)
        self._record_weigher_usage(run_id, weight_usage)
        self.refine_async(run_id, "feedback")
        return result

    def submit_combined_research_feedback(
        self,
        run_ids: list[int],
        *,
        verdict: str = "note",
        categories: list[str] | None = None,
        reasons: list[str] | None = None,
        comment: str = "",
    ) -> dict:
        """Record one combined research feedback signal across multiple research runs."""
        unique_ids = list(dict.fromkeys(int(rid) for rid in run_ids))
        if len(unique_ids) < 2:
            raise ValueError("Select at least two research runs for combined feedback.")
        if verdict not in ("note", "accept", "reject"):
            raise ValueError("verdict must be 'note', 'accept' or 'reject'")
        norm_cats = normalize_feedback_categories(categories)
        clean_reasons = [r.strip() for r in (reasons or []) if r and r.strip()]
        clean_comment = (comment or "").strip()
        if verdict == "note" and not clean_reasons and not clean_comment and not norm_cats:
            raise ValueError(
                "Provide at least one category, reason or comment for combined research feedback."
            )
        self._refresh_config()
        allowed = (
            ("research_ready",)
            if verdict == "accept"
            else ("research_ready", "article_ready", "article_rejected")
            if verdict == "reject"
            else None
        )
        with session_scope() as session:
            run_repo = RunRepository(session, self.tenant_id)
            brief_repo = BriefRepository(session, self.tenant_id)
            combined_runs: list[dict[str, Any]] = []
            scope_categories: set[str] = set()
            tags: set[str] = set()
            for rid in unique_ids:
                run = run_repo.get(rid)
                if run is None:
                    raise NotFound(f"Run {rid} not found")
                brief = brief_repo.get_for_run(rid)
                if brief is None:
                    raise InvalidState(f"Run {rid} has no research brief yet.")
                if allowed is not None and run.status not in allowed:
                    raise InvalidState(
                        f"Run {rid} is {run.status}, cannot {verdict} research now"
                    )
                if brief.category:
                    scope_categories.add(brief.category)
                for tag in brief.tags or []:
                    if tag:
                        tags.add(str(tag))
                combined_runs.append(
                    {
                        "run_id": run.id,
                        "topic": run.topic,
                        "run_status": run.status,
                        "category": brief.category or "",
                        "tags": list(brief.tags or []),
                        "brief_angle": brief.angle or "",
                        "brief_thesis": brief.thesis or "",
                    }
                )
            context: dict[str, Any] = {
                "stage": "research",
                "combined": True,
                "run_count": len(unique_ids),
                "run_ids": unique_ids,
                "combined_runs": combined_runs,
                "topic_categories": sorted(scope_categories),
                "tags": sorted(tags),
            }
            if norm_cats:
                context["categories"] = norm_cats
                context["category_labels"] = category_labels(norm_cats)
        weight, weight_usage = self._weigh(
            target_type="research",
            verdict=verdict,
            reasons=clean_reasons,
            comment=clean_comment,
            context=context,
            categories=norm_cats,
        )
        target_id = "runs:" + ",".join(str(rid) for rid in unique_ids)
        with session_scope() as session:
            run_repo = RunRepository(session, self.tenant_id)
            brief_repo = BriefRepository(session, self.tenant_id)
            runs_to_update = []
            for rid in unique_ids:
                run = run_repo.get(rid)
                if run is None:
                    raise NotFound(f"Run {rid} not found")
                if brief_repo.get_for_run(rid) is None:
                    raise InvalidState(f"Run {rid} has no research brief yet.")
                if allowed is not None and run.status not in allowed:
                    raise InvalidState(
                        f"Run {rid} is {run.status}, cannot {verdict} research now"
                    )
                runs_to_update.append(run)
            if verdict in ("accept", "reject"):
                new_status = "research_accepted" if verdict == "accept" else "research_rejected"
                display_reasons = clean_reasons or category_labels(norm_cats)
                for run in runs_to_update:
                    run_repo.update(
                        run,
                        status=new_status,
                        verdict=verdict,
                        verdict_reason="; ".join(display_reasons),
                        verdict_comment=clean_comment,
                    )
            row = self._store_feedback(
                session,
                unique_ids[0],
                target_type="research",
                target_id=target_id,
                verdict=verdict,
                weight=weight,
                categories=norm_cats,
                reasons=clean_reasons,
                comment=clean_comment,
                stage="research",
                related_run_ids=unique_ids,
                extra_meta={"run_ids": unique_ids, "run_count": len(unique_ids)},
            )
            event_repo = EventRepository(session, self.tenant_id)
            for rid in unique_ids:
                event_type = (
                    f"research.{verdict}ed"
                    if verdict in ("accept", "reject")
                    else "feedback.recorded"
                )
                event_repo.append(
                    event_type,
                    entity="run",
                    entity_id=str(rid),
                    payload={
                        "stage": "research",
                        "target_type": "research",
                        "verdict": verdict,
                        "categories": norm_cats,
                        "reasons": clean_reasons,
                        "comment": clean_comment,
                        "combined_run_ids": unique_ids,
                        "weight": round(float(row.weight or 1.0), 3),
                        "weight_source": row.weight_source or "default",
                    },
                )
            result = {**feedback_to_dict(row), "updated_run_ids": unique_ids}
        self._record_weigher_usage(unique_ids[0], weight_usage)
        self.refine_async(unique_ids[0], f"combined research {verdict}")
        if verdict == "accept":
            for rid in unique_ids:
                self.start_draft_async(rid)
        return result

    def update_source(
        self,
        run_id: int,
        source_id: int,
        *,
        status: str,
        note: str | None = None,
        categories: list[str] | None = None,
    ) -> dict:
        if status not in ("proposed", "accepted", "rejected"):
            raise ValueError("status must be proposed, accepted or rejected")
        norm_cats = normalize_feedback_categories(categories)
        self._refresh_config()
        context: dict[str, Any] | None = None
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            source = SourceRepository(session, self.tenant_id).get(source_id)
            if source is None or source.run_id != run_id:
                raise NotFound(f"Source {source_id} not found on run {run_id}")
            if status in ("accepted", "rejected"):
                context = self._feedback_context(
                    session,
                    run,
                    target_type="source",
                    target_id=str(source_id),
                    source_note_override=note if note is not None else (source.note or ""),
                    categories=norm_cats,
                )
        weight: DecisionWeight | None = None
        weight_usage: dict[str, Any] = {}
        if status in ("accepted", "rejected") and context is not None:
            weight, weight_usage = self._weigh(
                target_type="source",
                verdict=status,
                reasons=None,
                comment=note or "",
                context=context,
                categories=norm_cats,
            )
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            source = SourceRepository(session, self.tenant_id).get(source_id)
            if source is None or source.run_id != run_id:
                raise NotFound(f"Source {source_id} not found on run {run_id}")
            SourceRepository(session, self.tenant_id).update(source, status=status, note=note)
            feedback_repo = FeedbackRepository(session, self.tenant_id)
            feedback_repo.delete_for_target(run_id, "source", str(source_id))
            run_awaiting_verdict = run.status == "research_ready"
            weight_row: Feedback | None = None
            if status in ("accepted", "rejected") and weight is not None:
                weight_row = self._store_feedback(
                    session,
                    run.id,
                    target_type="source",
                    target_id=str(source_id),
                    verdict=status,
                    weight=weight,
                    categories=norm_cats,
                    comment=note or "",
                    stage="research",
                )
            event_payload: dict[str, Any] = {"status": status, "run_id": run_id}
            if norm_cats:
                event_payload["categories"] = norm_cats
            if weight_row is not None:
                event_payload["weight"] = round(float(weight_row.weight or 1.0), 3)
                event_payload["weight_source"] = weight_row.weight_source or "default"
            EventRepository(session, self.tenant_id).append(
                "source.updated",
                entity="source",
                entity_id=str(source_id),
                payload=event_payload,
            )
            result = source_to_dict(source)
        self._record_weigher_usage(run_id, weight_usage)
        # Before the research verdict, that verdict's refine picks up source rows.
        if status in ("accepted", "rejected") and not run_awaiting_verdict:
            self.refine_async(run_id, "source decision")
        return result

    # ---- reads ----------------------------------------------------------

    def list_runs(
        self,
        status: str | None = None,
        limit: int = 50,
        *,
        category: str | None = None,
        tag: str | None = None,
        verdict: str | None = None,
    ) -> list[dict]:
        with session_scope() as session:
            run_repo = RunRepository(session, self.tenant_id)
            article_repo = ArticleRepository(session, self.tenant_id)
            brief_repo = BriefRepository(session, self.tenant_id)
            audio_repo = AudioRepository(session, self.tenant_id)
            video_repo = VideoRepository(session, self.tenant_id)
            verdict_key = (verdict or "").strip().lower()
            if verdict_key and verdict_key not in ("accept", "reject", "published", "active"):
                raise ValueError("verdict must be active, accept, reject or published")
            has_filter = bool(category or tag or verdict_key)
            rows: list[dict] = []
            cat_key = (category or "").strip().casefold()
            tag_key = (tag or "").strip().casefold()
            offset = 0
            page_size = limit if not has_filter else 500
            while len(rows) < limit:
                runs = run_repo.list(status=status, limit=page_size, offset=offset)
                if not runs:
                    break
                run_ids = [run.id for run in runs]
                articles = {
                    run_id: (category, tags, status, title)
                    for run_id, category, tags, status, title in (
                        article_repo.summaries_for_runs(run_ids)
                    )
                }
                briefs = {
                    run_id: (brief_category, brief_tags)
                    for run_id, brief_category, brief_tags in brief_repo.summaries_for_runs(
                        run_ids
                    )
                }
                audio_ids = audio_repo.ready_run_ids(run_ids)
                video_ids = video_repo.ready_run_ids(run_ids)
                for run in runs:
                    article = articles.get(run.id)
                    brief = briefs.get(run.id)
                    row_category = (
                        (article[0] if article and article[0] else "")
                        or (brief[0] if brief else "")
                    )
                    row_tags = list(article[1]) if article and article[1] else (
                        list(brief[1]) if brief else []
                    )
                    published = bool(article and article[2] == "published")
                    if cat_key and row_category.strip().casefold() != cat_key:
                        continue
                    if tag_key and tag_key not in {
                        str(t).strip().casefold() for t in row_tags
                    }:
                        continue
                    if verdict_key:
                        if verdict_key == "published" and not published:
                            continue
                        # Active work: everything still in play. Rejected briefs and drafts
                        # move to the Rejected view instead of cluttering the working list.
                        if verdict_key == "active" and (run.verdict or "") == "reject":
                            continue
                        if (
                            verdict_key in ("accept", "reject")
                            and (run.verdict or "") != verdict_key
                        ):
                            continue
                    rows.append(
                        {
                            **run_to_dict(run),
                            # The article headline reads better in lists than the raw prompt.
                            "title": article[3] if article else "",
                            "category": row_category,
                            "tags": row_tags,
                            "published": published,
                            "has_audio": run.id in audio_ids,
                            "has_video": run.id in video_ids,
                        }
                    )
                    if len(rows) >= limit:
                        break
                if len(runs) < page_size:
                    break
                offset += len(runs)
            return rows

    def taxonomy(self) -> dict:
        with session_scope() as session:
            cat_counts: dict[str, Counter] = {}
            tag_counts: dict[str, Counter] = {}
            cat_tags: dict[str, set[str]] = {}
            for category, tags in self._scope_rows(session, include_deleted=False):
                cleaned = (category or "").strip()
                if cleaned:
                    bucket = cat_counts.setdefault(cleaned.casefold(), Counter())
                    bucket[cleaned] += 1
                for tag in tags or []:
                    cleaned_tag = str(tag).strip()
                    if not cleaned_tag:
                        continue
                    bucket = tag_counts.setdefault(cleaned_tag.casefold(), Counter())
                    bucket[cleaned_tag] += 1
                    if cleaned:
                        cat_tags.setdefault(cleaned.casefold(), set()).add(cleaned_tag)
            categories = []
            for key, counter in sorted(
                cat_counts.items(), key=lambda item: -sum(item[1].values())
            ):
                name = counter.most_common(1)[0][0]
                categories.append(
                    {
                        "name": name,
                        "count": sum(counter.values()),
                        "tags": sorted(cat_tags.get(key, set())),
                    }
                )
            tags = [
                {"name": counter.most_common(1)[0][0], "count": sum(counter.values())}
                for _, counter in sorted(
                    tag_counts.items(), key=lambda item: -sum(item[1].values())
                )
            ]
            return {"categories": categories, "tags": tags}

    def update_brief_scopes(
        self,
        run_id: int,
        category: str | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            repo = BriefRepository(session, self.tenant_id)
            brief = repo.get_for_run(run_id)
            if brief is None:
                raise NotFound(f"Run {run_id} has no research brief")
            article_repo = ArticleRepository(session, self.tenant_id)
            article = article_repo.get_for_run(run_id)
            if category is None:
                new_category = (
                    article.category if article and article.category else ""
                ) or brief.category
            else:
                new_category = category.strip()[:120]
            if tags is None:
                new_tags = (
                    list(article.tags) if article and article.tags else []
                ) or list(brief.tags or [])
            else:
                new_tags = [tag.strip() for tag in tags if tag.strip()][:12]
            repo.update(
                brief,
                category=new_category,
                tags=new_tags,
                scopes_locked=True,
            )
            if article is not None:
                article_repo.update(article, category=new_category, tags=new_tags)
            EventRepository(session, self.tenant_id).append(
                "brief.updated",
                entity="run",
                entity_id=str(run_id),
                payload={"category": new_category, "tags": new_tags},
            )
            return brief_to_dict(brief)

    def get_run(self, run_id: int) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            return self.detail(session, run)

    def versions(self, run_id: int) -> list[dict]:
        with session_scope() as session:
            rows = ArticleRepository(session, self.tenant_id).versions(run_id)
            return [
                {
                    "version": row.version,
                    "title": row.title,
                    "markdown": row.markdown,
                    "author": row.author,
                    "note": row.note,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in rows
            ]

    def _ready_figure_files(self, session, run_id: int) -> dict[str, tuple[str, str]]:
        """Finished figures as {key: (bundle path, asset key)}."""
        files: dict[str, tuple[str, str]] = {}
        for row in FigureRepository(session, self.tenant_id).list_for_run(run_id):
            if row.status == "ready" and row.asset_key and self.assets.exists(row.asset_key):
                ext = row.asset_key.rsplit(".", 1)[-1].lower()
                files[row.key] = (f"figures/{row.key}.{ext}", row.asset_key)
        return files

    def export_article(self, run_id: int) -> str:
        """Render the article as a Markdown document with YAML frontmatter.

        Finished figures point at ``figures/<key>.<ext>`` (the bundle ships those files);
        figures with no image yet are left out rather than shipped as broken links.
        """
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise NotFound(f"Run {run_id} has no article yet")
            article_dict = article_to_dict(article)
            figure_files = self._ready_figure_files(session, run_id)
        article_dict["markdown"] = resolve_figure_refs(
            article_dict.get("markdown") or "",
            {key: path for key, (path, _) in figure_files.items()},
        )
        return render_article_document(article_dict)

    def export_bundle(self, run_id: int) -> bytes:
        """Build a zip bundle with the article, storyboard, metadata, narration and video."""
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise NotFound(f"Run {run_id} has no article yet")
            video_repo = VideoRepository(session, self.tenant_id)
            video = video_repo.latest_ready_for_run(run_id)
            ready_audio = AudioRepository(session, self.tenant_id).latest_ready_for_run(run_id)
            audio_meta: dict[str, Any] | None = None
            audio_file: tuple[str, str] | None = None
            audio_script = ""
            if (
                ready_audio is not None
                and ready_audio.audio_key
                and self.assets.exists(ready_audio.audio_key)
            ):
                fmt = ready_audio.format or "mp3"
                audio_name = f"audio/narration.{fmt}"
                audio_file = (audio_name, ready_audio.audio_key)
                audio_script = ready_audio.script or ""
                audio_meta = {
                    "file": audio_name,
                    "script_file": "audio/script.txt" if audio_script else None,
                    "provider": ready_audio.provider,
                    "voice": ready_audio.voice,
                    "format": fmt,
                    "duration_s": ready_audio.duration_s,
                    "chars": ready_audio.chars,
                }
            references = ReferenceRepository(session, self.tenant_id).list_for_run(run_id)
            article_dict = article_to_dict(article)
            video_dict = video_to_dict(video) if video else None
            # JSON-LD the drafter embedded is kept out of the article body and shipped as
            # its own file, for sites that can add structured data themselves.
            structured_data = extract_structured_data(article.markdown or "")
            metadata = {
                "run_id": run.id,
                "topic": run.topic,
                "status": run.status,
                "verdict": run.verdict,
                "title": article.title,
                "summary": article.summary,
                "category": article.category,
                "tags": article.tags or [],
                "seo_review": article.seo_review or {},
                "references": [
                    {"filename": ref.filename, "content_type": ref.content_type}
                    for ref in references
                ],
                "video": video_dict,
                "audio": audio_meta,
                "structured_data": (
                    {
                        "file": "seo/structured-data.json",
                        "types": [
                            str(item.get("@type") or "")
                            for item in structured_data
                            if isinstance(item, dict)
                        ],
                    }
                    if structured_data
                    else None
                ),
                "manim_credit": MANIM_CREDIT,
            }
            reference_files = [
                (Path(ref.filename).name, ref.asset_key)
                for ref in references
                if ref.asset_key
            ]
            figure_files = self._ready_figure_files(session, run_id)

        article_dict["markdown"] = resolve_figure_refs(
            article_dict.get("markdown") or "",
            {key: path for key, (path, _) in figure_files.items()},
        )
        document = render_article_document(article_dict)
        storyboard = article_dict.get("storyboard") or {}
        subtitles_srt = render_srt(storyboard)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("article.md", document)
            archive.writestr(
                "storyboard.json",
                json.dumps(storyboard, indent=2, ensure_ascii=False) + "\n",
            )
            archive.writestr(
                "metadata.json",
                json.dumps(metadata, indent=2, ensure_ascii=False, default=str) + "\n",
            )
            if structured_data:
                archive.writestr(
                    "seo/structured-data.json",
                    json.dumps(
                        structured_data[0] if len(structured_data) == 1 else structured_data,
                        indent=2,
                        ensure_ascii=False,
                    )
                    + "\n",
                )
            if subtitles_srt:
                archive.writestr("video/subtitles.srt", subtitles_srt)
            if audio_file:
                # Voice alone: the article narration, ready to embed on top of a post or to
                # use as a standalone download.
                with self.assets.open(audio_file[1]) as handle:
                    archive.writestr(audio_file[0], handle.read())
                if audio_script:
                    archive.writestr("audio/script.txt", audio_script.rstrip() + "\n")
            if video_dict:
                assets = (
                    ("final_key", "video/final.mp4"),
                    # Voice with video: the scene-synced voice-over muxed into final.mp4.
                    ("audio_key", "video/voiceover.mp3"),
                    ("preview_key", "video/preview.mp4"),
                    ("thumbnail_key", "video/thumbnail.png"),
                    ("source_key", "video/scene.py"),
                    ("logs_key", "video/render.log"),
                )
                for field, name in assets:
                    asset_key = video_dict.get(field)
                    if asset_key and self.assets.exists(asset_key):
                        with self.assets.open(asset_key) as handle:
                            archive.writestr(name, handle.read())
            for filename, asset_key in reference_files:
                if self.assets.exists(asset_key):
                    with self.assets.open(asset_key) as handle:
                        archive.writestr(f"references/{filename}", handle.read())
            for path, asset_key in figure_files.values():
                with self.assets.open(asset_key) as handle:
                    archive.writestr(path, handle.read())
        return buffer.getvalue()

    def delete_run(self, run_id: int) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            parent_id = ((run.config or {}).get("prior_feedback") or {}).get("run_id")
            RunRepository(session, self.tenant_id).soft_delete(run)
            if parent_id:
                parent = RunRepository(session, self.tenant_id).get(int(parent_id))
                if parent is not None and (parent.config or {}).get("redone_as") == run_id:
                    config = {
                        k: v for k, v in (parent.config or {}).items() if k != "redone_as"
                    }
                    RunRepository(session, self.tenant_id).update(parent, config=config)
            EventRepository(session, self.tenant_id).append(
                "run.deleted",
                entity="run",
                entity_id=str(run_id),
                payload={"memory_kept": True},
            )
            return {"deleted": True, "run_id": run_id}

    def detail(self, session, run) -> dict:
        brief = BriefRepository(session, self.tenant_id).get_for_run(run.id)
        sources = SourceRepository(session, self.tenant_id).list_for_run(run.id)
        references = ReferenceRepository(session, self.tenant_id).list_for_run(run.id)
        article = ArticleRepository(session, self.tenant_id).get_for_run(run.id)
        versions = ArticleRepository(session, self.tenant_id).versions(run.id)
        feedback = FeedbackRepository(session, self.tenant_id).for_run(run.id)
        video_repo = VideoRepository(session, self.tenant_id)
        video = video_repo.latest_for_run(run.id)
        video_data = video_to_dict(video) if video else None
        if video is not None and not (video.final_key or video.preview_key) and video.status in (
            "failed",
            "cancelled",
        ):
            fallback = video_repo.latest_ready_for_run(run.id)
            if fallback is not None:
                video_data = {**video_to_dict(fallback), "error": video.error}
        audio_repo = AudioRepository(session, self.tenant_id)
        audio = audio_repo.latest_for_run(run.id)
        audio_data = audio_to_dict(audio) if audio else None
        if audio is not None and not audio.audio_key and audio_data is not None:
            fallback_audio = audio_repo.latest_ready_for_run(run.id)
            if fallback_audio is not None:
                # Keep the latest script/error on the draft row, but the finished track playable.
                audio_data = {
                    **audio_data,
                    "script": audio.script or fallback_audio.script,
                    "chars": audio.chars or fallback_audio.chars,
                    "has_audio": True,
                    "ready_id": fallback_audio.id,
                    "duration_s": fallback_audio.duration_s,
                }
        # A redraft or applied edit after the narration or render leaves them telling an older
        # version of the article; say so before either goes on top of the post.
        draft_changed_at = article.updated_at if article is not None else None

        def _behind(row) -> bool:  # type: ignore[no-untyped-def]
            return bool(
                row is not None
                and draft_changed_at is not None
                and row.created_at is not None
                and draft_changed_at > row.created_at
            )

        if audio_data is not None and audio_data.get("has_audio"):
            audio_data["behind_draft"] = _behind(audio_repo.latest_ready_for_run(run.id))
        if video_data is not None and video_data.get("has_final"):
            video_data["behind_draft"] = _behind(video_repo.latest_ready_for_run(run.id))
        pub_repo = PublicationRepository(session, self.tenant_id)
        publication = pub_repo.latest_for_run(run.id)
        publication_data = publication_to_dict(publication) if publication else None
        if publication is not None and publication.status == "failed":
            previous = pub_repo.latest_wordpress_for_run(run.id)
            if previous is not None and previous.url:
                publication_data["url"] = previous.url
        # Say what changed since the post went up, so an update is never a guess.
        stale_article = False
        stale_audio = False
        stale_video = False
        if publication is not None and publication.status in ("published", "draft"):
            if (
                publication.article_updated_at is not None
                and article is not None
                and article.updated_at is not None
                and article.updated_at > publication.article_updated_at
            ):
                stale_article = True
            ready_audio = audio_repo.latest_ready_for_run(run.id)
            if (
                ready_audio is not None
                and ready_audio.audio_key
                and ready_audio.audio_key != (publication.audio_key or "")
            ):
                # The post carries an older recording, or a narration was recorded after
                # the post went up without a player.
                if publication.audio_key or (
                    ready_audio.created_at is not None
                    and publication.created_at is not None
                    and ready_audio.created_at > publication.created_at
                ):
                    stale_audio = True
            ready_video = video_repo.latest_ready_for_run(run.id)
            if (
                ready_video is not None
                and ready_video.final_key
                and ready_video.final_key != (publication.video_key or "")
            ):
                # The post carries an older render, or a video was finished after the
                # post went up without one attached.
                if publication.video_key or (
                    ready_video.created_at is not None
                    and publication.created_at is not None
                    and ready_video.created_at > publication.created_at
                ):
                    stale_video = True
        if publication_data is not None:
            publication_data["stale_article"] = stale_article
            publication_data["stale_audio"] = stale_audio
            publication_data["stale_video"] = stale_video
        metric = PerformanceRepository(session, self.tenant_id).latest_for_run(run.id)
        proposals = ProposalRepository(session, self.tenant_id).for_run(run.id)
        run_data = run_to_dict(run)
        if run_data.get("redo_of") and not RunRepository(session, self.tenant_id).get(
            int(run_data["redo_of"])
        ):
            run_data["redo_of"] = None
        feedback_dicts = [feedback_to_dict(row) for row in feedback]
        research_feedback = [item for item in feedback_dicts if item["stage"] == "research"]
        draft_feedback = [item for item in feedback_dicts if item["stage"] == "draft"]
        latest_research_verdict = next(
            (
                {
                    "verdict": item["verdict"],
                    "reasons": item["reasons"],
                    "comment": item["comment"],
                    "weight": item["weight"],
                    "is_combined": item["is_combined"],
                    "run_ids": item["run_ids"],
                }
                for item in reversed(research_feedback)
                if item["target_type"] == "research" and item["verdict"] in ("accept", "reject")
            ),
            None,
        )
        latest_draft_verdict = next(
            (
                {
                    "verdict": item["verdict"],
                    "reasons": item["reasons"],
                    "comment": item["comment"],
                    "weight": item["weight"],
                }
                for item in reversed(draft_feedback)
                if item["target_type"] == "article"
                and item["verdict"] in ("accept", "reject", "published")
            ),
            None,
        )
        article_data = (
            {
                **article_to_dict(article),
                "sections": extract_article_sections(article.markdown, article.blocks),
                # What a reader sees: no block markers, storyboard fence or script blocks.
                "display_markdown": display_markdown(article.markdown or ""),
            }
            if article
            else None
        )
        # The instructions each agent was told for this run, at its scope.
        scope_category = (
            (article.category if article else "")
            or (brief.category if brief else "")
        )
        scope_tags = list(
            (article.tags if article and article.tags else None)
            or (brief.tags if brief and brief.tags else None)
            or []
        )
        instruction_data = {
            role: [
                {
                    "id": int(fragment.get("id") or 0),
                    "text": str(fragment.get("text") or ""),
                    "by_editor": bool(fragment.get("by_editor")),
                }
                for fragment in self.prompts.active_for(role, scope_category, scope_tags)
            ]
            for role in ("researcher", "drafter", "seo", "narrator")
        }
        return {
            **run_data,
            "error": clean_error_text(run.error) if run.error else None,
            "brief": brief_to_dict(brief) if brief else None,
            "instructions": instruction_data,
            "article": article_data,
            "figures": [
                figure_to_dict(row)
                for row in FigureRepository(session, self.tenant_id).list_for_run(run.id)
            ],
            "video": video_data,
            "audio": audio_data,
            "publication": publication_data,
            **_suggestion_fields(session, self.tenant_id, run.id),
            "metrics": metric_to_dict(metric) if metric else None,
            "proposals": [proposal_to_dict(row) for row in proposals],
            "versions": [
                {
                    "version": row.version,
                    "author": row.author,
                    "note": row.note,
                    "title": row.title,
                    "markdown": row.markdown,
                    "display_markdown": display_markdown(row.markdown or ""),
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
                for row in versions
            ],
            "feedback": feedback_dicts,
            "research_feedback": research_feedback,
            "draft_feedback": draft_feedback,
            "research_verdict": latest_research_verdict,
            "draft_verdict": latest_draft_verdict,
            "sources": [source_to_dict(source) for source in sources],
            "references": [reference_to_dict(reference) for reference in references],
        }


def _sections(markdown: str) -> dict[str, str]:
    """Section text by H2 heading; text before the first heading is the lede."""
    sections: dict[str, list[str]] = {"(lede)": []}
    current = "(lede)"
    for line in markdown.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return {heading: "\n".join(body).strip() for heading, body in sections.items()}


def _hand_edit_summary(
    before_title: str, before: str, after_title: str, after: str
) -> tuple[str, str]:
    """What the editor changed: one readable sentence, and a compact diff for the refiner."""
    import difflib

    parts: list[str] = []
    if before_title.strip() != after_title.strip():
        parts.append("the title")
    old, new = _sections(before), _sections(after)
    changed = [h for h in new if h in old and old[h] != new[h]]
    added = [h for h in new if h not in old and new[h]]
    removed = [h for h in old if h not in new and old[h]]
    if changed:
        parts.append("rewrote " + ", ".join(f"“{h}”" for h in changed[:4]))
    if added:
        parts.append("added " + ", ".join(f"“{h}”" for h in added[:4]))
    if removed:
        parts.append("removed " + ", ".join(f"“{h}”" for h in removed[:4]))
    summary = "Edited the draft by hand: " + ("; ".join(parts) or "small changes") + "."
    diff_lines = list(
        difflib.unified_diff(
            [f"# {before_title}", *before.splitlines()],
            [f"# {after_title}", *after.splitlines()],
            "before",
            "after",
            n=1,
            lineterm="",
        )
    )[2:]
    diff = "\n".join(diff_lines)
    if len(diff) > 4000:
        diff = diff[:4000].rstrip() + "\n… (diff shortened)"
    return summary, diff


def _suggestion_fields(session: Any, tenant_id: str, run_id: int) -> dict[str, str]:
    """The suggested post format and the reason for it, for run detail."""
    fmt, reason = suggest_post_format_with_reason(session, tenant_id, run_id)
    return {"post_format_suggested": fmt, "post_format_reason": reason}


def error_message(exc: Exception) -> str:
    if isinstance(
        exc,
        (
            NotFound,
            InvalidState,
            ValueError,
            ResearchError,
            SearchError,
            DraftError,
            SeoError,
            RefinerError,
            NarratorError,
            ManagingEditorError,
            TTSError,
            WordPressError,
        ),
    ):
        return clean_error_text(str(exc))
    return f"Unexpected error: {clean_error_text(str(exc))}"
