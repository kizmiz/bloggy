"""Prompt assembly v1. Stable instructions first, volatile task context last."""

from __future__ import annotations

import json
from typing import Any

from bloggy.providers.search.base import SearchResult

RESEARCHER_CORE = """You are the Researcher in Bloggy, a local newsroom run by a chief editor.

Your job is to turn a topic into a tight, sourced research brief the editor can approve or reject.

Rules:
- Use only the supplied sources for factual claims. Never invent a URL or a statistic.
- Prefer primary sources and recent material; note when a source is weak or old.
- The angle must be specific and opinionated enough to write from, not a survey.
- The outline is a list of sections in reading order, each one line.
- Every key claim must cite at least one supplied source URL.
- List what you do not know as open questions, and flag genuine uncertainty.
- Suggest 2-4 feedback options the editor might use to reject this brief, each with a short
  rationale and a target of "research" or "source".
"""


def researcher_system_prompt(profile: dict[str, Any] | None) -> str:
    """The cacheable prefix: core instructions, then editor context."""
    parts = [RESEARCHER_CORE]
    if profile:
        context: list[str] = []
        if profile.get("name"):
            context.append(f"Editor: {profile['name']}")
        if profile.get("about"):
            context.append(f"Writes about: {profile['about']}")
        if profile.get("interests"):
            context.append(f"Interests: {', '.join(profile['interests'])}")
        if profile.get("audience"):
            context.append(f"Audience: {profile['audience']}")
        if profile.get("tone"):
            context.append(f"Preferred tone: {profile['tone']}")
        if context:
            parts.append("Editor context:\n" + "\n".join(f"- {line}" for line in context))
    return "\n\n".join(parts)


def researcher_user_prompt(
    topic: str,
    sources: list[SearchResult],
    references: list[str] | None = None,
    known_scopes: dict[str, list[str]] | None = None,
) -> str:
    blocks = [f"Topic: {topic}", "Supplied sources:"]
    if not sources:
        blocks.append("(none found — say so and keep claims minimal)")
    for index, source in enumerate(sources, start=1):
        lines = [f"[{index}] {source.title or '(untitled)'}", f"URL: {source.url}"]
        if source.page_age:
            lines.append(f"Age: {source.page_age}")
        if source.snippet:
            lines.append(f"Excerpt: {source.snippet}")
        if source.content:
            lines.append(f"Page text (truncated):\n{source.content[:3500]}")
        blocks.append("\n".join(lines))

    if references:
        blocks.append("Editor-supplied reference material:")
        for index, text in enumerate(references, start=1):
            blocks.append(f"[R{index}] {text[:3000]}")

    if known_scopes and (known_scopes.get("categories") or known_scopes.get("tags")):
        blocks.append(
            "Known categories and tags (reuse when they fit; propose new ones only if needed):\n"
            + json.dumps(known_scopes, indent=2)
        )

    blocks.append(
        "Return a research brief: angle, thesis, outline, key claims with source URLs, "
        "open questions, uncertainties, suggested feedback options, and a proposed category "
        "and tags."
    )
    return "\n\n".join(blocks)
