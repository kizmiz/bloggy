"""WordPress publishing, performance metrics and the managing-editor edit loop."""

from __future__ import annotations

import html as html_lib
import logging
import shutil
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select

from bloggy.agents.managing_editor import ManagingEditorError, run_managing_editor
from bloggy.agents.schemas import EditProposalBatch
from bloggy.agents.usage import USAGE_LOCK, merge_usage
from bloggy.core.assets import LocalAssetStore, get_asset_store
from bloggy.core.config import Config, bloggy_home, load_config, save_config
from bloggy.core.db import session_scope
from bloggy.core.feedback_taxonomy import category_labels
from bloggy.core.jsonutil import jsonable
from bloggy.core.models import DEFAULT_TENANT, Feedback, Video
from bloggy.core.repositories import (
    ArticleRepository,
    AudioRepository,
    EventRepository,
    FeedbackRepository,
    FigureRepository,
    PerformanceRepository,
    ProfileRepository,
    PromptRepository,
    ProposalRepository,
    PublicationRepository,
    RunRepository,
    VideoRepository,
    infer_feedback_stage,
    metric_to_dict,
    profile_to_dict,
    proposal_to_dict,
    publication_to_dict,
)
from bloggy.core.secrets import delete_key, get_key, store_key
from bloggy.core.telemetry import span
from bloggy.providers.wordpress import (
    WordPressClient,
    WordPressError,
    authorize_application_url,
    normalize_wordpress_url,
)
from bloggy.providers.wordpress_cli import WordPressCliClient
from bloggy.services.decision_weights import (
    DecisionWeight,
    coerce_decision_weight,
    heuristic_weight,
    weigh_decision,
)
from bloggy.services.export import (
    display_markdown,
    embed_storyboard,
    figure_keys_in,
    file_stem,
    markdown_to_html,
    resolve_figure_refs,
)
from bloggy.services.post_format import (
    POST_FORMATS,
    packaging_format,
    suggest_post_format_with_reason,
)
from bloggy.services.research import InvalidState, NotFound, add_block_markers

log = logging.getLogger("bloggy.performance")

# Cumulative view counters creep up on every sweep. Only a meaningful jump is worth a new
# performance learning note; small deltas stay stored as metrics but do not feed the refiner.
METRIC_LEARNING_MIN_RELATIVE = 0.25
METRIC_LEARNING_MIN_ABSOLUTE = 5


def _metric_change_is_meaningful(
    baseline: tuple[int, int, int], reading: tuple[int, int, int]
) -> bool:
    for before, after in zip(baseline, reading, strict=True):
        delta = abs(after - before)
        threshold = max(
            METRIC_LEARNING_MIN_ABSOLUTE, before * METRIC_LEARNING_MIN_RELATIVE
        )
        if delta and delta >= threshold:
            return True
    return False


def _site_host(url: str | None) -> str:
    if not url:
        return ""
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _resolve_wp_bin(config: Config) -> str | None:
    found = shutil.which("wp")
    if found:
        return found
    for candidate in (
        Path(config.wp_cli_path) if config.wp_cli_path else None,
        bloggy_home() / "bin" / "wp",
    ):
        if candidate is not None:
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return None


def _strip_duplicate_h1(markdown: str, title: str) -> str:
    """Avoid repeating the post title as an H1 inside WordPress post body HTML."""
    lines = markdown.lstrip("\n").splitlines()
    if lines and lines[0].startswith("# "):
        heading = lines[0][2:].strip().casefold()
        if heading == (title or "").strip().casefold():
            return "\n".join(lines[1:]).lstrip("\n")
    return markdown


def _minutes_label(duration_s: float | None) -> str:
    """Round a running time to whole minutes for a caption ("1 min", "6 min")."""
    if not duration_s or duration_s <= 0:
        return ""
    return f"{max(1, round(duration_s / 60))} min"


def _caption(text: str) -> str:
    return f'<figcaption class="wp-element-caption">{html_lib.escape(text)}</figcaption>'


def _wordpress_audio_block(
    source_url: str, media_id: int | None = None, duration_s: float | None = None
) -> str:
    """Render a native WordPress audio block (audio only, never video).

    The caption tells readers what the player is: the article read aloud, and how long.
    """
    safe_url = html_lib.escape(source_url, quote=True)
    attrs = f' {{"id":{int(media_id)}}}' if media_id else ""
    minutes = _minutes_label(duration_s)
    caption = _caption(
        f"Listen to this article ({minutes})." if minutes else "Listen to this article."
    )
    return (
        f"<!-- wp:audio{attrs} -->\n"
        f'<figure class="wp-block-audio"><audio controls src="{safe_url}"></audio>'
        f"{caption}</figure>\n"
        "<!-- /wp:audio -->"
    )


def _wordpress_video_block(
    source_url: str,
    media_id: int | None = None,
    poster_url: str | None = None,
    duration_s: float | None = None,
    voiced: bool = False,
) -> str:
    """Render a native WordPress video block for the article's explainer video.

    ``poster_url`` is a still from the video, shown before it plays.
    """
    safe_url = html_lib.escape(source_url, quote=True)
    attrs = f' {{"id":{int(media_id)}}}' if media_id else ""
    poster = f' poster="{html_lib.escape(poster_url, quote=True)}"' if poster_url else ""
    minutes = _minutes_label(duration_s)
    lead = "Watch the narrated explainer" if voiced else "Watch the explainer"
    caption = _caption(f"{lead} ({minutes})." if minutes else f"{lead}.")
    return (
        f"<!-- wp:video{attrs} -->\n"
        f'<figure class="wp-block-video"><video controls{poster} src="{safe_url}"></video>'
        f"{caption}</figure>\n"
        "<!-- /wp:video -->"
    )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _published_comment(target: str, packaging: dict[str, Any]) -> str:
    """What the editor's publish decision says, in words: what went out, and where.

    The live post's URL is kept in the weight metadata rather than here, so the weigher, the
    refiner and the Desk read a sentence instead of a link.
    """
    if target != "wordpress":
        return "Published by hand."
    fmt = packaging_format(packaging)
    return {
        "video": "Published to WordPress as a video post, the voiced video on top.",
        "audio": "Published to WordPress as an audio post, the narration player on top.",
        "text": "Published to WordPress as a text post, the article alone.",
    }[fmt]


def _post_packaging(session: Any, tenant_id: str, run_id: int) -> dict[str, Any]:
    """What went out with the live WordPress post: video, narration player, figures.

    Performance notes carry this so the Refiner can compare how differently packaged posts
    do. Empty when the run has no live WordPress post (a link marked by hand says nothing
    about what the post carries).
    """
    pub = PublicationRepository(session, tenant_id).latest_wordpress_for_run(run_id)
    if pub is None or pub.status != "published":
        return {}
    video_on_top = bool(pub.video_url)
    video_voiced = False
    if video_on_top and pub.video_key:
        video = session.scalar(
            select(Video).where(
                Video.tenant_id == tenant_id,
                Video.run_id == run_id,
                Video.final_key == pub.video_key,
            )
        )
        video_voiced = bool(video is not None and video.audio_key)
    figures = sum(
        1
        for row in FigureRepository(session, tenant_id).list_for_run(run_id)
        if row.status == "ready" and row.wp_url
    )
    packaging = {
        "video_on_top": video_on_top,
        "video_voiced": video_voiced,
        "narration_player": bool(pub.audio_url),
        "figures": figures,
    }
    packaging["format"] = packaging_format(packaging)
    return packaging


    video = VideoRepository(session, tenant_id).latest_ready_for_run(run_id)
    if video is not None and video.final_key and video.audio_key:
        return "video"
    audio = AudioRepository(session, tenant_id).latest_ready_for_run(run_id)
    if audio is not None and audio.audio_key:
        return "audio"
    return "text"


def _packaging_sentence(packaging: dict[str, Any]) -> str:
    """Say in words what the post carried, for the performance learning note."""
    parts: list[str] = []
    if packaging.get("video_on_top"):
        parts.append(
            "the narrated video on top"
            if packaging.get("video_voiced")
            else "the silent video on top"
        )
    if packaging.get("narration_player"):
        parts.append("the narration player" + ("" if parts else " on top"))
    figures = int(packaging.get("figures") or 0)
    if figures:
        parts.append("1 figure" if figures == 1 else f"{figures} figures")
    if not parts:
        return "The post went out as text only."
    if len(parts) == 1:
        joined = parts[0]
    else:
        joined = ", ".join(parts[:-1]) + " and " + parts[-1]
    return f"The post went out with {joined}."


def _featured_figure(
    body_md: str,
    rows: list[dict[str, Any]],
    urls: dict[str, str],
    uploads: dict[str, dict[str, Any]],
) -> tuple[str | None, int | None]:
    """Pick the first figure the article shows that WordPress holds as media.

    Returns its key and media id, or ``(None, None)`` when no figure made it up.
    """
    media_ids: dict[str, int] = {}
    for row in rows:
        if row["key"] in urls and isinstance(row.get("wp_media_id"), int):
            media_ids[row["key"]] = row["wp_media_id"]
    for key, upload in uploads.items():
        if isinstance(upload.get("wp_media_id"), int):
            media_ids[key] = upload["wp_media_id"]
    for key in figure_keys_in(body_md):
        if key in media_ids:
            return key, media_ids[key]
    return None, None


class PerformanceService:
    def __init__(
        self,
        *,
        config: Config | None = None,
        tenant_id: str = DEFAULT_TENANT,
        managing_editor: Callable[..., tuple[EditProposalBatch, dict]] | None = None,
        weigher: Callable[..., tuple[DecisionWeight, dict[str, Any]]] | None = None,
        wordpress_factory: Callable[[Config], Any] | None = None,
        assets: LocalAssetStore | None = None,
    ) -> None:
        self._config_is_default = config is None
        self.config = config or load_config()
        self.tenant_id = tenant_id
        self.managing_editor = managing_editor or run_managing_editor
        self.weigher = weigher or weigh_decision
        self._default_wordpress = wordpress_factory is None
        self.wordpress_factory = wordpress_factory or self._make_wordpress_client
        # Builds the REST client used to verify candidate credentials (overridable in tests).
        self.wordpress_rest_client: Callable[[str, str, str], Any] = WordPressClient
        self._wp_check_cache: tuple[Any, float, dict[str, Any]] | None = None
        self._wp_check_gen = 0
        self.assets = assets or get_asset_store(self.config)

    def _wordpress_client(self) -> Any:
        # Read config fresh so `bloggy init` / Connectors changes apply without a restart.
        config = load_config() if self._default_wordpress else self.config
        return self.wordpress_factory(config)

    def _make_wordpress_client(self, config: Config) -> Any:
        if config.wordpress_mode == "cli":
            return WordPressCliClient(
                path=config.wordpress_path,
                ssh=config.wordpress_ssh,
                wp_bin=_resolve_wp_bin(config),
            )
        if not config.wordpress_url or not config.wordpress_username:
            raise InvalidState("WordPress is not connected. Run `bloggy wordpress connect`.")
        password = get_key("wordpress")
        if not password:
            raise InvalidState("No WordPress app password stored. Run `bloggy wordpress connect`.")
        return WordPressClient(config.wordpress_url, config.wordpress_username, password)

    # ---- WordPress connection ------------------------------------------

    def wordpress_status(self) -> dict[str, Any]:
        config = load_config()
        mode = config.wordpress_mode or "rest"
        if mode == "cli":
            wp_bin = _resolve_wp_bin(config)
            connected = bool(wp_bin)
            return {
                "connected": connected,
                "mode": "cli",
                "url": normalize_wordpress_url(config.wordpress_url or "") or None,
                "username": config.wordpress_username or None,
                "path": config.wordpress_path or None,
                "ssh": config.wordpress_ssh or None,
                "has_password": bool(get_key("wordpress")),
                "wp_cli": wp_bin,
            }
        return {
            "connected": bool(
                config.wordpress_url and config.wordpress_username and get_key("wordpress")
            ),
            "mode": "rest",
            "url": normalize_wordpress_url(config.wordpress_url) or None,
            "username": config.wordpress_username or None,
            "path": None,
            "ssh": None,
            "has_password": bool(get_key("wordpress")),
        }

    WORDPRESS_CHECK_TTL_S = 300.0

    def _invalidate_wp_check(self) -> None:
        self._wp_check_cache = None
        self._wp_check_gen += 1

    def wordpress_check(self, *, refresh: bool = False) -> dict[str, Any]:
        """Test the saved WordPress sign-in before the editor clicks Publish.

        Returns `ok` (True ready, False definitively blocked, None unverified because the
        site could not be reached), `reason` ("auth", "role", "not_connected", "unreachable"),
        `can_publish` (None when the host hides capabilities), the signed-in user and a
        plain-language `problem`. Definitive results are cached for a few minutes so the
        publish panel can ask on every visit; transient failures are not cached.
        """
        import hashlib
        import time

        status = self.wordpress_status()
        password = get_key("wordpress") or ""
        fingerprint = hashlib.sha256(password.encode("utf-8")).hexdigest()[:12]
        key = (
            status.get("mode"),
            status.get("url"),
            status.get("username"),
            status.get("path"),
            status.get("ssh"),
            status.get("wp_cli"),
            fingerprint,
        )
        cached = self._wp_check_cache
        if (
            not refresh
            and cached is not None
            and cached[0] == key
            and time.monotonic() - cached[1] < self.WORDPRESS_CHECK_TTL_S
        ):
            return cached[2]
        generation = self._wp_check_gen
        result: dict[str, Any] = {
            "connected": bool(status.get("connected")),
            "mode": status.get("mode"),
            "url": status.get("url"),
            "ok": False,
            "reason": None,
            "can_publish": None,
            "username": status.get("username"),
            "problem": None,
        }
        if not status.get("connected"):
            result["reason"] = "not_connected"
            result["problem"] = "WordPress is not connected yet."
        else:
            try:
                client = self._wordpress_client()
                try:
                    if hasattr(client, "identity"):
                        identity = client.identity()
                        result["username"] = identity.get("username") or result["username"]
                        result["can_publish"] = identity.get("can_publish")
                        if identity.get("can_publish") is False:
                            result["reason"] = "role"
                            result["problem"] = (
                                f"{result['username']} can only save drafts on this site. "
                                "Ask for the Author, Editor or Administrator role to publish live."
                            )
                    else:
                        client.me()
                        result["can_publish"] = True
                    result["ok"] = True
                finally:
                    close = getattr(client, "close", None)
                    if close is not None:
                        close()
            except InvalidState as exc:
                result["ok"] = False
                result["reason"] = "not_connected"
                result["problem"] = str(exc)
            except WordPressError as exc:
                text = str(exc)
                if text.startswith(("WordPress 401", "WordPress 403")):
                    result["ok"] = False
                    result["reason"] = "auth"
                    result["problem"] = (
                        "WordPress rejected the saved sign-in. Sign in again with "
                        "“Approve Bloggy on WordPress”."
                    )
                else:
                    # Timeout, 5xx, redirect or WAF block: the sign-in was not tested.
                    # Don't block publishing on a failed pre-check.
                    result["ok"] = None
                    result["reason"] = "unreachable"
                    result["problem"] = text.split(" WordPress did not accept")[0]
        definitive = result["ok"] is True or result["reason"] in (
            "auth",
            "role",
            "not_connected",
        )
        if definitive and self._wp_check_gen == generation:
            self._wp_check_cache = (key, time.monotonic(), result)
        return result

    def wordpress_connect(
        self,
        url: str | None = None,
        username: str | None = None,
        app_password: str | None = None,
        *,
        mode: str = "rest",
        path: str | None = None,
        ssh: str | None = None,
        validate: bool = False,
    ) -> dict[str, Any]:
        mode = (mode or "rest").strip().lower()
        if mode not in ("rest", "cli"):
            raise ValueError("mode must be 'rest' or 'cli'")
        config = load_config()
        if mode == "cli":
            wp_bin = _resolve_wp_bin(config)
            client = WordPressCliClient(
                path=path, ssh=ssh, wp_bin=wp_bin
            )
            detected_url = normalize_wordpress_url(url or "")
            if validate or not detected_url:
                info = client.me()
                detected_url = normalize_wordpress_url(info.get("url") or detected_url)
            config.wordpress_mode = "cli"
            config.wordpress_url = detected_url or None
            config.wordpress_username = (username or "").strip() or None
            config.wordpress_path = (path or "").strip() or None
            config.wordpress_ssh = (ssh or "").strip() or None
            if wp_bin:
                config.wp_cli_path = wp_bin
            save_config(config)
            self.config = config
            return self.wordpress_status()

        url = normalize_wordpress_url(url or "")
        username = (username or "").strip()
        app_password = (app_password or "").strip()
        if not url or not username or not app_password:
            raise ValueError("url, username and app password are required for REST mode.")
        identity: dict[str, Any] | None = None
        if validate:
            identity = self._verify_wordpress_rest(url, username, app_password)
            # Store the login WordPress reports, so an email sign-in keeps working.
            username = identity.get("username") or username
        config.wordpress_mode = "rest"
        config.wordpress_url = url
        config.wordpress_username = username
        config.wordpress_path = None
        config.wordpress_ssh = None
        save_config(config)
        store_key("wordpress", app_password)
        self.config = config
        self._invalidate_wp_check()
        status = self.wordpress_status()
        if identity is not None:
            status["identity"] = identity
            if identity.get("can_publish") is False:
                status["warning"] = (
                    f"Signed in as {identity.get('username') or username}, but this user can "
                    "only save drafts. Ask a site administrator for the Author, Editor or "
                    "Administrator role to publish live."
                )
        return status

    def wordpress_authorize(self, url: str | None = None) -> dict[str, str]:
        """Return the site's page for approving Bloggy and creating an Application Password."""
        target = normalize_wordpress_url(url or "") or normalize_wordpress_url(
            load_config().wordpress_url or ""
        )
        if not target:
            raise ValueError("Enter your WordPress site URL first.")
        try:
            return authorize_application_url(target)
        except WordPressError as exc:
            raise ValueError(str(exc)) from exc

    def _verify_wordpress_rest(
        self, url: str, username: str, app_password: str
    ) -> dict[str, Any]:
        compact = app_password.replace(" ", "")
        try:
            client = self.wordpress_rest_client(url, username, app_password)
            try:
                identity = client.identity()
            finally:
                close = getattr(client, "close", None)
                if close is not None:
                    close()
        except WordPressError as exc:
            if str(exc).startswith(("WordPress 401", "WordPress 403")):
                hint = (
                    "That doesn't look like an Application Password (they are 24 letters and "
                    "digits, shown in groups of four). "
                    if not (len(compact) == 24 and compact.isalnum())
                    else ""
                )
                raise ValueError(
                    "WordPress did not accept that sign-in. "
                    + hint
                    + "Use “Approve Bloggy on WordPress” to create an Application Password "
                    "while signed in to your site, then paste it here with your WordPress "
                    "username or email."
                ) from exc
            raise ValueError(str(exc)) from exc
        if identity.get("can_publish") is False and identity.get("can_edit") is False:
            raise ValueError(
                f"Signed in as {identity.get('username') or username}, but this user cannot "
                "write posts. Use an account with the Author, Editor or Administrator role."
            )
        return identity

    def wordpress_disconnect(self) -> dict[str, Any]:
        self._invalidate_wp_check()
        delete_key("wordpress")
        config = load_config()
        config.wordpress_url = None
        config.wordpress_username = None
        config.wordpress_mode = "rest"
        config.wordpress_path = None
        config.wordpress_ssh = None
        save_config(config)
        self.config = config
        return self.wordpress_status()

    # ---- publishing -----------------------------------------------------

    def publication(self, run_id: int) -> dict | None:
        with session_scope() as session:
            row = PublicationRepository(session, self.tenant_id).latest_for_run(run_id)
            return publication_to_dict(row) if row else None

    def publish(
        self,
        run_id: int,
        *,
        target: str = "wordpress",
        mode: str = "draft",
        url: str | None = None,
        include_audio: bool | None = None,
        include_video: bool = False,
        publish_at: datetime | None = None,
        post_format: str | None = None,
    ) -> dict:
        """Publish or mark published.

        ``post_format`` ("video", "audio" or "text") says what goes on top of the post and is
        remembered on the run: the voiced video, the narration player, or nothing. Without it,
        and without explicit include flags, the format the editor chose earlier applies.

        Voice and video go hand in hand: with ``include_audio=None`` the narration player goes
        on top unless the chosen video already carries the voice-over, so it never plays twice.

        ``mode="schedule"`` with ``publish_at`` has WordPress publish the post at that time;
        Bloggy counts it as published (and learns from it) once the time has passed.
        """
        if target not in ("wordpress", "manual"):
            raise ValueError("target must be wordpress or manual")
        if mode not in ("draft", "publish", "manual", "schedule"):
            raise ValueError("mode must be draft, publish, schedule or manual")
        if mode == "schedule":
            if target != "wordpress":
                raise ValueError("Only WordPress posts can be scheduled.")
            if publish_at is None:
                raise ValueError("Pass the date and time to publish at.")
            if publish_at.tzinfo is None:
                publish_at = publish_at.replace(tzinfo=UTC)
            publish_at = publish_at.astimezone(UTC)
            if publish_at <= datetime.now(UTC) + timedelta(minutes=1):
                raise ValueError("Pick a time in the future to schedule the post.")
        if post_format is not None and post_format not in POST_FORMATS:
            raise ValueError("post_format must be video, audio or text")
        if target == "wordpress":
            with session_scope() as session:
                run_repo = RunRepository(session, self.tenant_id)
                run = run_repo.get(run_id)
                if run is None:
                    raise NotFound(f"Run {run_id} not found")
                stored = (run.config or {}).get("post_format")
                if post_format is not None:
                    if stored != post_format:
                        run_repo.update(
                            run, config={**(run.config or {}), "post_format": post_format}
                        )
                elif include_audio is None and not include_video and stored in POST_FORMATS:
                    post_format = stored
                if post_format == "video":
                    ready = VideoRepository(session, self.tenant_id).latest_ready_for_run(run_id)
                    if ready is None or not ready.final_key:
                        raise InvalidState(
                            "This is a video post, but no video is rendered yet. Render it "
                            "with its voice-over first, or publish it as an audio or text post."
                        )
            if post_format is not None:
                include_video = post_format == "video"
                include_audio = post_format == "audio"
        audio_key: str | None = None
        audio_format: str = "mp3"
        video_key: str | None = None
        poster_key: str | None = None
        audio_duration: float | None = None
        video_duration: float | None = None
        video_voiced = False
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            if article is None:
                raise InvalidState("Draft an article before publishing.")
            title = article.title
            body_md = _strip_duplicate_h1(display_markdown(article.markdown), title)
            content = ""
            # Finished figures go up with the post; the rest are left out of it.
            figure_rows = [
                {
                    "key": row.key,
                    "asset_key": row.asset_key,
                    "alt": row.alt,
                    "wp_site": row.wp_site or "",
                    "wp_asset_key": row.wp_asset_key or "",
                    "wp_url": row.wp_url,
                    "wp_media_id": row.wp_media_id,
                }
                for row in FigureRepository(session, self.tenant_id).list_for_run(run_id)
                if row.status == "ready" and row.asset_key
            ]
            article_id = article.id
            article_updated_at = article.updated_at
            excerpt = article.summary or None
            tags = list(article.tags or [])
            category = article.category or None
            focus_keyword = tags[0] if tags else (category or "")
            ready_video = (
                VideoRepository(session, self.tenant_id).latest_ready_for_run(run_id)
                if target == "wordpress" and include_video
                else None
            )
            if include_audio is None:
                include_audio = not (
                    ready_video is not None
                    and ready_video.final_key
                    and ready_video.audio_key
                )
            if target == "wordpress" and include_audio:
                # The article's audio track rides as a wp:audio block; with a video chosen,
                # the finished render rides as a wp:video block on top of it.
                ready_audio = AudioRepository(session, self.tenant_id).latest_ready_for_run(
                    run_id
                )
                if ready_audio is not None and ready_audio.audio_key:
                    audio_key = ready_audio.audio_key
                    audio_format = ready_audio.format or "mp3"
                    audio_duration = ready_audio.duration_s
            if target == "wordpress" and include_video:
                if ready_video is not None and ready_video.final_key:
                    video_key = ready_video.final_key
                    poster_key = ready_video.thumbnail_key or None
                    video_duration = ready_video.duration_s
                    video_voiced = bool(ready_video.audio_key)

        if target == "manual":
            if not url:
                raise ValueError("Pass the published URL when marking manually.")
            parsed_url = urlparse(url.strip())
            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                raise ValueError("Published URL must start with http:// or https://.")
            clean_url = url.strip()
            manual_comment = "Published by hand."
            pub_weight, pub_usage = self._prepare_published_weight(
                run_id, "manual publish", clean_url, comment=manual_comment
            )
            with session_scope() as session:
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                pub = PublicationRepository(session, self.tenant_id).create(
                    run_id,
                    article_id,
                    target="manual",
                    mode="manual",
                    status="published",
                    url=clean_url,
                    article_updated_at=article_updated_at,
                )
                if article is not None:
                    ArticleRepository(session, self.tenant_id).update(
                        article, status="published", touch=False
                    )
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None and run.status in (
                    "article_ready",
                    "article_rejected",
                    "research_rejected",
                    "research_accepted",
                ):
                    RunRepository(session, self.tenant_id).update(
                        run,
                        status="article_accepted",
                        verdict="accept",
                        verdict_reason="",
                        verdict_comment="",
                        clear_error=True,
                    )
                pub_row = self._store_published_feedback(
                    session, run_id, "manual publish", manual_comment, pub_weight, url=clean_url
                )
                newly_published = pub_row is not None
                EventRepository(session, self.tenant_id).append(
                    "article.published",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"target": "manual", "url": clean_url},
                )
                payload_out = {
                    **publication_to_dict(pub),
                    "newly_published": newly_published,
                    "learning_weight": (
                        round(float(pub_row.weight or 1.0), 3) if pub_row else None
                    ),
                    "learning_source": pub_row.weight_source if pub_row else None,
                }
            if newly_published and pub_usage:
                self._record_weigher_usage(run_id, pub_usage)
            return payload_out

        with session_scope() as session:
            existing = PublicationRepository(session, self.tenant_id).latest_wordpress_for_run(
                run_id
            )
            existing_post_id = existing.wp_post_id if existing is not None else None
            existing_status = existing.status if existing is not None else None
            existing_url = existing.url if existing is not None else None
            existing_site_url = existing.site_url if existing is not None else ""
            existing_publish_at = existing.published_at if existing is not None else None
        config_now = load_config() if self._config_is_default else self.config
        configured_url = normalize_wordpress_url(config_now.wordpress_url or "")
        configured_host = _site_host(configured_url)
        guard_url = existing_site_url or existing_url
        if existing_post_id and guard_url and configured_host:
            if _site_host(guard_url) != configured_host:
                existing_post_id = None
                existing_status = None
        if mode == "schedule" and existing_status == "published":
            raise InvalidState(
                "This post is already live on WordPress; update it instead of scheduling it."
            )
        client = None
        audio_url: str | None = None
        audio_media_id: int | None = None
        audio_reused = False
        video_url: str | None = None
        video_media_id: int | None = None
        video_reused = False
        video_note = ""
        poster_url: str | None = None
        poster_media_id: int | None = None
        reuse_site = configured_url or existing_site_url or ""
        if audio_key and existing_post_id:
            # The same narration already went up with this post: point at that file again.
            with session_scope() as session:
                earlier = PublicationRepository(session, self.tenant_id).uploaded_audio(
                    run_id, audio_key, reuse_site
                )
                if earlier is not None:
                    audio_url = earlier.audio_url
                    audio_media_id = earlier.audio_media_id
                    audio_reused = True
        if video_key and existing_post_id:
            # The same finished video already went up with this post.
            with session_scope() as session:
                earlier = PublicationRepository(session, self.tenant_id).uploaded_video(
                    run_id, video_key, reuse_site
                )
                if earlier is not None:
                    video_url = earlier.video_url
                    video_media_id = earlier.video_media_id
                    video_reused = True
                    poster_url = earlier.video_poster_url or None
                    poster_media_id = earlier.video_poster_media_id
        try:
            client = self._wordpress_client()
            figure_urls, figure_uploads, figure_note = self._upload_figures(
                client, figure_rows, reuse_site, title, run_id
            )
            content = markdown_to_html(resolve_figure_refs(body_md, figure_urls))
            featured_key, featured_media_id = _featured_figure(
                body_md, figure_rows, figure_urls, figure_uploads
            )
            if audio_reused and audio_url:
                content = (
                    _wordpress_audio_block(audio_url, audio_media_id, audio_duration)
                    + "\n\n"
                    + content
                )
            elif (
                audio_key
                and hasattr(client, "upload_media")
                and self.assets.exists(audio_key)
            ):
                with self.assets.open(audio_key) as handle:
                    audio_bytes = handle.read()
                mime_type = "audio/wav" if audio_format == "wav" else "audio/mpeg"
                media = client.upload_media(
                    f"{file_stem(title, run_id)}-narration.{audio_format}",
                    audio_bytes,
                    mime_type,
                    title=f"{title} (Audio)",
                )
                uploaded_url = str((media or {}).get("source_url") or "").strip()
                if uploaded_url:
                    audio_url = uploaded_url
                    raw_id = (media or {}).get("id")
                    audio_media_id = int(raw_id) if isinstance(raw_id, int) else None
                    content = (
                        _wordpress_audio_block(
                            uploaded_url, (media or {}).get("id"), audio_duration
                        )
                        + "\n\n"
                        + content
                    )
            if video_key and not video_url:
                # Voice and video go hand in hand: the chosen render rides on top. A video
                # that cannot be uploaded must not stop the article from going out.
                try:
                    if hasattr(client, "upload_media") and self.assets.exists(video_key):
                        with self.assets.open(video_key) as handle:
                            video_bytes = handle.read()
                        media = client.upload_media(
                            f"{file_stem(title, run_id)}.mp4",
                            video_bytes,
                            "video/mp4",
                            title=f"{title} (Video)",
                        )
                        uploaded_url = str((media or {}).get("source_url") or "").strip()
                        if uploaded_url:
                            video_url = uploaded_url
                            raw_id = (media or {}).get("id")
                            video_media_id = int(raw_id) if isinstance(raw_id, int) else None
                        else:
                            video_note = "WordPress did not return a URL for the video."
                    else:
                        video_note = "The finished video file could not be read to upload."
                except Exception as exc:  # noqa: BLE001 - the post still goes out
                    video_note = f"The video could not be uploaded: {str(exc)[:200]}"
            if video_url and poster_key and not poster_url:
                # A still from the video is its poster, so the player is not a black box.
                poster_url, poster_media_id = self._upload_poster(
                    client, poster_key, title, run_id
                )
            if video_url:
                content = (
                    _wordpress_video_block(
                        video_url, video_media_id, poster_url, video_duration, video_voiced
                    )
                    + "\n\n"
                    + content
                )
            # Updating a scheduled post's draft keeps it scheduled for the same time.
            keep_scheduled = (
                mode == "draft"
                and existing_status == "scheduled"
                and existing_publish_at is not None
            )
            if keep_scheduled:
                publish_at = _as_utc(existing_publish_at)
            wp_status = {"publish": "publish", "schedule": "future"}.get(mode, "draft")
            if keep_scheduled:
                wp_status = "future"
            fields = {
                "excerpt": excerpt,
                "tags": tags,
                "category": category,
                "seo": {"description": excerpt or "", "focus_keyword": focus_keyword},
            }
            featured_from_video = False
            if not featured_media_id and video_url and poster_media_id:
                # No figure: the video's still stands in as the featured image.
                featured_media_id = poster_media_id
                featured_from_video = True
            if featured_media_id:
                # The first figure in the article doubles as the post's featured image,
                # the picture themes, feeds and link previews show for it.
                fields["featured_media"] = featured_media_id
            if wp_status == "future" and publish_at is not None:
                fields["date_gmt"] = publish_at.strftime("%Y-%m-%dT%H:%M:%S")
            elif mode == "publish" and existing_status == "scheduled":
                # Publishing a scheduled post now: move its date to now, or WordPress would
                # keep holding it for the scheduled time.
                fields["date_gmt"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S")
            keep_live = mode == "draft" and existing_status == "published"
            if existing_post_id and hasattr(client, "update"):
                try:
                    result = client.update(
                        existing_post_id,
                        title=title,
                        content=content,
                        status="publish" if keep_live else wp_status,
                        **fields,
                    )
                except WordPressError as exc:
                    if not str(exc).startswith("WordPress 404"):
                        raise
                    keep_live = False
                    result = client.publish(title, content, status=wp_status, **fields)
            else:
                result = client.publish(title, content, status=wp_status, **fields)
        except (WordPressError, InvalidState, Exception) as exc:  # noqa: BLE001
            # The pre-publish check may have cached "ok"; let the panel re-test.
            self._invalidate_wp_check()
            with session_scope() as session:
                pub = PublicationRepository(session, self.tenant_id).create(
                    run_id,
                    article_id,
                    target="wordpress",
                    mode=mode,
                    status="failed",
                )
                PublicationRepository(session, self.tenant_id).update(
                    pub, error=str(exc)[:2000]
                )
                EventRepository(session, self.tenant_id).append(
                    "publish.failed",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"error": str(exc)[:500]},
                )
                return publication_to_dict(pub)
        finally:
            close = getattr(client, "close", None)
            if close is not None:
                close()

        pub_weight: DecisionWeight | None = None
        pub_usage: dict[str, Any] = {}
        if mode == "publish" or keep_live:
            wp_comment = _published_comment(
                "wordpress",
                {"video_on_top": bool(video_url), "narration_player": bool(audio_url)},
            )
            pub_weight, pub_usage = self._prepare_published_weight(
                run_id, "wordpress publish", result.get("link") or "", comment=wp_comment
            )

        resolved_site_url = configured_url
        if not resolved_site_url and result.get("link"):
            parsed_link = urlparse(str(result["link"]))
            if parsed_link.scheme and parsed_link.netloc:
                resolved_site_url = f"{parsed_link.scheme}://{parsed_link.netloc}"

        with session_scope() as session:
            pub = PublicationRepository(session, self.tenant_id).create(
                run_id,
                article_id,
                target="wordpress",
                mode=mode,
                status=(
                    "published"
                    if (mode == "publish" or keep_live)
                    else "scheduled"
                    if wp_status == "future"
                    else "draft"
                ),
                wp_post_id=result.get("id"),
                url=result.get("link"),
                site_url=resolved_site_url,
                article_updated_at=article_updated_at,
                published_at=publish_at if wp_status == "future" else None,
            )
            if audio_url:
                PublicationRepository(session, self.tenant_id).update(
                    pub,
                    audio_key=audio_key or "",
                    audio_media_id=audio_media_id,
                    audio_url=audio_url,
                )
            if video_url:
                PublicationRepository(session, self.tenant_id).update(
                    pub,
                    video_key=video_key or "",
                    video_media_id=video_media_id,
                    video_url=video_url,
                    video_poster_url=poster_url,
                    video_poster_media_id=poster_media_id,
                )
            figure_repo = FigureRepository(session, self.tenant_id)
            for key, upload in figure_uploads.items():
                row = figure_repo.get(run_id, key)
                if row is not None:
                    figure_repo.update(row, **upload)
            if mode == "publish" or keep_live:
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if article is not None:
                    ArticleRepository(session, self.tenant_id).update(
                        article, status="published", touch=False
                    )
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None and run.status in (
                    "article_ready",
                    "article_rejected",
                    "research_rejected",
                    "research_accepted",
                ):
                    RunRepository(session, self.tenant_id).update(
                        run,
                        status="article_accepted",
                        verdict="accept",
                        verdict_reason="",
                        verdict_comment="",
                        clear_error=True,
                    )
                pub_row = self._store_published_feedback(
                    session,
                    run_id,
                    "wordpress publish",
                    wp_comment,
                    pub_weight,
                    url=result.get("link") or "",
                )
                newly_published = pub_row is not None
            else:
                pub_row = None
                newly_published = False
            EventRepository(session, self.tenant_id).append(
                "article.published",
                entity="run",
                entity_id=str(run_id),
                payload={
                    "target": "wordpress",
                    "mode": mode,
                    "wp_post_id": result.get("id"),
                    "url": result.get("link"),
                    "audio_attached": bool(audio_url),
                    "audio_url": audio_url,
                    "audio_reused": audio_reused,
                    "video_attached": bool(video_url),
                    "video_url": video_url,
                    "video_reused": video_reused,
                    "post_format": packaging_format(
                        {"video_on_top": bool(video_url), "narration_player": bool(audio_url)}
                    ),
                    "featured_figure": featured_key,
                    "featured_video_still": featured_from_video,
                    "scheduled_for": (
                        publish_at.isoformat() if wp_status == "future" and publish_at else None
                    ),
                },
            )
            if post_format == "video" and video_url and not video_voiced and not video_note:
                video_note = (
                    "The video on top is silent. Render it again with its voice-over so the "
                    "voice and the video go out together."
                )
            payload_out = {
                **publication_to_dict(pub),
                "newly_published": newly_published,
                "post_format": packaging_format(
                    {"video_on_top": bool(video_url), "narration_player": bool(audio_url)}
                ),
                "audio_attached": bool(audio_url),
                "audio_url": audio_url,
                "audio_reused": audio_reused,
                "video_attached": bool(video_url),
                "video_url": video_url,
                "video_reused": video_reused,
                "video_note": video_note,
                "figures_attached": len(figure_urls),
                "figure_note": figure_note,
                "featured_figure": featured_key,
                "featured_video_still": featured_from_video,
                "video_poster": bool(video_url and poster_url),
                "learning_weight": (
                    round(float(pub_row.weight or 1.0), 3) if pub_row else None
                ),
                "learning_source": pub_row.weight_source if pub_row else None,
            }
        if newly_published and pub_usage:
            self._record_weigher_usage(run_id, pub_usage)
        return payload_out

    def _upload_poster(
        self, client: Any, poster_key: str, title: str, run_id: int
    ) -> tuple[str | None, int | None]:
        """Upload the video's still; a failure leaves the video without a poster."""
        if not hasattr(client, "upload_media") or not self.assets.exists(poster_key):
            return None, None
        try:
            with self.assets.open(poster_key) as handle:
                data = handle.read()
            media = client.upload_media(
                f"{file_stem(title, run_id)}-video-still.png",
                data,
                "image/png",
                title=f"{title} (Video still)",
            )
        except Exception:  # noqa: BLE001 - the post still goes out
            log.exception("Video still upload failed for run %s", run_id)
            return None, None
        url = str((media or {}).get("source_url") or "").strip()
        raw_id = (media or {}).get("id")
        if not url:
            return None, None
        return url, int(raw_id) if isinstance(raw_id, int) else None

    def _upload_figures(
        self,
        client: Any,
        rows: list[dict[str, Any]],
        site: str,
        title: str,
        run_id: int,
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]], str]:
        """Upload finished figures once per site and image; reuse earlier uploads.

        Returns the URL for each figure, the upload fields to remember, and a note naming
        any figure that could not be uploaded (the post goes out without it).
        """
        urls: dict[str, str] = {}
        uploads: dict[str, dict[str, Any]] = {}
        failed: list[str] = []
        for row in rows:
            key = row["key"]
            if row["wp_url"] and row["wp_site"] == site and row["wp_asset_key"] == row["asset_key"]:
                urls[key] = row["wp_url"]
                continue
            if not hasattr(client, "upload_media") or not self.assets.exists(row["asset_key"]):
                failed.append(key)
                continue
            ext = row["asset_key"].rsplit(".", 1)[-1].lower()
            mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(
                ext, "image/png"
            )
            try:
                with self.assets.open(row["asset_key"]) as handle:
                    data = handle.read()
                media = client.upload_media(
                    f"{file_stem(title, run_id)}-{key}.{ext}",
                    data,
                    mime,
                    title=row["alt"] or f"{title} ({key})",
                )
            except Exception:  # noqa: BLE001 - one figure must not stop the post
                log.exception("Figure upload failed for run %s %s", run_id, key)
                failed.append(key)
                continue
            uploaded = str((media or {}).get("source_url") or "").strip()
            if not uploaded:
                failed.append(key)
                continue
            raw_id = (media or {}).get("id")
            urls[key] = uploaded
            uploads[key] = {
                "wp_site": site,
                "wp_asset_key": row["asset_key"],
                "wp_url": uploaded,
                "wp_media_id": int(raw_id) if isinstance(raw_id, int) else None,
            }
        note = ""
        if failed:
            note = (
                "These figures could not be uploaded and were left out of the post: "
                + ", ".join(failed)
                + "."
            )
        return urls, uploads, note

    def _prepare_published_weight(
        self, run_id: int, reason: str, url: str, *, comment: str
    ) -> tuple[DecisionWeight | None, dict[str, Any]]:
        """Weigh a publish. ``url`` is the live post's link (kept in the context, not shown as
        the editor's words); ``comment`` says what went out, for the weigher and the refiner."""
        if self._config_is_default:
            self.config = load_config()
        with session_scope() as session:
            existing = FeedbackRepository(session, self.tenant_id).for_run(run_id)
            if any(row.verdict == "published" for row in existing):
                return None, {}
            run = RunRepository(session, self.tenant_id).get(run_id, include_deleted=True)
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            context: dict[str, Any] = {"run_id": run_id, "stage": "draft"}
            if url:
                context["url"] = url
            if run is not None:
                context["topic"] = run.topic
                context["run_status"] = run.status
            if article is not None:
                if article.title:
                    context["article_title"] = article.title
                if article.category:
                    context["category"] = article.category
                if article.tags:
                    context["tags"] = list(article.tags)
        try:
            weight, usage = self.weigher(
                target_type="article",
                verdict="published",
                reasons=[reason],
                comment=comment,
                context=context,
                config=self.config,
            )
        except Exception as exc:  # noqa: BLE001 - weighting must not break publishing
            log.exception("Decision weigher failed; using heuristic weight")
            weight = heuristic_weight(
                target_type="article",
                verdict="published",
                reasons=[reason],
                comment=comment,
                error=str(exc)[:300],
                attempted_model=self.config.decision_model or None,
            )
            usage = {}
        return coerce_decision_weight(weight, usage)

    def promote_due_scheduled(self) -> list[int]:
        """Count scheduled WordPress posts whose time has come as published, and learn from them.

        WordPress publishes a scheduled post on its own; this keeps Bloggy's side in step so the
        run reads as published, its stats get pulled and publishing counts as a learning signal.
        Returns the run ids that went live.
        """
        now = datetime.now(UTC)
        with session_scope() as session:
            due: list[tuple[int, int, str, str]] = []
            repo = PublicationRepository(session, self.tenant_id)
            for row in repo.scheduled():
                if row.published_at is not None and _as_utc(row.published_at) <= now:
                    latest = repo.latest_wordpress_for_run(row.run_id)
                    if latest is not None and latest.id == row.id:
                        comment = _published_comment(
                            "wordpress",
                            {
                                "video_on_top": bool(latest.video_url),
                                "narration_player": bool(latest.audio_url),
                            },
                        )
                        due.append((row.id, row.run_id, row.url or "", comment))
        promoted: list[int] = []
        for pub_id, run_id, link, comment in due:
            weight, usage = self._prepare_published_weight(
                run_id, "wordpress publish", link, comment=comment
            )
            with session_scope() as session:
                repo = PublicationRepository(session, self.tenant_id)
                pub = repo.get(pub_id)
                if pub is None or pub.status != "scheduled":
                    continue
                repo.update(pub, status="published")
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if article is not None:
                    ArticleRepository(session, self.tenant_id).update(
                        article, status="published", touch=False
                    )
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is not None and run.status in (
                    "article_ready",
                    "article_rejected",
                    "research_rejected",
                    "research_accepted",
                ):
                    RunRepository(session, self.tenant_id).update(
                        run,
                        status="article_accepted",
                        verdict="accept",
                        verdict_reason="",
                        verdict_comment="",
                        clear_error=True,
                    )
                learned = self._store_published_feedback(
                    session, run_id, "wordpress publish", comment, weight, url=link
                )
                EventRepository(session, self.tenant_id).append(
                    "article.published",
                    entity="run",
                    entity_id=str(run_id),
                    payload={"target": "wordpress", "mode": "schedule", "url": link},
                )
            if learned is not None and usage:
                self._record_weigher_usage(run_id, usage)
            promoted.append(run_id)
        return promoted

    def _store_published_feedback(
        self,
        session,
        run_id: int,
        reason: str,
        comment: str,
        weight: DecisionWeight | None,
        *,
        url: str = "",
    ) -> Feedback | None:
        existing = FeedbackRepository(session, self.tenant_id).for_run(run_id)
        if any(row.verdict == "published" for row in existing):
            return None
        if weight is None:
            weight = heuristic_weight(
                target_type="article",
                verdict="published",
                reasons=[reason],
                comment=comment,
            )
        row = FeedbackRepository(session, self.tenant_id).create(
            run_id,
            target_type="article",
            target_id=None,
            verdict="published",
            reasons=[reason],
            comment=comment,
            stage="draft",
            weight=weight.weight,
            weight_source=weight.source,
            weight_model=weight.model,
            weight_meta={**weight.to_meta(), **({"url": url} if url else {})},
        )
        EventRepository(session, self.tenant_id).append(
            "feedback.recorded",
            entity="run",
            entity_id=str(run_id),
            payload={
                "stage": "draft",
                "target_type": row.target_type,
                "verdict": row.verdict,
                "weight": round(float(row.weight or 1.0), 3),
                "weight_source": row.weight_source or "default",
            },
        )
        return row

    def _record_weigher_usage(self, run_id: int, usage: dict[str, Any]) -> None:
        if any(isinstance(value, (int, float)) and value for value in usage.values()):
            self._record_agent(run_id, "weigher", usage)

    # ---- performance metrics -------------------------------------------

    def _metrics_comment(
        self,
        source: str,
        views: int,
        clicks: int,
        impressions: int,
        ctr: float | None,
        *,
        likes: int = 0,
        comments: int = 0,
    ) -> str:
        parts = [f"{views} views"]
        if clicks:
            parts.append(f"{clicks} clicks")
        if impressions:
            parts.append(f"{impressions} impressions")
        if ctr is not None:
            parts.append(f"CTR {ctr:.1%}")
        if likes:
            parts.append(f"{likes} likes")
        if comments:
            parts.append(f"{comments} comments")
        label = "WordPress" if source == "wordpress" else "Recorded"
        return f"{label} metrics: " + ", ".join(parts) + "."

    def _prepare_metrics_weight(
        self, run_id: int, comment: str, context: dict[str, Any]
    ) -> tuple[DecisionWeight, dict[str, Any]]:
        if self._config_is_default:
            self.config = load_config()
        try:
            weight, usage = self.weigher(
                target_type="article",
                verdict="note",
                reasons=["performance metrics"],
                comment=comment,
                context=context,
                categories=["performance"],
                config=self.config,
            )
        except Exception as exc:  # noqa: BLE001 - weighting must not break metrics
            log.warning("Metrics decision weighting failed, using heuristic: %s", exc)
            weight = heuristic_weight(
                target_type="article",
                verdict="note",
                reasons=["performance metrics"],
                comment=comment,
                categories=["performance"],
                error=str(exc)[:300],
                attempted_model=self.config.decision_model or None,
            )
            usage = {}
        return coerce_decision_weight(weight, usage)

    def record_metrics(
        self,
        run_id: int,
        *,
        views: int = 0,
        clicks: int = 0,
        impressions: int = 0,
        ctr: float | None = None,
        avg_position: float | None = None,
        source: str = "manual",
        raw: dict | None = None,
    ) -> dict:
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            if ctr is None and impressions > 0:
                ctr = round(clicks / impressions, 4)
            # Published articles only: metrics are a dense learning signal for
            # what resonated, so feed them back into the editorial loop. Draft and
            # failed WordPress attempts are not live posts.
            has_publication = PublicationRepository(
                session, self.tenant_id
            ).has_published_for_run(run_id)
            article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
            should_learn = has_publication and (views > 0 or clicks > 0 or impressions > 0)
            learning_skipped: str | None = None
            if not has_publication:
                learning_skipped = "not published"
            elif not should_learn:
                learning_skipped = "no traffic recorded"
            previous = PerformanceRepository(session, self.tenant_id).latest_for_run(run_id)
            reading = (views, clicks, impressions)
            # Measure growth against the last reading that actually produced a learning note.
            # Every sweep stores a row, so comparing with the latest stored row would keep
            # moving the baseline and let slow steady growth never reach the threshold.
            baseline: tuple[int, int, int] | None = None
            perf_notes = [
                row
                for row in FeedbackRepository(session, self.tenant_id).for_run(run_id)
                if row.verdict == "note" and "performance" in (row.categories or [])
            ]
            if perf_notes:
                snapshot = (max(perf_notes, key=lambda row: row.id or 0).weight_meta or {}).get(
                    "metrics"
                )
                if isinstance(snapshot, dict):
                    baseline = (
                        int(snapshot.get("views") or 0),
                        int(snapshot.get("clicks") or 0),
                        int(snapshot.get("impressions") or 0),
                    )
            if should_learn and previous is not None:
                if (previous.views, previous.clicks, previous.impressions) == reading:
                    # Repeated refreshes with identical numbers carry no new signal; don't
                    # flood the learning loop with duplicate performance notes.
                    should_learn = False
                    learning_skipped = "unchanged since last reading"
                elif baseline is not None and not _metric_change_is_meaningful(baseline, reading):
                    should_learn = False
                    learning_skipped = "change since last reading is too small to learn from"
            learn_context: dict[str, Any] = {"run_id": run_id, "stage": "draft"}
            if run is not None:
                learn_context["topic"] = run.topic
                learn_context["run_status"] = run.status
            if article is not None:
                if article.title:
                    learn_context["article_title"] = article.title
                if article.category:
                    learn_context["category"] = article.category
                if article.tags:
                    learn_context["tags"] = list(article.tags)
            packaging = _post_packaging(session, self.tenant_id, run_id)
            if packaging:
                learn_context["packaging"] = packaging
        weight: DecisionWeight | None = None
        weight_usage: dict[str, Any] = {}
        comment = ""
        if should_learn:
            comment = self._metrics_comment(
                source,
                views,
                clicks,
                impressions,
                ctr,
                likes=int((raw or {}).get("likes") or 0),
                comments=int((raw or {}).get("comments") or 0),
            )
            if packaging:
                comment = f"{comment} {_packaging_sentence(packaging)}"
            weight, weight_usage = self._prepare_metrics_weight(run_id, comment, learn_context)
        with session_scope() as session:
            run = RunRepository(session, self.tenant_id).get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            metric = PerformanceRepository(session, self.tenant_id).create(
                run_id,
                source=source,
                views=views,
                clicks=clicks,
                impressions=impressions,
                ctr=ctr,
                avg_position=avg_position,
                raw=raw,
            )
            if weight is not None:
                learn_row = FeedbackRepository(session, self.tenant_id).create(
                    run_id,
                    target_type="article",
                    target_id=None,
                    verdict="note",
                    categories=["performance"],
                    reasons=["performance metrics"],
                    comment=comment,
                    stage="draft",
                    weight=weight.weight,
                    weight_source=weight.source,
                    weight_model=weight.model,
                    weight_meta={
                        **weight.to_meta(),
                        "metrics": {
                            "views": views,
                            "clicks": clicks,
                            "impressions": impressions,
                        },
                        **({"packaging": packaging} if packaging else {}),
                    },
                )
                EventRepository(session, self.tenant_id).append(
                    "feedback.recorded",
                    entity="run",
                    entity_id=str(run_id),
                    payload={
                        "stage": "draft",
                        "target_type": "article",
                        "categories": ["performance"],
                        "verdict": "note",
                        "weight": round(float(learn_row.weight or 1.0), 3),
                        "weight_source": learn_row.weight_source or "default",
                    },
                )
            EventRepository(session, self.tenant_id).append(
                "metrics.recorded",
                entity="run",
                entity_id=str(run_id),
                payload={"source": source, "views": views, "clicks": clicks},
            )
            result = metric_to_dict(metric)
            result["learning_recorded"] = weight is not None
            if weight is not None:
                result["learning_weight"] = round(float(weight.weight), 3)
            else:
                result["learning_skipped"] = learning_skipped
        if weight is not None and weight_usage:
            self._record_weigher_usage(run_id, weight_usage)
        return result

    def refresh_metrics(self, run_id: int) -> dict:
        with session_scope() as session:
            publication = PublicationRepository(
                session, self.tenant_id
            ).latest_wordpress_for_run(run_id)
            if publication is None or publication.wp_post_id is None:
                raise InvalidState(
                    "No WordPress post is linked to this run; record metrics manually."
                )
            post_id = publication.wp_post_id
            publication_url = publication.site_url or publication.url
        config_now = load_config() if self._config_is_default else self.config
        configured_host = _site_host(normalize_wordpress_url(config_now.wordpress_url or ""))
        if publication_url and configured_host and _site_host(publication_url) != configured_host:
            raise InvalidState(
                "The linked WordPress post belongs to a different site; publish again first."
            )
        client = self._wordpress_client()
        try:
            stats = client.fetch_metrics(post_id)
        except WordPressError as exc:
            raise InvalidState(str(exc)) from exc
        finally:
            close = getattr(client, "close", None)
            if close is not None:
                close()
        if not stats:
            raise InvalidState(
                "WordPress analytics are not available on this site: install the Bloggy "
                "stats plugin (wordpress/bloggy-stats.php) or use a Jetpack-connected site, "
                "or record metrics manually."
            )
        return self.record_metrics(
            run_id,
            views=int(stats.get("views", 0)),
            clicks=int(stats.get("clicks", 0)),
            impressions=int(stats.get("impressions", 0)),
            ctr=stats.get("ctr"),
            avg_position=stats.get("avg_position"),
            source="wordpress",
            raw=stats,
        )

    # ---- scheduled stats ---------------------------------------------------

    def metrics_schedule(self, now: datetime | None = None) -> dict[str, Any]:
        """When stats were last pulled, and when the next automatic pull is due."""
        if self._config_is_default:
            self.config = load_config()
        hours = float(self.config.defaults.metrics_refresh_hours or 0)
        now = now or datetime.now(UTC)
        with session_scope() as session:
            last = EventRepository(session, self.tenant_id).latest_of_types(
                ("metrics.refreshed",)
            )
            last_at = last.created_at if last is not None else None
            last_auto = bool((last.payload or {}).get("auto")) if last is not None else False
            has_posts = bool(
                PublicationRepository(session, self.tenant_id).published_wordpress_run_ids()
            )
        if last_at is not None and last_at.tzinfo is None:
            last_at = last_at.replace(tzinfo=UTC)
        connected = bool(self.config.wordpress_url or self.config.wordpress_mode == "cli")
        enabled = hours > 0
        next_at = (last_at + timedelta(hours=hours)) if (enabled and last_at) else None
        due = enabled and connected and has_posts and (next_at is None or next_at <= now)
        return {
            "every_hours": hours,
            "enabled": enabled,
            "last_at": last_at.isoformat() if last_at else None,
            "last_auto": last_auto,
            "next_at": next_at.isoformat() if next_at else None,
            "due": due,
        }

    def start_metrics_scheduler(self, *, check_every_s: float = 300.0) -> bool:
        """Pull stats for live posts on a timer, in the background."""
        if getattr(self, "_scheduler", None) is not None:
            return False
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(check_every_s if self._scheduler_ran else 30.0):
                self._scheduler_ran = True
                try:
                    self.promote_due_scheduled()
                except Exception:  # noqa: BLE001 - the timer must keep running
                    log.exception("Promoting scheduled posts failed")
                try:
                    if self.metrics_schedule()["due"]:
                        self.refresh_all_metrics(auto=True)
                except Exception:  # noqa: BLE001 - the timer must keep running
                    log.exception("Scheduled stats refresh failed")

        self._scheduler_ran = False
        self._scheduler_stop = stop
        self._scheduler = threading.Thread(target=loop, daemon=True, name="metrics-scheduler")
        self._scheduler.start()
        return True

    def refresh_all_metrics(self, *, auto: bool = False) -> dict:
        """Pull WordPress stats for every live post and feed changes into the learning loop."""
        with session_scope() as session:
            run_ids = PublicationRepository(
                session, self.tenant_id
            ).published_wordpress_run_ids()
            runs = RunRepository(session, self.tenant_id)
            topics = {}
            for rid in run_ids:
                run = runs.get(rid)
                if run is not None:
                    topics[rid] = run.topic
            run_ids = [rid for rid in run_ids if rid in topics]
        results: list[dict[str, Any]] = []
        for rid in run_ids:
            try:
                metric = self.refresh_metrics(rid)
            except Exception as exc:  # noqa: BLE001 - one bad post must not stop the sweep
                results.append(
                    {"run_id": rid, "topic": topics[rid], "ok": False, "error": str(exc)[:300]}
                )
                continue
            results.append(
                {
                    "run_id": rid,
                    "topic": topics[rid],
                    "ok": True,
                    "views": metric.get("views", 0),
                    "clicks": metric.get("clicks", 0),
                    "impressions": metric.get("impressions", 0),
                    "learning_recorded": bool(metric.get("learning_recorded")),
                    "learning_skipped": metric.get("learning_skipped"),
                }
            )
        summary = {
            "posts": len(results),
            "refreshed": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"]),
            "learned": sum(1 for r in results if r.get("learning_recorded")),
            "results": results,
        }
        with session_scope() as session:
            EventRepository(session, self.tenant_id).append(
                "metrics.refreshed",
                payload={
                    **{k: v for k, v in summary.items() if k != "results"},
                    "auto": auto,
                },
            )
        return summary

    def metrics(self, run_id: int) -> dict:
        with session_scope() as session:
            repo = PerformanceRepository(session, self.tenant_id)
            latest = repo.latest_for_run(run_id)
            history = repo.history(run_id)
            return {
                "latest": metric_to_dict(latest) if latest else None,
                "history": [metric_to_dict(row) for row in history],
            }

    # ---- managing editor proposals -------------------------------------

    def generate_proposals(self, run_id: int) -> dict:
        if self._config_is_default:
            self.config = load_config()
        with span("managing_editor.run", run_id=run_id):
            with session_scope() as session:
                run = RunRepository(session, self.tenant_id).get(run_id)
                if run is None:
                    raise NotFound(f"Run {run_id} not found")
                article = ArticleRepository(session, self.tenant_id).get_for_run(run_id)
                if article is None:
                    raise InvalidState("Draft an article before asking the managing editor.")
                metrics_repo = PerformanceRepository(session, self.tenant_id)
                latest = metrics_repo.latest_for_run(run_id)
                cohort_rows = [
                    row for row in metrics_repo.latest_all() if row.run_id != run_id
                ]
                cohort = {
                    "articles": len(cohort_rows),
                    "avg_views": round(
                        sum(row.views for row in cohort_rows) / len(cohort_rows), 1
                    )
                    if cohort_rows
                    else 0,
                    "avg_clicks": round(
                        sum(row.clicks for row in cohort_rows) / len(cohort_rows), 1
                    )
                    if cohort_rows
                    else 0,
                    "avg_ctr": round(
                        sum((row.ctr or 0) for row in cohort_rows) / len(cohort_rows), 4
                    )
                    if cohort_rows
                    else 0,
                }
                feedback = [
                    {
                        "target_type": row.target_type,
                        "verdict": row.verdict,
                        "reasons": row.reasons,
                        "comment": row.comment,
                    }
                    for row in FeedbackRepository(session, self.tenant_id).for_run(run_id)
                ]
                article_dict = {
                    "title": article.title,
                    "summary": article.summary,
                    "markdown": display_markdown(article.markdown),
                }
                metric_dict = metric_to_dict(latest) if latest else None
                # What the post carried, and how other posts of the same format do, so a weak
                # number can be read against the format as well as the words.
                packaging = _post_packaging(session, self.tenant_id, run_id)
                if packaging:
                    same = [
                        row
                        for row in cohort_rows
                        if (_post_packaging(session, self.tenant_id, row.run_id) or {}).get(
                            "format"
                        )
                        == packaging["format"]
                    ]
                    cohort["same_format"] = {
                        "format": packaging["format"],
                        "articles": len(same),
                        "avg_views": round(sum(row.views for row in same) / len(same), 1)
                        if same
                        else 0,
                    }
                profile_row = ProfileRepository(session, self.tenant_id).get()
                profile = profile_to_dict(profile_row) if profile_row else None
            try:
                batch, usage = self.managing_editor(
                    article=article_dict,
                    metrics=metric_dict,
                    cohort=cohort,
                    feedback=feedback,
                    config=self.config,
                    packaging=packaging or None,
                    profile=profile,
                )
            except ManagingEditorError:
                raise
            self._record_agent(run_id, "managing_editor", usage)
            with session_scope() as session:
                repo = ProposalRepository(session, self.tenant_id)
                created = []
                for item in batch.proposals:
                    row = repo.create(
                        run_id,
                        headline=item.headline,
                        rationale=item.rationale,
                        evidence=item.evidence,
                        proposed_markdown=item.proposed_markdown,
                    )
                    created.append(proposal_to_dict(row))
                EventRepository(session, self.tenant_id).append(
                    "proposals.generated",
                    entity="run",
                    entity_id=str(run_id),
                    payload={
                        "count": len(created),
                        "summary": batch.summary,
                    },
                )
                return {"summary": batch.summary, "proposals": created}

    def list_proposals(self, run_id: int) -> list[dict]:
        with session_scope() as session:
            rows = ProposalRepository(session, self.tenant_id).for_run(run_id)
            return [proposal_to_dict(row) for row in rows]

    def get_proposal(self, proposal_id: int) -> dict:
        with session_scope() as session:
            row = ProposalRepository(session, self.tenant_id).get(proposal_id)
            if row is None:
                raise NotFound(f"Proposal {proposal_id} not found")
            return proposal_to_dict(row)

    def apply_proposal(self, proposal_id: int) -> dict:
        with session_scope() as session:
            repo = ProposalRepository(session, self.tenant_id)
            proposal = repo.get(proposal_id)
            if proposal is None:
                raise NotFound(f"Proposal {proposal_id} not found")
            if proposal.status != "proposed":
                raise InvalidState(f"Proposal {proposal_id} is already {proposal.status}.")
            article_repo = ArticleRepository(session, self.tenant_id)
            article = article_repo.get_for_run(proposal.run_id)
            if article is None:
                raise InvalidState("The article for this proposal no longer exists.")
            proposed = proposal.proposed_markdown.strip()
            if not proposed:
                raise InvalidState("This proposal has no revised Markdown to apply.")
            marked, blocks = add_block_markers(proposed)
            storyboard = article.storyboard or {}
            article_repo.update(
                article,
                markdown=embed_storyboard(marked, storyboard),
                blocks=blocks,
            )
            version = article_repo.add_version(
                proposal.run_id,
                title=article.title,
                markdown=proposed,
                author="managing_editor",
                note=proposal.headline,
            )
            repo.update(proposal, status="applied", applied_version=version.version)
            for other in repo.for_run(proposal.run_id):
                if other.id != proposal.id and other.status == "proposed":
                    repo.update(other, status="superseded")
            EventRepository(session, self.tenant_id).append(
                "proposal.applied",
                entity="run",
                entity_id=str(proposal.run_id),
                payload={"proposal_id": proposal.id, "version": version.version},
            )
            return proposal_to_dict(proposal)

    def dismiss_proposal(self, proposal_id: int) -> dict:
        with session_scope() as session:
            repo = ProposalRepository(session, self.tenant_id)
            proposal = repo.get(proposal_id)
            if proposal is None:
                raise NotFound(f"Proposal {proposal_id} not found")
            if proposal.status != "proposed":
                raise InvalidState(f"Proposal {proposal_id} is already {proposal.status}.")
            repo.update(proposal, status="dismissed")
            return proposal_to_dict(proposal)

    def set_post_format(self, run_id: int, post_format: str | None) -> dict:
        """Choose how the run's post goes out (video, audio or text); None clears the choice."""
        if post_format is not None and post_format not in POST_FORMATS:
            raise ValueError("post_format must be video, audio or text")
        with session_scope() as session:
            repo = RunRepository(session, self.tenant_id)
            run = repo.get(run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            config = dict(run.config or {})
            if post_format is None:
                config.pop("post_format", None)
            else:
                config["post_format"] = post_format
            repo.update(run, config=config)
            suggested, reason = suggest_post_format_with_reason(session, self.tenant_id, run_id)
            return {
                "run_id": run_id,
                "post_format": post_format,
                "post_format_suggested": suggested,
                "post_format_reason": reason,
            }

    def digest(self) -> dict:
        with session_scope() as session:
            metrics_repo = PerformanceRepository(session, self.tenant_id)
            latest = metrics_repo.latest_all()
            runs = RunRepository(session, self.tenant_id).list(include_deleted=True, limit=500)
            articles = ArticleRepository(session, self.tenant_id)
            proposals = ProposalRepository(session, self.tenant_id).pending()
            topics = {run.id: run.topic for run in runs}
            rows = []
            for metric in latest:
                article = articles.get_for_run(metric.run_id)
                packaging = _post_packaging(session, self.tenant_id, metric.run_id)
                rows.append(
                    {
                        "run_id": metric.run_id,
                        # How the live post went out; None for posts not live on WordPress.
                        "format": packaging.get("format") if packaging else None,
                        "topic": topics.get(metric.run_id, ""),
                        "title": article.title if article else "",
                        "views": metric.views,
                        "clicks": metric.clicks,
                        "impressions": metric.impressions,
                        "ctr": metric.ctr,
                        "avg_position": metric.avg_position,
                        "collected_at": (
                            metric.collected_at.isoformat() if metric.collected_at else None
                        ),
                    }
                )
            rows.sort(key=lambda row: row["views"], reverse=True)
            # How each post format does: the same comparison the Refiner makes from its notes.
            formats = []
            for fmt in POST_FORMATS:
                posts = [row for row in rows if row["format"] == fmt]
                if not posts:
                    continue
                impressions = sum(row["impressions"] for row in posts)
                formats.append(
                    {
                        "format": fmt,
                        "posts": len(posts),
                        "avg_views": round(sum(row["views"] for row in posts) / len(posts), 1),
                        "ctr": (
                            round(sum(row["clicks"] for row in posts) / impressions, 4)
                            if impressions
                            else None
                        ),
                    }
                )
            learning_rows = [
                row
                for row in FeedbackRepository(session, self.tenant_id).recent_for_learning(
                    24, max_sources=0
                )
                if row.target_type != "source"
            ]
            learning_rows.sort(
                key=lambda row: (float(row.weight or 0.0), row.id), reverse=True
            )
            learning_signals = []
            category_totals: dict[str, list[float]] = {}
            for row in learning_rows:
                for cat in getattr(row, "categories", None) or []:
                    category_totals.setdefault(cat, []).append(
                        float(row.weight or 1.0)
                    )
                if len(learning_signals) < 6:
                    cats = list(getattr(row, "categories", None) or [])
                    learning_signals.append(
                        {
                            "id": row.id,
                            "run_id": row.run_id,
                            "topic": topics.get(row.run_id, ""),
                            "stage": infer_feedback_stage(
                                row.target_type, getattr(row, "stage", None)
                            ),
                            "target_type": row.target_type,
                            "verdict": row.verdict,
                            "categories": cats,
                            "category_labels": category_labels(cats),
                            "comment": row.comment or "",
                            "quote": getattr(row, "quote", "") or "",
                            "weight": round(float(row.weight or 1.0), 3),
                            "weight_source": row.weight_source or "default",
                            "created_at": (
                                row.created_at.isoformat() if row.created_at else None
                            ),
                        }
                    )
            by_category = [
                {
                    "key": key,
                    "label": category_labels([key])[0],
                    "count": len(weights),
                    "avg_weight": round(sum(weights) / len(weights), 3),
                }
                for key, weights in category_totals.items()
            ]
            by_category.sort(key=lambda item: (-item["count"], item["key"]))
            prompt_repo = PromptRepository(session, self.tenant_id)
            active_fragments = prompt_repo.fragments(active_only=True)
            active_fragments.sort(
                key=lambda row: (
                    row.updated_at.timestamp() if row.updated_at else 0.0,
                    row.id,
                ),
                reverse=True,
            )
            learned_fragments = [
                {
                    "id": fragment.id,
                    "agent_role": fragment.agent_role,
                    "scope_type": fragment.scope_type,
                    "scope_value": fragment.scope_value,
                    "text": fragment.text,
                    "version": prompt_repo.latest_version(fragment.id),
                    "updated_at": (
                        fragment.updated_at.isoformat() if fragment.updated_at else None
                    ),
                }
                for fragment in active_fragments[:10]
            ]
            latest_commit = prompt_repo.latest_commit()
            last_commit = (
                {
                    "id": latest_commit.id,
                    "message": latest_commit.message,
                    "created_at": (
                        latest_commit.created_at.isoformat()
                        if latest_commit.created_at
                        else None
                    ),
                }
                if latest_commit and learned_fragments
                else None
            )
            return {
                "totals": {
                    "articles": len(rows),
                    "views": sum(row["views"] for row in rows),
                    "clicks": sum(row["clicks"] for row in rows),
                    "impressions": sum(row["impressions"] for row in rows),
                },
                "top": rows[:10],
                "formats": formats,
                "pending_proposals": [
                    proposal_to_dict(row) for row in proposals
                ],
                "learning": {
                    "recent": learning_signals,
                    "by_category": by_category,
                    "fragments": learned_fragments,
                    "fragment_count": len(active_fragments),
                    "last_commit": last_commit,
                },
                "metrics_schedule": self.metrics_schedule(),
            }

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
