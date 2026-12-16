"""Search provider interface. Claude is the default; others plug in later."""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel


class SearchError(RuntimeError):
    pass


class SearchResult(BaseModel):
    url: str
    title: str = ""
    snippet: str = ""
    page_age: str | None = None
    content: str | None = None


class SearchProvider(Protocol):
    name: str

    def search(
        self,
        query: str,
        *,
        max_results: int = 8,
        exclude: set[str] | None = None,
    ) -> list[SearchResult]: ...
