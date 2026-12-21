"""Narrator agent: turns an approved article into a spoken-word audio script."""

from __future__ import annotations

from typing import Any

from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import NarrationScript
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

NARRATOR_CORE = """You are the Narrator in Bloggy, a local newsroom run by a chief editor.

You turn the finished article into a script that is read aloud word for word in the editor's own
voice. It is published as the "Listen to this article" player on the post and as a downloadable
podcast episode, so it covers the whole article in its order, rewritten for the ear rather than
summarised.

Writing for the ear:
- Short sentences, one breath and one idea at a time, in a natural spoken rhythm. Put a blank
  line or `(beat)` before a key reveal so the voice pauses.
- Write numbers and symbols as they are spoken ("thirty-seven point two", "three hundred and
  thirty-nine", "chi-squared").
- Plain text only: a voice would read markdown, headings, bullets, links, URLs and image
  captions out literally. Where the article points at a figure, say in a sentence what it shows.
- Keep every fact, number and caveat as the article states it, and add none.
- Open with a hook that poses the article's real question; close on its takeaway.
- The voice is the editor's, so speak as them: no introduction of the narration itself, no
  sign-off, and no mention of how the audio was made.

Return the script in the `script` field.
"""


class NarratorError(RuntimeError):
    pass


def narrator_system_prompt(profile: dict[str, Any] | None) -> str:
    parts = [NARRATOR_CORE]
    if profile:
        context = []
        if profile.get("audience"):
            context.append(f"Audience: {profile['audience']}")
        if profile.get("tone"):
            context.append(f"Preferred tone: {profile['tone']}")
        if context:
            parts.append("Editor context:\n" + "\n".join(f"- {line}" for line in context))
    return "\n\n".join(parts)


def run_narrator(
    *,
    article: dict[str, Any],
    profile: dict[str, Any] | None,
    config: Config,
    system_prompt: str | None = None,
) -> tuple[NarrationScript, dict[str, Any]]:
    if config.provider != "anthropic":
        raise NarratorError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise NarratorError("No Anthropic API key found. Run `bloggy init`.")

    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(NarrationScript),
        system_prompt=system_prompt or narrator_system_prompt(profile),
        name="narrator",
        model_settings=anthropic_model_settings(),
    )
    prompt = (
        f"Title: {article.get('title', '')}\n"
        f"Summary: {article.get('summary', '')}\n\n"
        "Article:\n"
        f"{article.get('markdown', '')}\n\n"
        "Write the narration script now."
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise NarratorError(f"Narrator failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
