"""Researcher agent: turns sources into a structured research brief."""

from __future__ import annotations

from typing import Any

from pydantic_ai import Agent, BinaryContent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import ResearchBrief
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.prompts import researcher_system_prompt, researcher_user_prompt
from bloggy.core.secrets import get_key
from bloggy.providers.search.base import SearchResult


class ResearchError(RuntimeError):
    pass


def run_researcher(
    *,
    topic: str,
    sources: list[SearchResult],
    references: list[str],
    profile: dict[str, Any] | None,
    config: Config,
    system_prompt: str | None = None,
    reference_files: list[dict[str, Any]] | None = None,
    known_scopes: dict[str, list[str]] | None = None,
) -> tuple[ResearchBrief, dict[str, Any]]:
    if config.provider != "anthropic":
        raise ResearchError(
            f"Provider {config.provider!r} is not wired yet. Use 'anthropic' for now."
        )
    key = get_key("anthropic")
    if not key:
        raise ResearchError(
            "No Anthropic API key found. Run `bloggy init` or set ANTHROPIC_API_KEY."
        )

    system_prompt = system_prompt or researcher_system_prompt(profile)
    user_prompt: Any = researcher_user_prompt(topic, sources, references, known_scopes)
    if reference_files:
        attachments = [
            BinaryContent(data=item["data"], media_type=item["media_type"])
            for item in reference_files
        ]
        user_prompt = [user_prompt, *attachments]
    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(ResearchBrief),
        system_prompt=system_prompt,
        name="researcher",
        model_settings=anthropic_model_settings(),
    )
    try:
        result = agent.run_sync(user_prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise ResearchError(f"Researcher failed: {clean_provider_error(exc)}") from exc

    return result.output, usage_to_dict(result.usage)
