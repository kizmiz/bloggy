"""Prompt refiner: turns editor decisions into small, versioned instruction changes."""

from __future__ import annotations

import json
from typing import Any

from anthropic import AsyncAnthropic
from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import RefinementProposal
from bloggy.agents.settings import anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

REFINER_CORE = """You are the prompt refiner in Bloggy, a local newsroom.

You see the editor's recent decisions (accepts, rejects, reasons, comments) and the small
instruction fragments the agents currently use. Propose the smallest set of fragment changes that
would have prevented the rejections or reinforced the approvals.

Rules:
- Prefer revising an existing fragment over adding a new one.
- Each fragment is one idea, written as an instruction to an agent (researcher, drafter or seo).
- Scope a lesson to global, category or tag when the evidence supports it; default to global.
- Researcher fragments must always be global; category/tag scope only helps drafter and seo.
- Cite the feedback ids that justify each operation in the rationale.
- Source decisions (target_type "source", with url/domain/title/note) show which kinds of
  sources the editor trusts or rejects. Generalise them into a global researcher fragment by
  source type or domain class; never list individual URLs.
- Retire a fragment only when the feedback clearly contradicts it.
- If the feedback does not justify a change, return no operations.
- The commit message is one short line describing what changed.
"""


class RefinerError(RuntimeError):
    pass


def run_refiner(
    *,
    feedback: list[dict[str, Any]],
    fragments: list[dict[str, Any]],
    profile: dict[str, Any] | None,
    config: Config,
    known_scopes: dict[str, Any] | None = None,
) -> tuple[RefinementProposal, dict[str, Any]]:
    if config.provider != "anthropic":
        raise RefinerError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise RefinerError("No Anthropic API key found. Run `bloggy init`.")

    blocks = [
        "Recent decisions:\n" + json.dumps(feedback, indent=2),
        "Current fragments:\n" + json.dumps(fragments, indent=2),
    ]
    if known_scopes:
        blocks.append("Known categories and tags:\n" + json.dumps(known_scopes, indent=2))
    blocks.append("Propose the fragment changes now.")
    prompt = "\n\n".join(blocks)
    client = AsyncAnthropic(api_key=key, max_retries=0)
    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(anthropic_client=client)),
        output_type=RefinementProposal,
        system_prompt=REFINER_CORE,
        name="refiner",
        model_settings=anthropic_model_settings(timeout=60.0),
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise RefinerError(f"Prompt refiner failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
