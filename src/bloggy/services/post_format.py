"""Post formats: what goes on top of a published article.

Voice and video travel together. A video post carries its own voice-over, an audio post has
the narration player on top, and a text post is the article alone, its narration still
available as a tagged MP3 download.
"""

from __future__ import annotations

from typing import Any

from bloggy.core.repositories import (
    ArticleRepository,
    AudioRepository,
    PublicationRepository,
    VideoRepository,
)

POST_FORMATS = ("video", "audio", "text")


def packaging_format(packaging: dict[str, Any]) -> str:
    """The post format a post's packaging amounts to."""
    if packaging.get("video_on_top"):
        return "video"
    if packaging.get("narration_player"):
        return "audio"
    return "text"


FORMAT_NOUN = {"video": "video posts", "audio": "audio posts", "text": "text posts"}

# How far back the editor's habit is read, and how many posts make a habit.
HABIT_WINDOW = 12
HABIT_MIN_IN_CATEGORY = 2
HABIT_MIN_OVERALL = 3


def editor_habit(session: Any, tenant_id: str, category: str = "") -> tuple[str, str] | None:
    """The format the editor usually publishes in, and why, from their recent live posts.

    The category's own posts count first; otherwise all of them. A habit needs a clear
    majority, so a split history suggests nothing.
    """
    posts = PublicationRepository(session, tenant_id).live_wordpress_posts(HABIT_WINDOW)
    if not posts:
        return None
    articles = ArticleRepository(session, tenant_id)
    formats: list[tuple[str, str]] = []
    for pub in posts:
        article = articles.get_for_run(pub.run_id)
        fmt = packaging_format(
            {"video_on_top": bool(pub.video_url), "narration_player": bool(pub.audio_url)}
        )
        formats.append((fmt, (article.category if article else "") or ""))
    key = category.strip().casefold()
    groups: list[tuple[list[str], int, str]] = []
    if key:
        in_category = [fmt for fmt, cat in formats if cat.strip().casefold() == key]
        groups.append((in_category, HABIT_MIN_IN_CATEGORY, f"{category.strip()} posts"))
    groups.append(([fmt for fmt, _ in formats], HABIT_MIN_OVERALL, "posts"))
    for picks, minimum, label in groups:
        if len(picks) < minimum:
            continue
        best = max(POST_FORMATS, key=picks.count)
        count = picks.count(best)
        if count * 2 > len(picks):
            return best, (
                f"You published {count} of your last {len(picks)} {label} as "
                f"{FORMAT_NOUN[best]}."
            )
    return None


def suggest_post_format_with_reason(
    session: Any, tenant_id: str, run_id: int, category: str = ""
) -> tuple[str, str]:
    """A run's post format when the editor has not chosen one, and the reason in words.

    What already went to WordPress wins; then the format the editor usually publishes in;
    then the richest thing that is ready (a voiced video, then narration); then text.
    """
    pub = PublicationRepository(session, tenant_id).latest_wordpress_for_run(run_id)
    if pub is not None and pub.status in ("published", "scheduled", "draft"):
        fmt = packaging_format(
            {"video_on_top": bool(pub.video_url), "narration_player": bool(pub.audio_url)}
        )
        return fmt, "Matches the post already on WordPress."
    if not category:
        article = ArticleRepository(session, tenant_id).get_for_run(run_id)
        category = (article.category if article else "") or ""
    habit = editor_habit(session, tenant_id, category)
    if habit is not None:
        return habit
    video = VideoRepository(session, tenant_id).latest_ready_for_run(run_id)
    if video is not None and video.final_key and video.audio_key:
        return "video", "A voiced video is ready."
    audio = AudioRepository(session, tenant_id).latest_ready_for_run(run_id)
    if audio is not None and audio.audio_key:
        return "audio", "The narration is ready."
    return "text", "Nothing besides the article is ready yet."


def suggest_post_format(session: Any, tenant_id: str, run_id: int, category: str = "") -> str:
    """The suggested post format alone; see suggest_post_format_with_reason."""
    return suggest_post_format_with_reason(session, tenant_id, run_id, category)[0]


def run_post_format(session: Any, tenant_id: str, run: Any, category: str = "") -> str:
    """The format a run is heading for: the editor's choice, else the suggestion."""
    chosen = (run.config or {}).get("post_format")
    if chosen in POST_FORMATS:
        return chosen
    return suggest_post_format(session, tenant_id, run.id, category)
