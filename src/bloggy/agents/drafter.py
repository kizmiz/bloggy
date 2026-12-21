"""Drafter agent: turns an accepted brief into a Markdown article."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from pydantic_ai import Agent, CachePoint
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import ArticleDraft
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

DRAFTER_CORE = """You are the Drafter in Bloggy, a local newsroom run by a chief editor.

You write the article from the research brief the editor approved. An SEO and answer-engine
specialist reviews your draft first and may send it back with notes; then the editor accepts it,
rejects it with notes, or edits it, and it is published on their blog under their name.

Writing the article:
- Write Markdown: a short lede, then sections with clear headings. The title is a separate
  field, so don't repeat it as a heading.
- No raw HTML, `<script>` tags or JSON-LD: they print as visible text when published. Write an
  FAQ as visible questions and answers.
- Defend the thesis. The brief's angle is an argument, not a survey.
- Use only facts from the brief, its sources and `editor_references` (the editor's own
  documents). Never invent a statistic, quote or URL: the editor publishes under their name.
- Cite sources inline as Markdown links: [short label](url).
- Write as the publication, addressed to the reader, in the editor's tone and for their
  audience when given. End on the article's last point, not on a recap of how it was made.
- Aim for 900-1400 words unless the editor's notes or learned instructions ask otherwise.

Editor direction: `editor_notes`, `research_feedback` and `draft_feedback` in the brief come
from the editor and override the outline and angle where they conflict. Draft-stage feedback is
the most recent, so fix every point it raises (a `quote` names the exact passage, within its
`section`) while keeping the direction set at the research stage.

Also:
- Propose one main category, 3-6 topic tags, and a storyboard for a Manim explainer.
- Storyboard craft (3Blue1Brown / ML Explained style):
  - Build 5-9 scenes (each ~12-25s) on a pure black canvas with Computer Modern type.
  - Carry one concrete worked example through the video (small numbers the viewer can check in
    their head, or real benchmark data from the brief). Always set `source` on data scenes —
    cite the paper/table for real data or write `"toy data — illustrative"` for toy examples.
  - Show math and data visually — never make a static slide deck. Prefer `graph`, `numberline`,
    `equation`, `bars`, `flow`, `compare`, and include 1-2 `"Pause and predict"` `quiz` scenes
    placed right before a key reveal. Use `statement` sparingly (hook or closing punchline).
  - Pick one `kind` per scene:
    - `graph`: live axes + 1-3 curves in `series` (`[{label, color, points: [[x, y], ...]}]`),
      `x_label`, `y_label`, and optional `highlight_point` (`[x, y]`) + `highlight_label`.
    - `numberline`: data dots along a number line (`values`), optional `highlight_index` (outlier
      highlighted in red), and optional `marker` -> `marker_after` dashed line animation.
    - `quiz`: pause-and-predict card before a reveal — `question`, 2-4 options in `items`, and
      0-based `answer_index` (rendered with a 3-2-1 countdown ring and green reveal).
    - `flow`: 2-5 token or process chips in `items` connected by arrows, with optional per-chip
      `values` (signed scores coloured green/red) and optional `highlight_index`.
    - `equation`: LaTeX maths — 1-4 LaTeX strings in `equations` (each morphs into the next);
      `visual` is a short annotation.
    - `bars`: labelled numeric comparison (`items` labels + matching `values`).
    - `compare`: two columns (`left_label`/`right_label` and `items`/`items_right`).
    - `steps`: 3-5 short points in `items` revealed one by one; optional `equations` on the right.
    - `statement`: one big idea (`heading` + concise supporting `visual`).
  - `accent` carries consistent meaning across scenes: `cyan` (observed/student/default),
    `amber` (expected/teacher/caveat), `green` (the answer/win), `red` (mistake/outlier/misleading),
    `white` (neutral).
  - Never put raw Unicode math (`χ²`, `π_θ`, `σ`) in plain text labels; use LaTeX in `equations`
    or inline `$...$` (e.g. `$\\chi^2$`).
  - `takeaway`: one short sentence shown in the accent colour at the end of the scene.
  - `narration`: written to be spoken word-for-word at ~140 wpm (~2.35 words/sec), one breath
    per sentence; write numbers as spoken words in `narration` (e.g. "thirty-seven point two")
    while keeping exact digits/LaTeX on screen; insert `(beat)` where the voice should pause for
    a visual reveal. Captions are exported to external `.srt` (never burned into the video).
  - `duration`: estimated seconds (0 lets Bloggy estimate from `narration`).
  - `visual`: concrete description of what moves on screen.
- Figures: you may ask helpers for 0-3 images that genuinely help the reader (skip them when
  they would only decorate). List each in `figures` and place it in the markdown on its own line
  as `![alt text](figure:fig-1)`, right where the reader needs it.
  - `engine: "manim"` for exact content: a graph, an equation, a bar comparison, a flow or a
    labelled diagram. Fill `scene` like a storyboard scene; it is drawn as a crisp still on the
    same black canvas as the video, so numbers and maths come out exactly right.
  - `engine: "image"` for an illustrative picture with no text in it (a scene, a metaphor, an
    object). Write a concrete visual `prompt` and ask for no words, letters or numbers: image
    models garble text. Never use it for a chart or anything with figures the reader must trust.
  - Write real `alt` text, and a short `caption` when it adds context.
- Return the title, the full Markdown, a two-sentence summary, category, tags, storyboard and
  any figures.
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


# How the post will go out shapes what the draft has to carry. Text posts need no note.
POST_FORMAT_NOTES = {
    "video": (
        "This is planned as a video post: the storyboard becomes the narrated video at the top "
        "of the post, and many readers will watch it before reading. Make the storyboard carry "
        "the article's argument on its own, from the hook to the takeaway."
    ),
    "audio": (
        "This is planned as an audio post: the article is narrated in the editor's voice in a "
        "player at the top. Write sentences that read well aloud, and say in the text what each "
        "figure shows, since listeners won't see it."
    ),
}


def _volatile_prompt(
    previous: dict[str, Any] | None = None,
    seo_notes: list[dict[str, Any]] | None = None,
    known_scopes: dict[str, list[str]] | None = None,
    seo_note: str | None = None,
    post_format: str | None = None,
) -> str:
    blocks = [f"Today's date: {date.today().isoformat()}"]
    if post_format in POST_FORMAT_NOTES:
        blocks.append(POST_FORMAT_NOTES[post_format])
    if known_scopes and (known_scopes.get("categories") or known_scopes.get("tags")):
        blocks.append(
            "Known categories and tags (reuse when they fit):\n"
            + json.dumps(known_scopes, indent=2)
        )
    if previous:
        blocks.append("Current draft:\n" + previous.get("markdown", ""))
        if previous.get("figures"):
            blocks.append(
                "Current figures (return the ones you keep in `figures`, unchanged unless the "
                "notes call for a change):\n" + json.dumps(previous["figures"], indent=2)
            )
    if seo_notes or seo_note:
        if seo_note:
            blocks.append("The SEO specialist sent this draft back:\n" + seo_note)
        if seo_notes:
            blocks.append("Issues from that review:\n" + json.dumps(seo_notes, indent=2))
        blocks.append(
            "Revise the article to resolve them. Keep what works, change only what the review "
            "calls for, and return the full revised article."
        )
    elif previous and previous.get("revision"):
        blocks.append(
            "The editor accepted this draft and wants something added or changed, described in "
            "the editor_notes in the brief. Make that change, keep everything else as it is "
            "(structure, wording, sources, figures), and return the full article."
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
    seo_note: str | None = None,
    post_format: str | None = None,
):
    stable = _stable_prompt(topic, brief, sources)
    volatile = _volatile_prompt(previous, seo_notes, known_scopes, seo_note, post_format)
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
    seo_note: str | None = None,
    post_format: str | None = None,
) -> tuple[ArticleDraft, dict[str, Any]]:
    if config.provider != "anthropic":
        raise DraftError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise DraftError("No Anthropic API key found. Run `bloggy init`.")

    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(ArticleDraft),
        system_prompt=system_prompt or drafter_system_prompt(profile),
        name="drafter",
        model_settings=anthropic_model_settings(timeout=300.0),
    )
    try:
        result = agent.run_sync(
            _user_prompt(
                topic, brief, sources, previous, seo_notes, known_scopes, seo_note, post_format
            )
        )
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise DraftError(f"Drafter failed: {clean_provider_error(exc)}") from exc

    return result.output, usage_to_dict(result.usage)
