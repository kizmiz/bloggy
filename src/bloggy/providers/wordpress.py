"""Minimal WordPress REST client for publishing drafts/live posts and reading stats."""

from __future__ import annotations

from typing import Any

import httpx


class WordPressError(RuntimeError):
    pass


class WordPressClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        app_password: str,
        *,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth = httpx.BasicAuth(username, app_password)
        self.timeout = timeout
        self._client = client

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        url = f"{self.base_url}{path}"
        if self._client is not None:
            response = self._client.request(method, url, auth=self.auth, **kwargs)
        else:
            response = httpx.request(
                method, url, auth=self.auth, timeout=self.timeout, **kwargs
            )
        if response.status_code >= 400:
            raise WordPressError(
                f"WordPress {response.status_code}: {response.text[:300]}"
            )
        return response

    def me(self) -> dict[str, Any]:
        return self._request("GET", "/wp-json/wp/v2/users/me").json()

    def publish(self, title: str, content: str, status: str = "draft") -> dict[str, Any]:
        response = self._request(
            "POST",
            "/wp-json/wp/v2/posts",
            json={"title": title, "content": content, "status": status},
        )
        body = response.json()
        return {
            "id": int(body.get("id", 0)),
            "link": body.get("link"),
            "status": body.get("status", status),
        }

    def update(
        self,
        post_id: int,
        *,
        title: str | None = None,
        content: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if content is not None:
            payload["content"] = content
        if status is not None:
            payload["status"] = status
        body = self._request(
            "POST", f"/wp-json/wp/v2/posts/{post_id}", json=payload
        ).json()
        return {
            "id": int(body.get("id", post_id)),
            "link": body.get("link"),
            "status": body.get("status", status or "draft"),
        }

    def fetch_metrics(self, post_id: int) -> dict[str, Any] | None:
        """Optional read-only stats endpoint; returns None when the site has no plugin."""
        try:
            response = self._request("GET", f"/wp-json/bloggy/v1/stats/{post_id}")
        except WordPressError:
            return None
        body = response.json()
        return body if isinstance(body, dict) else None
