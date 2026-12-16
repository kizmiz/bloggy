"""Shared model settings for Bloggy agents."""

from __future__ import annotations

from pydantic_ai.models.anthropic import AnthropicModelSettings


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
