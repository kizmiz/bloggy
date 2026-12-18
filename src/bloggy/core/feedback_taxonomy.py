"""Canonical editorial feedback categories shared across research, drafting, weighting and UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FeedbackCategory:
    key: str
    label: str
    description: str
    stages: tuple[str, ...]
    significance: float
    persistence: float
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "stages": list(self.stages),
            "significance": self.significance,
            "persistence": self.persistence,
        }


FEEDBACK_CATEGORIES: tuple[FeedbackCategory, ...] = (
    FeedbackCategory(
        key="tone_style",
        label="Tone and style",
        description="Voice, formality, pacing, readability, or AI-sounding phrasing.",
        stages=("draft",),
        significance=2.5,
        persistence=0.85,
        aliases=("tone", "style", "tone & style", "voice", "phrasing", "readability"),
    ),
    FeedbackCategory(
        key="incorrect_info",
        label="Incorrect or inaccurate info",
        description="Factual mistake, wrong statistic, misquoted claim, or hallucination.",
        stages=("research", "draft"),
        significance=3.5,
        persistence=0.85,
        aliases=(
            "incorrect",
            "inaccurate",
            "factual",
            "factual error",
            "wrong info",
            "hallucination",
        ),
    ),
    FeedbackCategory(
        key="vagueness",
        label="Too vague or hand-wavy",
        description="Lacks concrete numbers, specifics, examples, or direct answers.",
        stages=("research", "draft"),
        significance=2.5,
        persistence=0.82,
        aliases=("vague", "hand-wavy", "not specific", "too generic", "generic"),
    ),
    FeedbackCategory(
        key="missed_request",
        label="Doesn't capture user's request",
        description="Missed the core question, angle, audience, or scope the editor asked for.",
        stages=("research", "draft"),
        significance=3.5,
        persistence=0.85,
        aliases=(
            "off topic",
            "off-topic",
            "missed prompt",
            "doesn't capture request",
            "does not capture request",
            "missed intent",
        ),
    ),
    FeedbackCategory(
        key="source_unreliable",
        label="Source inaccurate or unreliable",
        description="Weak, biased, vendor-heavy, non-primary, or factually unreliable source.",
        stages=("research", "draft"),
        significance=3.5,
        persistence=0.9,
        aliases=(
            "unreliable source",
            "inaccurate source",
            "bad source",
            "weak source",
            "source not accurate",
            "source unreliable",
            "biased source",
        ),
    ),
    FeedbackCategory(
        key="source_outdated",
        label="Sources are outdated",
        description="Relies on stale material when newer data or releases exist.",
        stages=("research", "draft"),
        significance=2.5,
        persistence=0.82,
        aliases=("outdated", "stale sources", "old sources", "outdated source"),
    ),
    FeedbackCategory(
        key="missing_evidence",
        label="Missing evidence or citations",
        description="Unsupported claims, missing primary sources, or missing benchmarks.",
        stages=("research", "draft"),
        significance=2.5,
        persistence=0.82,
        aliases=("unsupported", "no citations", "missing citations", "needs evidence"),
    ),
    FeedbackCategory(
        key="wrong_angle",
        label="Angle or thesis is off",
        description="Wrong framing, too survey-like, or weak central thesis.",
        stages=("research", "draft"),
        significance=3.0,
        persistence=0.8,
        aliases=("angle", "thesis", "bad angle", "weak thesis", "framing"),
    ),
    FeedbackCategory(
        key="structure_flow",
        label="Structure or flow",
        description="Disorganized sections, slow lede, weak transitions, or poor pacing.",
        stages=("draft",),
        significance=2.5,
        persistence=0.78,
        aliases=("structure", "flow", "pacing", "slow lede", "organization"),
    ),
    FeedbackCategory(
        key="too_verbose",
        label="Too long or repetitive",
        description="Wordy, padded, filler sentences, or repeated arguments.",
        stages=("draft",),
        significance=2.0,
        persistence=0.78,
        aliases=("verbose", "too long", "repetitive", "fluff", "wordy"),
    ),
    FeedbackCategory(
        key="missing_depth",
        label="Needs more depth or examples",
        description="Surface-level coverage; needs technical depth, tradeoffs, or real examples.",
        stages=("research", "draft"),
        significance=2.5,
        persistence=0.8,
        aliases=("shallow", "too shallow", "needs depth", "needs examples", "depth"),
    ),
    FeedbackCategory(
        key="seo_clarity",
        label="Headings, SEO or clarity",
        description="Unclear headings, poor scannability, or weak search/AEO clarity.",
        stages=("draft",),
        significance=2.0,
        persistence=0.75,
        aliases=("seo", "clarity", "headings", "scannability"),
    ),
    FeedbackCategory(
        key="performance",
        label="Performance signal",
        description=(
            "View/click/CTR metrics recorded after publishing; a dense feedback "
            "signal for what actually resonated with readers."
        ),
        stages=("draft",),
        significance=2.0,
        persistence=0.7,
        aliases=("metrics", "views", "traffic", "low traffic", "high traffic"),
    ),
)

CATEGORY_BY_KEY: dict[str, FeedbackCategory] = {
    item.key: item for item in FEEDBACK_CATEGORIES
}

_ALIAS_MAP: dict[str, str] = {}
for _item in FEEDBACK_CATEGORIES:
    _ALIAS_MAP[_item.key.casefold()] = _item.key
    _ALIAS_MAP[_item.label.casefold()] = _item.key
    _ALIAS_MAP[_item.key.replace("_", " ").casefold()] = _item.key
    _ALIAS_MAP[_item.key.replace("_", "-").casefold()] = _item.key
    for _alias in _item.aliases:
        _ALIAS_MAP[_alias.casefold()] = _item.key


def normalize_feedback_categories(raw: list[str] | None) -> list[str]:
    """Validate and normalize category keys or human aliases into canonical keys."""
    if not raw:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for value in raw:
        cleaned = (value or "").strip()
        if not cleaned:
            continue
        key = _ALIAS_MAP.get(cleaned.casefold())
        if key is None:
            valid = ", ".join(item.key for item in FEEDBACK_CATEGORIES)
            raise ValueError(
                f"Unknown feedback category {value!r}. Choose from: {valid}"
            )
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def category_labels(keys: list[str] | None) -> list[str]:
    return [
        CATEGORY_BY_KEY[key].label if key in CATEGORY_BY_KEY else key
        for key in (keys or [])
        if key
    ]


def list_feedback_categories(stage: str | None = None) -> list[dict[str, Any]]:
    stage_key = (stage or "").strip().lower()
    return [
        item.to_dict()
        for item in FEEDBACK_CATEGORIES
        if not stage_key or stage_key in item.stages
    ]
