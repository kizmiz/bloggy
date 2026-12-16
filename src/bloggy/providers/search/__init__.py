"""Search provider factory."""

from __future__ import annotations

from bloggy.core.config import Config
from bloggy.core.secrets import get_key
from bloggy.providers.search.base import SearchError, SearchProvider, SearchResult
from bloggy.providers.search.claude import ClaudeSearchProvider

__all__ = ["SearchError", "SearchProvider", "SearchResult", "get_search_provider"]


def get_search_provider(config: Config) -> SearchProvider:
    if config.search_provider != "claude":
        raise SearchError(
            f"Search provider {config.search_provider!r} is not available yet. "
            "Use 'claude' or install a provider plugin."
        )
    key = get_key("anthropic")
    if not key:
        raise SearchError(
            "No Anthropic API key found. Run `bloggy init` or set ANTHROPIC_API_KEY."
        )
    return ClaudeSearchProvider(model=config.model, api_key=key)
