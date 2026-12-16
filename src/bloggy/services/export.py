"""Article document helpers: block markers, storyboard fence and frontmatter export."""

from __future__ import annotations

import json
import re
from typing import Any

STORYBOARD_FENCE = "bloggy-storyboard"

_BLOCK_MARKER = re.compile(r"<!--\s*/?bloggy:block(?:=[a-f0-9]+)?\s*-->\s*")
_STORYBOARD_FENCE = re.compile(
    r"\n*```" + STORYBOARD_FENCE + r"\s*\n.*?\n```\s*", re.DOTALL
)


def strip_block_markers(markdown: str) -> str:
    """Remove section markers used for block-level feedback."""
    return _BLOCK_MARKER.sub("", markdown).strip() + "\n"


def strip_storyboard_fence(markdown: str) -> str:
    """Remove the fenced storyboard block from display Markdown."""
    return _STORYBOARD_FENCE.sub("\n", markdown)


def storyboard_fence(storyboard: dict[str, Any] | None) -> str:
    """Render the storyboard as a fenced block; empty when there are no scenes."""
    if not storyboard or not storyboard.get("scenes"):
        return ""
    body = json.dumps(storyboard, indent=2, ensure_ascii=False)
    return f"```{STORYBOARD_FENCE}\n{body}\n```"


def embed_storyboard(markdown: str, storyboard: dict[str, Any] | None) -> str:
    """Return Markdown with exactly one storyboard fence at the end."""
    base = strip_storyboard_fence(markdown).rstrip()
    fence = storyboard_fence(storyboard)
    if not fence:
        return base + "\n"
    return f"{base}\n\n{fence}\n"


def display_markdown(markdown: str) -> str:
    """Markdown ready for readers: markers and storyboard fence removed."""
    return strip_block_markers(strip_storyboard_fence(markdown))


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def render_frontmatter(article: dict[str, Any]) -> str:
    """Build a YAML frontmatter block from article fields."""
    reviews = (article.get("seo_review") or {}).get("reviews") or []
    score = next(
        (review.get("score") for review in reversed(reviews) if review.get("score") is not None),
        None,
    )
    lines = ["---", f"title: {_yaml_scalar(article.get('title', ''))}"]
    if article.get("summary"):
        lines.append(f"summary: {_yaml_scalar(article['summary'])}")
    lines.append(f"category: {_yaml_scalar(article.get('category') or '')}")
    tags = article.get("tags") or []
    lines.append(
        "tags: [" + ", ".join(_yaml_scalar(tag) for tag in tags) + "]"
    )
    if score is not None:
        lines.append(f"seo_score: {_yaml_scalar(score)}")
    lines.append("---")
    return "\n".join(lines)


def markdown_to_html(markdown: str) -> str:
    """Convert article Markdown to clean HTML for WordPress publishing."""
    from markdown_it import MarkdownIt

    renderer = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    return renderer.render(markdown)


def render_article_document(article: dict[str, Any]) -> str:
    """Full export: YAML frontmatter plus Markdown with markers stripped."""
    body = strip_block_markers(strip_storyboard_fence(article.get("markdown") or ""))
    storyboard = article.get("storyboard") or {}
    fence = storyboard_fence(storyboard)
    if fence:
        body = f"{body.rstrip()}\n\n{fence}\n"
    return f"{render_frontmatter(article)}\n\n{body}"
