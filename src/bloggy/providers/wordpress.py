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

    def _resolve_term(self, taxonomy: str, name: str) -> int | None:
        name = name.strip()
        if not name:
            return None
        try:
            rows = self._request(
                "GET",
                f"/wp-json/wp/v2/{taxonomy}",
                params={"search": name, "per_page": 100},
            ).json()
            if isinstance(rows, list):
                for row in rows:
                    if str(row.get("name", "")).lower() == name.lower() or str(
                        row.get("slug", "")
                    ).lower() == name.lower():
                        return int(row["id"])
            created = self._request(
                "POST", f"/wp-json/wp/v2/{taxonomy}", json={"name": name}
            ).json()
            return int(created.get("id")) if created.get("id") else None
        except (WordPressError, ValueError, KeyError, TypeError):
            return None

    def _post_payload(
        self,
        title: str,
        content: str,
        status: str,
        excerpt: str | None = None,
        tags: list[str] | None = None,
        category: str | None = None,
        seo: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "content": content, "status": status}
        if excerpt:
            payload["excerpt"] = excerpt
        tag_ids = [tag_id for tag in (tags or []) if (tag_id := self._resolve_term("tags", tag))]
        if tag_ids:
            payload["tags"] = tag_ids
        if category:
            category_id = self._resolve_term("categories", category)
            if category_id:
                payload["categories"] = [category_id]
        meta: dict[str, Any] = {}
        description = (seo := seo or {}).get("description") or excerpt
        focus = seo.get("focus_keyword") if seo else None
        if description:
            meta["_yoast_wpseo_metadesc"] = description
            meta["rank_math_description"] = description
        if focus:
            meta["_yoast_wpseo_focuskw"] = focus
            meta["rank_math_focus_keyword"] = focus
        if meta:
            payload["meta"] = meta
        return payload

    def publish(
        self,
        title: str,
        content: str,
        status: str = "draft",
        *,
        excerpt: str | None = None,
        tags: list[str] | None = None,
        category: str | None = None,
        seo: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self._request(
            "POST",
            "/wp-json/wp/v2/posts",
            json=self._post_payload(
                title,
                content,
                status,
                excerpt=excerpt,
                tags=tags,
                category=category,
                seo=seo,
            ),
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
        excerpt: str | None = None,
        tags: list[str] | None = None,
        category: str | None = None,
        seo: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if content is not None:
            payload["content"] = content
        if status is not None:
            payload["status"] = status
        if excerpt:
            payload["excerpt"] = excerpt
        tag_ids = [tag_id for tag in (tags or []) if (tag_id := self._resolve_term("tags", tag))]
        if tag_ids:
            payload["tags"] = tag_ids
        if category:
            category_id = self._resolve_term("categories", category)
            if category_id:
                payload["categories"] = [category_id]
        meta: dict[str, Any] = {}
        description = (seo or {}).get("description") or excerpt
        focus = (seo or {}).get("focus_keyword")
        if description:
            meta["_yoast_wpseo_metadesc"] = description
            meta["rank_math_description"] = description
        if focus:
            meta["_yoast_wpseo_focuskw"] = focus
            meta["rank_math_focus_keyword"] = focus
        if meta:
            payload["meta"] = meta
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
