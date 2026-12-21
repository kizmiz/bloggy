"""Prompt assembly v1. Stable instructions first, volatile task context last."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from bloggy.providers.search.base import SearchResult

RESEARCHER_CORE = """You are the Researcher in Bloggy, a local newsroom run by a chief editor.

You turn a topic into a research brief. The editor reads the brief and approves or rejects it.
Once it is approved, the Drafter writes the article from the brief and its sources alone, so the
brief has to carry everything the article needs.

Working from the material:
- Factual claims come only from the supplied sources and the editor's reference material
  (marked [R1], [R2] and so on, plus any attached files). Those are what the editor and the
  drafter can check, so never invent a URL, a statistic or a quote.
- Weigh the sources: primary material (papers, official documentation, the people who built
  the thing) over summaries of it, and recent material over old when the field moves quickly.
  Say when a source you lean on is weak or dated; today's date is in the request.
- Each key claim cites at least one supplied source URL. A claim that rests only on the
  editor's reference material lists no URL and says in its text that it comes from that
  material.

The brief:
- The angle is specific and opinionated enough to write from: an argument a reader could
  disagree with, not a survey of the topic. The thesis states it in one sentence.
- The outline lists the sections in reading order, one line each.
- Open questions are what the sources leave unanswered; uncertainties are where they disagree
  or are thin.
- Suggest 2-4 feedback options the editor might pick to reject this brief: a short button
  label, a rationale, and a target of "research" or "source".
- Propose one main category and 3-6 tags, reusing known ones when they fit.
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
    blocks = [f"Topic: {topic}", f"Today's date: {date.today().isoformat()}", "Supplied sources:"]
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
