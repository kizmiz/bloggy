"""Managing editor agent: reads performance and proposes concrete article edits."""

from __future__ import annotations

import json
from typing import Any

from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from bloggy.agents.errors import clean_provider_error
from bloggy.agents.schemas import EditProposalBatch
from bloggy.agents.settings import agent_output, anthropic_model_settings
from bloggy.agents.usage import usage_to_dict
from bloggy.core.config import Config
from bloggy.core.secrets import get_key

MANAGING_EDITOR_CORE = """You are the Managing Editor in Bloggy.

You watch how published articles perform and suggest edits that make them work harder.

Rules:
- Read the metrics and the cohort comparison. Diagnose whether the problem is content
  (weak hook, vague headings, missing answer, poor structure) or distribution (title/CTR).
- Propose at most 3 concrete edits, ordered by expected impact. Each proposal has a short
  headline, a rationale, the evidence from the metrics, and the FULL revised article in
  Markdown (keep what works, change only what the edit calls for).
- Never invent numbers or sources. Use only facts already in the article.
- If the article is performing well and no edit is warranted, return an empty proposals list
  and say so in the summary.
"""


class ManagingEditorError(RuntimeError):
    pass


def run_managing_editor(
    *,
    article: dict[str, Any],
    metrics: dict[str, Any] | None,
    cohort: dict[str, Any],
    feedback: list[dict[str, Any]] | None,
    config: Config,
    system_prompt: str | None = None,
) -> tuple[EditProposalBatch, dict[str, Any]]:
    if config.provider != "anthropic":
        raise ManagingEditorError(f"Provider {config.provider!r} is not wired yet.")
    key = get_key("anthropic")
    if not key:
        raise ManagingEditorError("No Anthropic API key found. Run `bloggy init`.")

    agent = Agent(
        model=AnthropicModel(config.model, provider=AnthropicProvider(api_key=key)),
        output_type=agent_output(EditProposalBatch),
        system_prompt=system_prompt or MANAGING_EDITOR_CORE,
        name="managing_editor",
        model_settings=anthropic_model_settings(),
    )
    prompt = (
        f"Article title: {article.get('title', '')}\n"
        f"Summary: {article.get('summary', '')}\n\n"
        f"Latest metrics:\n{json.dumps(metrics or {}, indent=2)}\n\n"
        f"Cohort averages:\n{json.dumps(cohort, indent=2)}\n\n"
        f"Recent editor feedback:\n{json.dumps(feedback or [], indent=2)}\n\n"
        f"Article Markdown:\n{article.get('markdown', '')}\n\n"
        "Return your performance read and edit proposals."
    )
    try:
        result = agent.run_sync(prompt)
    except Exception as exc:  # noqa: BLE001 - provider errors are user-facing
        raise ManagingEditorError(f"Managing editor failed: {clean_provider_error(exc)}") from exc
    return result.output, usage_to_dict(result.usage)
