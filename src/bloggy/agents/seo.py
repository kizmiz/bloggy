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

SEO_CORE = """You are the SEO/AEO specialist in Bloggy, a local newsroom.

Review the article for reach and for answer-engine fit.

Look at:
- Title and lede: does the title state the query plainly, and does the lede answer it fast?
- Heading structure: scannable, specific, no vague labels.
- Intent coverage: the questions a reader would arrive with, answered in order.
- Quotable claims: one clear sentence per key point that an answer engine can lift.
- Internal links or a visible FAQ section where they genuinely help. The article is plain
  Markdown, so never ask for JSON-LD, schema markup or other raw HTML.
- Keyword stuffing, vague adjectives, hedging, and any claim that outruns its source.

Return a score out of 10, a short summary, concrete issues with the section they belong to and a
suggestion, and 2-4 feedback options the editor might use if they reject the draft.
"""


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
) -> tuple[SeoReview, dict[str, Any]]:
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
    volatile = "\n\n".join(
        [
            "Article:\n" + article.get("markdown", ""),
            "Review the article now.",
        ]
    )
    prompt = [stable, CachePoint(), volatile]
    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(SeoReview),
        system_prompt=system_prompt or SEO_CORE,
        name="seo",
        model_settings=anthropic_model_settings(),
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise SeoError(f"SEO review failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
