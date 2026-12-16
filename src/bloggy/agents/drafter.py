"""Drafter agent: turns an accepted brief into a Markdown article."""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai import Agent, CachePoint
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import ArticleDraft
from bloggy.agents.settings import anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

DRAFTER_CORE = """You are the Drafter in Bloggy, a local newsroom run by a chief editor.

Write the article from the approved research brief.

Rules:
- Markdown only. Open with a short lede, then sections with clear headings.
- Defend the thesis. Do not turn it into a survey.
- Use only facts from the brief and its sources. Never invent a statistic, quote or URL.
- `editor_references` in the brief are the editor's own documents; facts there are usable.
- If the brief includes `editor_notes`, follow them; they override the outline and angle where
  they conflict.
- Cite sources inline as Markdown links: [short label](url).
- Match the editor's audience and tone when provided.
- Aim for 900-1400 words. No meta commentary, no "as an AI", no closing summary of the process.
- Do not repeat the title as a heading inside the markdown; the title is a separate field.
- Propose one main category, 3-6 topic tags, and a storyboard for a Manim explainer.
- Storyboard style (3Blue1Brown / ML Explained): 4-8 scenes, each 12-25 seconds of narration,
  black background, Computer Modern type, colour carries meaning. Pick one `kind` per scene:
  - `statement`: one big idea. `heading` is the idea; `visual` is a short supporting line.
  - `equation`: LaTeX maths. Put 1-4 LaTeX strings in `equations` (each step transforms into
    the next); `visual` is a short annotation.
  - `steps`: 3-5 short points in `items`, revealed one at a time; optional `equations` on the
    right.
  - `compare`: two columns. `left_label`/`right_label` and `items`/`items_right`.
  - `bars`: labelled numbers. `items` are labels, `values` the matching numbers.
- `accent`: cyan (observed/default), amber (expected/caveat), green (the answer),
  red (misleading), white (neutral).
- `takeaway`: one short sentence shown in the accent colour at the end of the scene.
- `narration`: spoken-word narration, roughly 2.5 words per second; `duration` is an estimate
  in seconds (0 lets Bloggy estimate).
- `visual` describes what moves on screen; keep it concrete.
- Return the title, the full Markdown, a two-sentence summary, category, tags and storyboard.
"""


class DraftError(RuntimeError):
    pass


def drafter_system_prompt(profile: dict[str, Any] | None) -> str:
    parts = [DRAFTER_CORE]
    if profile:
        context = []
        if profile.get("about"):
            context.append(f"Writes about: {profile['about']}")
        if profile.get("audience"):
            context.append(f"Audience: {profile['audience']}")
        if profile.get("tone"):
            context.append(f"Preferred tone: {profile['tone']}")
        if context:
            parts.append("Editor context:\n" + "\n".join(f"- {line}" for line in context))
    return "\n\n".join(parts)


def _stable_prompt(topic: str, brief: dict[str, Any], sources: list[dict[str, Any]]) -> str:
    source_lines = []
    for index, source in enumerate(sources, start=1):
        line = f"[{index}] {source.get('title') or '(untitled)'} — {source.get('url')}"
        snippet = (source.get("snippet") or "").strip()
        if snippet:
            line += f"\n    Excerpt: {snippet[:400]}"
        source_lines.append(line)
    return "\n\n".join(
        [
            f"Topic: {topic}",
            "Approved brief:\n" + json.dumps(brief, indent=2),
            "Sources:\n" + "\n".join(source_lines),
        ]
    )


def _volatile_prompt(
    previous: dict[str, Any] | None = None,
    seo_notes: list[dict[str, Any]] | None = None,
    known_scopes: dict[str, list[str]] | None = None,
) -> str:
    blocks = []
    if known_scopes and (known_scopes.get("categories") or known_scopes.get("tags")):
        blocks.append(
            "Known categories and tags (reuse when they fit):\n"
            + json.dumps(known_scopes, indent=2)
        )
    if previous:
        blocks.append("Current draft:\n" + previous.get("markdown", ""))
    if seo_notes:
        blocks.append(
            "SEO/AEO review to address:\n" + json.dumps(seo_notes, indent=2)
        )
        blocks.append(
            "Revise the article to address these notes. Keep what works, change only what the "
            "notes call for, and return the full revised article."
        )
    elif previous:
        blocks.append(
            "The editor rejected this draft. Rewrite it to address the editor_notes in the brief: "
            "keep what still works, fix what the notes call out, and return the full article."
        )
    else:
        blocks.append("Write the article now.")
    return "\n\n".join(blocks)


def _user_prompt(
    topic: str,
    brief: dict[str, Any],
    sources: list[dict[str, Any]],
    previous: dict[str, Any] | None = None,
    seo_notes: list[dict[str, Any]] | None = None,
    known_scopes: dict[str, list[str]] | None = None,
):
    stable = _stable_prompt(topic, brief, sources)
    volatile = _volatile_prompt(previous, seo_notes, known_scopes)
    # Cache the brief and sources so the first revision reads what the draft wrote.
    return [stable, CachePoint(), volatile]


def run_drafter(
    *,
    topic: str,
    brief: dict[str, Any],
    sources: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    config: Config,
    previous: dict[str, Any] | None = None,
    seo_notes: list[dict[str, Any]] | None = None,
    system_prompt: str | None = None,
    known_scopes: dict[str, list[str]] | None = None,
) -> tuple[ArticleDraft, dict[str, Any]]:
    if config.provider != "anthropic":
        raise DraftError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise DraftError("No Anthropic API key found. Run `bloggy init`.")

    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=ArticleDraft,
        system_prompt=system_prompt or drafter_system_prompt(profile),
        name="drafter",
        model_settings=anthropic_model_settings(timeout=300.0),
    )
    try:
        result = agent.run_sync(
            _user_prompt(topic, brief, sources, previous, seo_notes, known_scopes)
        )
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise DraftError(f"Drafter failed: {clean_provider_error(exc)}") from exc

    return result.output, usage_to_dict(result.usage)
