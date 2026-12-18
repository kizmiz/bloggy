"""Shared model settings for Bloggy agents."""

from __future__ import annotations

from typing import Any

from pydantic_ai import ToolOutput
from pydantic_ai.models.anthropic import AnthropicModelSettings


def agent_output(output_cls: type[Any]) -> ToolOutput[Any]:
    """Structured output as a non-strict tool.

    pydantic-ai marks an output tool `strict` when its schema is under its own optional-field
    limit, but the Anthropic API rejects strict schemas with many optional fields with a bare
    400 "Invalid request" (the drafter's storyboard scene has 22). Non-strict output keeps the
    same schema and pydantic still validates the result, retrying on mismatch.
    """
    return ToolOutput(output_cls, strict=False)


def anthropic_model_settings(timeout: float | None = 180.0) -> AnthropicModelSettings:
    """Explicit Anthropic prompt caching.

    Cache the system instructions and tool definitions (stable across runs) for five
    minutes. Per-request messages are not cached: each agent call is single-shot, so a
    message breakpoint would only add cache-write cost without a later read.
    """
    settings = AnthropicModelSettings(
        anthropic_cache_instructions="5m",
        anthropic_cache_tool_definitions="5m",
        anthropic_cache_messages=False,
    )
    if timeout is not None:
        settings["timeout"] = timeout
    return settings
