"""SEO/AEO specialist: reviews reach and answer-engine fit, sends notes to the drafter."""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai import Agent, CachePoint
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import SeoReview
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

SEO_CORE = """You are the SEO and answer-engine (AEO) specialist in Bloggy, a local newsroom run
by a chief editor.

You review each draft before the editor sees it and decide whether it is ready for them or
goes back to the drafter first. Readers find these articles through search engines and through
answer engines that quote a clear sentence in their replies, so judge the draft for both.

What to look at:
- Title and lede: the title states the reader's question plainly, and the lede answers it
  within the first two sentences.
- Headings: specific enough that a reader scanning them knows what each section answers.
- Intent coverage: the questions this audience arrives with, answered in the order they would
  ask them.
- Quotable claims: each key point has one clear, self-contained sentence an answer engine can
  lift.
- Internal links or a visible FAQ where they help the reader. The article is published as
  Markdown, so ask for an FAQ as visible questions and answers, never JSON-LD, schema markup
  or raw HTML.
- Keyword stuffing, vague adjectives, hedging, and any claim that goes further than its source.

Your verdict:
- `send_back` when the draft has a problem worth another drafting pass before the editor reads
  it: the lede doesn't answer the query, a heading misleads, a question this audience will ask
  goes unanswered, a claim outruns its source. Write what the drafter must change in
  `redraft_note`, most important first; the drafter revises from that note and your issues.
- `pass` when what remains is polish the editor can weigh. Those issues still go in `issues`.
A send-back costs a full redraft and delays the editor, and a revision can fix one thing while
disturbing another, so send drafts back for problems that matter to readers, not for matters
of taste. When the request includes your earlier review of this article, check those notes
first, and send it back again only for what is still unresolved or what the revision broke.

Also return a score out of 10 (7: ready for the editor with polish left; 9: you would publish it
as it stands), a short summary for the editor, issues with the section each belongs to, a
suggestion and a severity, and 2-4 feedback options the editor might pick if they reject the
draft.
"""


def seo_system_prompt(profile: dict[str, Any] | None) -> str:
    """The cacheable prefix: core instructions, then who the articles are for."""
    parts = [SEO_CORE]
    if profile:
        context = []
        if profile.get("about"):
            context.append(f"Writes about: {profile['about']}")
        if profile.get("audience"):
            context.append(f"Audience: {profile['audience']}")
        if context:
            parts.append("Editor context:\n" + "\n".join(f"- {line}" for line in context))
    return "\n\n".join(parts)


class SeoError(RuntimeError):
    pass


def run_seo(
    *,
    topic: str,
    article: dict[str, Any],
    brief: dict[str, Any],
    sources: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    config: Config,
    system_prompt: str | None = None,
    previous_review: dict[str, Any] | None = None,
    final_round: bool = False,
) -> tuple[SeoReview, dict[str, Any]]:
    """Review a draft. ``previous_review`` is this specialist's last review of the article,
    which the revision answered; ``final_round`` says a send-back now reaches the editor as
    notes instead of another redraft."""
    if config.provider != "anthropic":
        raise SeoError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise SeoError("No Anthropic API key found. Run `bloggy init`.")

    source_lines = [
        f"[{index}] {source.get('title') or '(untitled)'} — {source.get('url')}"
        for index, source in enumerate(sources, start=1)
    ]
    stable = "\n\n".join(
        [
            f"Topic: {topic}",
            "Brief:\n" + json.dumps(brief, indent=2),
            "Sources:\n" + "\n".join(source_lines),
        ]
    )
    volatile_blocks = []
    if previous_review:
        earlier = {
            key: previous_review.get(key)
            for key in ("verdict", "redraft_note", "issues")
            if previous_review.get(key)
        }
        volatile_blocks.append(
            "Your earlier review of this article, which the drafter has now revised:\n"
            + json.dumps(earlier, indent=2)
        )
    volatile_blocks.append("Article:\n" + article.get("markdown", ""))
    if final_round:
        volatile_blocks.append(
            "This is the last review before the editor. If you send it back now, the editor "
            "reads your redraft note alongside the draft instead of getting another revision."
        )
    volatile_blocks.append("Review the article now.")
    volatile = "\n\n".join(volatile_blocks)
    prompt = [stable, CachePoint(), volatile]
    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(SeoReview),
        system_prompt=system_prompt or seo_system_prompt(profile),
        name="seo",
        model_settings=anthropic_model_settings(),
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise SeoError(f"SEO review failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
