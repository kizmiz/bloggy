"""Post formats: what goes on top of a published article.

Voice and video travel together. A video post carries its own voice-over, an audio post has
the narration player on top, and a text post is the article alone, its narration still
available as a tagged MP3 download.
"""

from __future__ import annotations

from typing import Any

from bloggy.core.repositories import (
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


def suggest_post_format(session: Any, tenant_id: str, run_id: int) -> str:
    """A run's post format when the editor has not chosen one.

    What already went to WordPress wins; otherwise the richest thing that is ready: a voiced
    video, then narration, then the article alone.
    """
    pub = PublicationRepository(session, tenant_id).latest_wordpress_for_run(run_id)
    if pub is not None and pub.status in ("published", "scheduled", "draft"):
        if pub.video_url:
            return "video"
        if pub.audio_url:
            return "audio"
        return "text"
    video = VideoRepository(session, tenant_id).latest_ready_for_run(run_id)
    if video is not None and video.final_key and video.audio_key:
        return "video"
    audio = AudioRepository(session, tenant_id).latest_ready_for_run(run_id)
    if audio is not None and audio.audio_key:
        return "audio"
    return "text"
