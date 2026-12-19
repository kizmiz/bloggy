"""Claude web-search provider using Anthropic's server-side web search tool."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from bloggy.providers.fetch import fetch_text
from bloggy.providers.search.base import SearchError, SearchResult, url_key

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
# Shorter page text than this is navigation or a consent notice, not an article.
MIN_PAGE_TEXT_CHARS = 300


def _search_usage(body: dict[str, Any]) -> dict[str, Any]:
    usage = body.get("usage") if isinstance(body, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    tool_use = usage.get("server_tool_use")
    tool_use = tool_use if isinstance(tool_use, dict) else {}
    searches = int(tool_use.get("web_search_requests") or 0)
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    cost = searches * 0.01 + input_tokens * 3e-6 + output_tokens * 15e-6
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": int(usage.get("total_tokens") or input_tokens + output_tokens),
        "requests": 1,
        "web_search_requests": searches,
        "cost_usd": round(cost, 6),
    }


def _search_error(response: httpx.Response) -> str:
    status = response.status_code
    message = response.text[:300]
    try:
        body = response.json()
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict) and error.get("message"):
            message = str(error["message"])
    except ValueError:
        pass
    if status == 401:
        return "Anthropic rejected the API key (401). Check the key with `bloggy init`."
    if status == 403:
        return "Anthropic denied access (403). Check the key and model permissions."
    if status == 429:
        return "Anthropic rate limit reached (429). Try again in a moment."
    if status >= 500:
        return f"Anthropic had a server error ({status}). Try again in a moment."
    return f"Web search failed ({status}): {message}"


def _tool_error_message(code: str) -> str:
    messages = {
        "too_many_requests": (
            "Web search is rate limited (too_many_requests). Try again in a moment."
        ),
        "unavailable": "Web search is temporarily unavailable. Try again in a moment.",
        "max_uses_exceeded": "Web search used its maximum searches for this topic.",
        "query_too_long": "Topic is too long for web search; shorten it.",
    }
    return messages.get(code, f"Web search failed ({code}).")


class ClaudeSearchProvider:
    name = "claude"

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        max_uses: int = 5,
        fetch_pages: int = 6,
        timeout: float = 120.0,
    ) -> None:
        self.model = model
        self.api_key = api_key
        self.max_uses = max_uses
        self.fetch_pages = fetch_pages
        self.timeout = timeout
        self.last_usage: dict[str, Any] | None = None

    def search(
        self,
        query: str,
        *,
        max_results: int = 8,
        exclude: set[str] | None = None,
    ) -> list[SearchResult]:
        avoid = ""
        if exclude:
            listed = sorted(exclude)[:20]
            avoid = (
                "\n\nDo not return these URLs; find different sources:\n"
                + "\n".join(f"- {url}" for url in listed)
            )
        payload = {
            "model": self.model,
            "max_tokens": 1500,
            "tools": [
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": self.max_uses,
                }
            ],
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "Research this topic and find recent, credible, primary sources: "
                        f"{query}\n\nUse web search. Prefer primary sources, documentation "
                        "and reputable publications."
                        f"{avoid}"
                    ),
                }
            ],
        }
        response: httpx.Response | None = None
        attempt = 0
        while True:
            try:
                response = httpx.post(
                    API_URL,
                    headers={
                        "x-api-key": self.api_key,
                        "anthropic-version": API_VERSION,
                        "content-type": "application/json",
                    },
                    json=payload,
                    timeout=self.timeout,
                )
            except httpx.ReadTimeout as exc:
                raise SearchError("Web search timed out. Try again in a moment.") from exc
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
                if attempt < 2:
                    attempt += 1
                    time.sleep(1 if attempt == 1 else 3)
                    continue
                raise SearchError(f"Could not reach Anthropic web search: {exc}") from exc
            except httpx.HTTPError as exc:
                raise SearchError(f"Web search request failed: {exc}") from exc
            if response.status_code in (429, 500, 502, 503, 529) and attempt < 2:
                delay = 1 if attempt == 0 else 3
                if response.status_code in (429, 529):
                    retry_after = response.headers.get("retry-after")
                    if retry_after:
                        try:
                            delay = min(10.0, max(0.5, float(retry_after)))
                        except ValueError:
                            pass
                attempt += 1
                time.sleep(delay)
                continue
            break
        if response is None:
            raise SearchError("Web search failed before getting a response.")
        if response.status_code != 200:
            raise SearchError(_search_error(response))

        try:
            body = response.json()
        except ValueError as exc:
            raise SearchError("Web search returned a non-JSON response.") from exc
        self.last_usage = _search_usage(body)
        parsed = self._parse(body)
        excluded_keys = {url_key(url) for url in (exclude or set())}
        results = [result for result in parsed if url_key(result.url) not in excluded_keys]
        if not results:
            if parsed:
                raise SearchError(
                    "Every source found was rejected earlier. Try a narrower topic."
                )
            tool_errors = self._tool_errors(body)
            if tool_errors:
                raise SearchError(_tool_error_message(tool_errors[0]))
            return []
        return self._enrich(results[:max_results])

    @staticmethod
    def _tool_errors(body: dict) -> list[str]:
        codes: list[str] = []
        for block in body.get("content", []):
            if block.get("type") != "web_search_tool_result":
                continue
            content = block.get("content")
            if isinstance(content, dict):
                code = content.get("error_code")
                if code:
                    codes.append(str(code))
        return codes

    def _parse(self, body: dict) -> list[SearchResult]:
        found: dict[str, SearchResult] = {}
        citations: dict[str, str] = {}

        for block in body.get("content", []):
            if block.get("type") == "text":
                for citation in block.get("citations", []) or []:
                    url = citation.get("url")
                    text = citation.get("cited_text")
                    if url and text:
                        citations[url] = text[:600]

            if block.get("type") != "web_search_tool_result":
                continue
            content = block.get("content")
            if isinstance(content, dict):
                # Tool error object, e.g. {"type": "web_search_tool_result_error"}
                continue
            for item in content or []:
                if item.get("type") != "web_search_result":
                    continue
                url = item.get("url", "")
                if not url:
                    continue
                found[url] = SearchResult(
                    url=url,
                    title=item.get("title", ""),
                    page_age=item.get("page_age"),
                )

        for url, result in found.items():
            result.snippet = citations.get(url, "")

        return list(found.values())

    def _enrich(self, results: list[SearchResult]) -> list[SearchResult]:
        limit = max(0, self.fetch_pages)
        to_fetch = results[:limit]
        rest = results[limit:]

        def fetch(result: SearchResult) -> SearchResult:
            try:
                result.content = fetch_text(result.url)
            except Exception:  # noqa: BLE001 - a bad page must not fail research
                result.content = None
            # A consent wall or a script-only page (video sites) leaves a few footer links.
            # That is not evidence: better no page text than misleading scraps.
            if result.content and len(result.content.strip()) < MIN_PAGE_TEXT_CHARS:
                result.content = None
            if not result.snippet and result.content:
                result.snippet = " ".join(result.content.split())[:400]
            return result

        if not to_fetch:
            return rest
        with ThreadPoolExecutor(max_workers=4) as pool:
            return list(pool.map(fetch, to_fetch)) + rest
