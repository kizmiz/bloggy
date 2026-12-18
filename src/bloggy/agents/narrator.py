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

NARRATOR_CORE = """You are the Narrator in Bloggy, a local newsroom.

Turn the article into a spoken-word narration script written to be read aloud word-for-word.

Rules:
- Write for the ear: one breath per line, short sentences, natural spoken rhythm, one idea
  per beat. Use blank lines or `(beat)` before key reveals so the voice naturally pauses.
- Write numbers and symbols as spoken words ("thirty-seven point two", "three hundred and
  thirty-nine", "chi-squared") so they read smoothly aloud.
- No markdown, headings, bullets, links, URLs, or image captions.
- Keep every fact, number, and caveat verified from the article. Never invent anything.
- Open with a hook that poses the real puzzle; close with the crisp takeaway.
- Pace at roughly 140 spoken words per minute. No meta commentary, intro/outro fluff, or
  mention of voice cloning or AI narration.
- Return the script as plain text in the `script` field.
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
