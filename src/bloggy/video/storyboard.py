"""Storyboard validation, normalization, and SRT export for explainer videos.

The Drafter returns a storyboard as structured data. This module gives every
scene a stable id and an estimated duration, enforces the limits the renderer
relies on, and generates separate ``.srt`` subtitles (never burned into video).
"""

from __future__ import annotations

import math
import re
import uuid
from typing import Any

MAX_SCENES = 40
MAX_TOTAL_SECONDS = 3600.0
MIN_SCENE_SECONDS = 3.0
MAX_SCENE_SECONDS = 180.0
TITLE_DURATION_SECONDS = 3.0
SCENE_TAIL_PAD_SECONDS = 0.65
WORDS_PER_SECOND = 2.35  # ~140 spoken words per minute
SCENE_KINDS = {
    "statement",
    "equation",
    "steps",
    "compare",
    "bars",
    "graph",
    "numberline",
    "quiz",
    "flow",
}
ACCENTS = {"cyan", "amber", "green", "red", "white"}
SERIES_DEFAULT_COLORS = ("cyan", "amber", "green", "red")
MANIM_CREDIT = (
    "Animated with Manim Community, the open-source maths animation library "
    "that grew out of 3Blue1Brown's Manim: https://github.com/ManimCommunity/manim"
)
_BEAT_RE = re.compile(r"\(\s*beat\s*\)", re.IGNORECASE)


class StoryboardError(ValueError):
    pass


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _finite_float(value: Any, *, digits: int = 3) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _optional_index(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        idx = int(value)
    except (TypeError, ValueError):
        return None
    return idx if idx >= 0 else None


def _normalize_series(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw[:4]):
        if not isinstance(entry, dict):
            continue
        raw_points = entry.get("points")
        if not isinstance(raw_points, list):
            continue
        points: list[list[float]] = []
        for pair in raw_points[:60]:
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            x = _finite_float(pair[0], digits=4)
            y = _finite_float(pair[1], digits=4)
            if x is None or y is None:
                continue
            points.append([x, y])
        if len(points) < 2:
            continue
        color = _text(entry.get("color")) or _text(entry.get("accent"))
        if color not in ACCENTS:
            color = SERIES_DEFAULT_COLORS[idx % len(SERIES_DEFAULT_COLORS)]
        result.append(
            {
                "label": _text(entry.get("label")),
                "color": color,
                "points": points,
            }
        )
    return result


def _normalize_point(raw: Any) -> list[float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return None
    x = _finite_float(raw[0], digits=4)
    y = _finite_float(raw[1], digits=4)
    if x is None or y is None:
        return None
    return [x, y]


def clean_narration_for_tts(narration: str) -> str:
    """Strip stage markers like (beat) before sending scene narration to TTS."""
    cleaned = _BEAT_RE.sub(" ... ", narration or "")
    return " ".join(cleaned.split()).strip()


def estimate_duration(narration: str, visual: str = "") -> float:
    cleaned = _BEAT_RE.sub("", narration or "")
    beats = len(_BEAT_RE.findall(narration or ""))
    words = len(cleaned.split()) + len(visual.split()) // 4
    seconds = (words / WORDS_PER_SECOND if words else MIN_SCENE_SECONDS) + beats * 0.8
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
        raw_items = item.get("items")
        items = (
            [_text(entry) for entry in raw_items if _text(entry)]
            if isinstance(raw_items, list)
            else []
        )[:8]
        raw_items_right = item.get("items_right")
        items_right = (
            [_text(entry) for entry in raw_items_right if _text(entry)]
            if isinstance(raw_items_right, list)
            else []
        )[:8]
        raw_values = item.get("values")
        values: list[float] = []
        if isinstance(raw_values, list):
            for value in raw_values[:16]:
                number = _finite_float(value)
                if number is not None:
                    values.append(number)
        series = _normalize_series(item.get("series"))
        highlight_point = _normalize_point(item.get("highlight_point"))
        highlight_label = _text(item.get("highlight_label"))
        marker = _finite_float(item.get("marker"))
        marker_after = _finite_float(item.get("marker_after"))
        highlight_index = _optional_index(item.get("highlight_index"))
        question = _text(item.get("question"))
        answer_index = _optional_index(item.get("answer_index"))
        audio_start_s = _finite_float(item.get("audio_start_s"))
        audio_duration_s = _finite_float(item.get("audio_duration_s"))

        kind = _text(item.get("kind"))
        if kind not in SCENE_KINDS:
            if series:
                kind = "graph"
            elif question and items:
                kind = "quiz"
            elif equations:
                kind = "equation"
            elif values and not items:
                kind = "numberline"
            elif items:
                kind = "steps"
            else:
                kind = "statement"
        accent = _text(item.get("accent"))
        if accent not in ACCENTS:
            accent = "cyan"
        try:
            duration = float(item.get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if duration <= 0:
            duration = estimate_duration(narration, visual)
            if kind == "quiz":
                duration = max(duration, 10.0)
        duration = round(max(MIN_SCENE_SECONDS, min(MAX_SCENE_SECONDS, duration)), 3)
        scene_dict: dict[str, Any] = {
            "id": scene_id,
            "heading": heading,
            "narration": narration,
            "visual": visual,
            "equations": equations,
            "duration": duration,
            "kind": kind,
            "items": items,
            "items_right": items_right,
            "values": values,
            "left_label": _text(item.get("left_label")),
            "right_label": _text(item.get("right_label")),
            "takeaway": _text(item.get("takeaway")),
            "accent": accent,
            "source": _text(item.get("source")),
            "x_label": _text(item.get("x_label")),
            "y_label": _text(item.get("y_label")),
            "series": series,
            "highlight_point": highlight_point,
            "highlight_label": highlight_label,
            "marker": marker,
            "marker_after": marker_after,
            "highlight_index": highlight_index,
            "question": question,
            "answer_index": answer_index,
        }
        if audio_start_s is not None and audio_start_s >= 0:
            scene_dict["audio_start_s"] = audio_start_s
        if audio_duration_s is not None and audio_duration_s > 0:
            scene_dict["audio_duration_s"] = audio_duration_s
        scenes.append(scene_dict)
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
        kind = scene["kind"]
        if kind == "equation" and not scene["equations"]:
            raise StoryboardError(f"Scene {index} is an equation scene but has no equations.")
        if kind == "steps" and not scene["items"]:
            raise StoryboardError(f"Scene {index} is a steps scene but has no items.")
        if kind == "compare" and not (scene["items"] or scene["items_right"]):
            raise StoryboardError(f"Scene {index} is a compare scene but has no columns.")
        if kind == "bars" and (not scene["items"] or not scene["values"]):
            raise StoryboardError(f"Scene {index} is a bars scene but lacks labels or values.")
        if kind == "graph" and not scene["series"]:
            raise StoryboardError(
                f"Scene {index} is a graph scene but has no series with at least 2 points."
            )
        if kind == "numberline" and len(scene["values"]) < 2:
            raise StoryboardError(
                f"Scene {index} is a numberline scene but needs at least 2 values."
            )
        if kind == "quiz":
            if not scene["question"] or len(scene["items"]) < 2:
                raise StoryboardError(
                    f"Scene {index} is a quiz scene but needs a question and at least 2 options."
                )
            answer_index = scene.get("answer_index")
            if answer_index is not None and answer_index >= len(scene["items"]):
                raise StoryboardError(
                    f"Scene {index} has answer_index {answer_index} out of range for its options."
                )
        if kind == "flow" and len(scene["items"]) < 2:
            raise StoryboardError(
                f"Scene {index} is a flow scene but needs at least 2 items."
            )
    return storyboard


def total_duration(storyboard: dict[str, Any]) -> float:
    scenes = storyboard.get("scenes") or []
    return round(sum(float(scene.get("duration") or 0) for scene in scenes), 1)


def _srt_timestamp(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _split_subtitle_cues(text: str, max_words: int = 14) -> list[str]:
    cleaned = _BEAT_RE.sub(" ", text or "")
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return []
    # Split on sentence boundaries first, then wrap long sentences into readable cues.
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+", cleaned)
        if part.strip()
    ]
    cues: list[str] = []
    for sentence in sentences:
        words = sentence.split()
        if len(words) <= max_words:
            cues.append(sentence)
            continue
        for start in range(0, len(words), max_words):
            chunk = " ".join(words[start : start + max_words])
            if chunk:
                cues.append(chunk)
    return cues


def render_srt(
    storyboard: dict[str, Any], *, title_duration: float = TITLE_DURATION_SECONDS
) -> str:
    """Render an external ``.srt`` subtitle track from storyboard scene narrations.

    Uses exact synced ``audio_start_s`` / ``audio_duration_s`` timestamps when available so
    captions stay locked to both audio and video. Captions are never burned into the MP4.
    """
    normalized = normalize_storyboard(storyboard)
    scenes = normalized["scenes"]
    if not scenes:
        return ""
    cursor = title_duration if normalized.get("title") else 0.0
    blocks: list[str] = []
    cue_num = 1
    for scene in scenes:
        duration = float(scene.get("duration") or MIN_SCENE_SECONDS)
        cues = _split_subtitle_cues(scene.get("narration") or "")
        if not cues:
            cursor += duration
            continue
        weights = [max(1, len(cue.split())) for cue in cues]
        total_weight = sum(weights)
        synced_start = scene.get("audio_start_s")
        synced_dur = scene.get("audio_duration_s")
        scene_start = float(synced_start) if synced_start is not None else cursor
        if synced_dur is not None and float(synced_dur) > 0:
            scene_end = scene_start + float(synced_dur)
        else:
            scene_end = scene_start + max(0.5, duration - 0.45)
        span = max(0.5, scene_end - scene_start)
        offset = scene_start
        for idx, (cue, weight) in enumerate(zip(cues, weights, strict=True)):
            cue_len = span * (weight / total_weight)
            end = scene_end if idx == len(cues) - 1 else min(scene_end, offset + cue_len)
            blocks.append(
                f"{cue_num}\n"
                f"{_srt_timestamp(offset)} --> {_srt_timestamp(end)}\n"
                f"{cue}"
            )
            cue_num += 1
            offset = end
        cursor = max(cursor + duration, scene_end)
    return ("\n\n".join(blocks) + "\n") if blocks else ""
