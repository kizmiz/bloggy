"""Storyboard validation and normalization for explainer videos.

The Drafter returns a storyboard as structured data. This module gives every
scene a stable id and an estimated duration, and enforces the limits the
renderer relies on.
"""

from __future__ import annotations

import uuid
from typing import Any

MAX_SCENES = 40
MAX_TOTAL_SECONDS = 3600.0
MIN_SCENE_SECONDS = 3.0
MAX_SCENE_SECONDS = 180.0
WORDS_PER_SECOND = 2.6


class StoryboardError(ValueError):
    pass


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def estimate_duration(narration: str, visual: str = "") -> float:
    words = len(narration.split()) + len(visual.split()) // 3
    seconds = words / WORDS_PER_SECOND if words else MIN_SCENE_SECONDS
    return round(max(MIN_SCENE_SECONDS, min(MAX_SCENE_SECONDS, seconds)), 1)


def normalize_storyboard(raw: Any, *, fallback_title: str = "") -> dict[str, Any]:
    """Return a normalized storyboard with scene ids and durations."""
    if not isinstance(raw, dict):
        return {"title": fallback_title, "scenes": []}
    title = _text(raw.get("title")) or fallback_title
    raw_scenes = raw.get("scenes")
    if not isinstance(raw_scenes, list):
        raw_scenes = []
    scenes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_scenes, start=1):
        if not isinstance(item, dict):
            raise StoryboardError(f"Scene {index} is not an object.")
        scene_id = _text(item.get("id"))
        if not scene_id or scene_id in seen_ids:
            scene_id = uuid.uuid4().hex[:8]
        seen_ids.add(scene_id)
        heading = _text(item.get("heading"))
        narration = _text(item.get("narration"))
        visual = _text(item.get("visual"))
        raw_equations = item.get("equations")
        equations = (
            [_text(eq) for eq in raw_equations if _text(eq)]
            if isinstance(raw_equations, list)
            else []
        )
        try:
            duration = float(item.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            duration = estimate_duration(narration, visual)
        duration = round(max(MIN_SCENE_SECONDS, min(MAX_SCENE_SECONDS, duration)), 1)
        scenes.append(
            {
                "id": scene_id,
                "heading": heading,
                "narration": narration,
                "visual": visual,
                "equations": equations,
                "duration": duration,
            }
        )
    return {"title": title, "scenes": scenes}


def validate_storyboard(raw: Any, *, fallback_title: str = "") -> dict[str, Any]:
    """Validate a storyboard before rendering. Raises StoryboardError on problems."""
    storyboard = normalize_storyboard(raw, fallback_title=fallback_title)
    scenes = storyboard["scenes"]
    if not scenes:
        raise StoryboardError("The article has no storyboard scenes to render.")
    if len(scenes) > MAX_SCENES:
        raise StoryboardError(f"Storyboard has {len(scenes)} scenes; the limit is {MAX_SCENES}.")
    total = sum(scene["duration"] for scene in scenes)
    if total > MAX_TOTAL_SECONDS:
        raise StoryboardError(
            f"Storyboard is {total:.0f}s long; the limit is {MAX_TOTAL_SECONDS:.0f}s."
        )
    for index, scene in enumerate(scenes, start=1):
        if not scene["heading"]:
            raise StoryboardError(f"Scene {index} is missing a heading.")
        if not scene["narration"] and not scene["visual"]:
            raise StoryboardError(f"Scene {index} needs narration or a visual description.")
    return storyboard


def total_duration(storyboard: dict[str, Any]) -> float:
    scenes = storyboard.get("scenes") or []
    return round(sum(float(scene.get("duration") or 0) for scene in scenes), 1)
