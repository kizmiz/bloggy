"""Minimal WordPress REST client for publishing drafts/live posts and reading stats."""

from __future__ import annotations

import html
from typing import Any

import httpx


class WordPressError(RuntimeError):
    def __init__(self, message: str, *, body: Any = None) -> None:
        super().__init__(message)
        self.body = body


def _is_meta_rejection(exc: WordPressError) -> bool:
    """Return True when WordPress rejected the request because of protected/unregistered meta."""
    text = str(exc)
    if text.startswith("WordPress 400"):
        return True
    body = exc.body if isinstance(exc.body, dict) else {}
    code = str(body.get("code") or "").lower()
    message = str(body.get("message") or "").lower()
    if text.startswith("WordPress 403") and (
        code in ("rest_cannot_edit", "rest_cannot_create", "rest_forbidden")
        and any(
            token in message
            for token in ("custom field", "meta", "_yoast", "rank_math")
        )
    ):
        return True
    return False


def _wordpress_error_message(response: httpx.Response) -> str:
    code = ""
    message = response.text[:300]
    try:
        body = response.json()
        if isinstance(body, dict):
            code = str(body.get("code") or "")
            message = str(body.get("message") or message)
    except ValueError:
        pass
    status = response.status_code
    if status in (401, 403) or code in (
        "rest_cannot_create",
        "rest_not_logged_in",
        "incorrect_password",
        "invalid_username",
    ):
        return (
            f"WordPress {status}: {message} WordPress did not accept the sign-in. Use an "
            "Application Password (wp-admin → Users → Profile → Application Passwords), not "
            "your account password, with the WordPress username shown on that profile page, "
            "for a user who can publish posts (Author, Editor or Administrator). Reconnect in "
            "Connectors."
        )
    return f"WordPress {status}: {message}"


def normalize_wordpress_url(url: str) -> str:
    """Ensure a WordPress site URL has a scheme and no trailing slash."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned}"
    return cleaned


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
        self.base_url = normalize_wordpress_url(base_url)
        if not self.base_url:
            raise WordPressError("WordPress site URL is empty.")
        self.auth = httpx.BasicAuth(username, app_password)
        self.timeout = timeout
        self._owned_client = client is None
        self._client = client or httpx.Client(auth=self.auth, timeout=timeout)

    def close(self) -> None:
        if self._owned_client:
            self._client.close()

    def __enter__(self) -> WordPressClient:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        url = f"{self.base_url}{path}"
        try:
            response = self._client.request(method, url, auth=self.auth, **kwargs)
        except httpx.HTTPError as exc:
            raise WordPressError(f"Could not reach {self.base_url}: {exc}") from exc
        if 300 <= response.status_code < 400:
            location = response.headers.get("location") or ""
            target = ""
            parsed = None
            if location:
                from urllib.parse import urljoin, urlparse

                resolved = urljoin(url, location)
                parsed = urlparse(resolved)
                target = f"{parsed.scheme}://{parsed.netloc}"
            request_origin = ""
            if location:
                from urllib.parse import urlparse

                request_parsed = urlparse(url)
                request_origin = f"{request_parsed.scheme}://{request_parsed.netloc}"
            if target and target == request_origin and parsed is not None:
                raise WordPressError(
                    f"WordPress REST API is being redirected to {parsed.path or '/'}; "
                    "check permalinks or security plugins."
                )
            raise WordPressError(
                f"WordPress site redirects to {target or 'another URL'}; reconnect using that URL."
            )
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = None
            raise WordPressError(_wordpress_error_message(response), body=body)
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise WordPressError(
                "WordPress returned a non-JSON response; check the site URL and REST API."
            ) from exc

    def me(self) -> dict[str, Any]:
        return self._json(self._request("GET", "/wp-json/wp/v2/users/me"))

    def _resolve_term(self, taxonomy: str, name: str) -> int | None:
        name = name.strip()
        if not name:
            return None
        try:
            rows = self._json(
                self._request(
                    "GET",
                    f"/wp-json/wp/v2/{taxonomy}",
                    params={"search": name, "per_page": 100},
                )
            )
            if isinstance(rows, list):
                wanted = name.lower()
                for row in rows:
                    row_name = html.unescape(str(row.get("name", ""))).lower()
                    if row_name == wanted or str(row.get("slug", "")).lower() == wanted:
                        return int(row["id"])
            try:
                created = self._json(
                    self._request("POST", f"/wp-json/wp/v2/{taxonomy}", json={"name": name})
                )
            except WordPressError as exc:
                body = exc.body if isinstance(exc.body, dict) else {}
                if body.get("code") == "term_exists":
                    data = body.get("data") or {}
                    term_id = data.get("term_id") if isinstance(data, dict) else None
                    return int(term_id) if term_id else None
                raise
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
        payload = self._post_payload(
            title,
            content,
            status,
            excerpt=excerpt,
            tags=tags,
            category=category,
            seo=seo,
        )
        try:
            response = self._request("POST", "/wp-json/wp/v2/posts", json=payload)
        except WordPressError as exc:
            if "meta" in payload and _is_meta_rejection(exc):
                payload.pop("meta", None)
                response = self._request("POST", "/wp-json/wp/v2/posts", json=payload)
            else:
                raise
        body = self._json(response)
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
        try:
            response = self._request("POST", f"/wp-json/wp/v2/posts/{post_id}", json=payload)
        except WordPressError as exc:
            if "meta" in payload and _is_meta_rejection(exc):
                payload.pop("meta", None)
                response = self._request("POST", f"/wp-json/wp/v2/posts/{post_id}", json=payload)
            else:
                raise
        body = self._json(response)
        return {
            "id": int(body.get("id", post_id)),
            "link": body.get("link"),
            "status": body.get("status", status or "draft"),
        }

    def upload_media(
        self,
        filename: str,
        data: bytes,
        mime_type: str,
        *,
        title: str | None = None,
    ) -> dict[str, Any]:
        """Upload a media file (audio) to the WordPress Media Library via REST."""
        safe_name = "".join(
            ch if (ch.isalnum() or ch in "._-") else "-" for ch in (filename or "audio.mp3")
        ).strip(".-") or "audio.mp3"
        headers = {
            "Content-Disposition": f'attachment; filename="{safe_name}"',
            "Content-Type": mime_type or "audio/mpeg",
        }
        response = self._request(
            "POST",
            "/wp-json/wp/v2/media",
            headers=headers,
            content=data,
        )
        body = self._json(response)
        media_id = int(body.get("id", 0))
        source_url = str(body.get("source_url") or body.get("link") or "")
        if title and media_id:
            try:
                self._request(
                    "POST",
                    f"/wp-json/wp/v2/media/{media_id}",
                    json={"title": title},
                )
            except WordPressError:
                pass
        return {"id": media_id, "source_url": source_url}

    def fetch_metrics(self, post_id: int) -> dict[str, Any] | None:
        """Optional read-only stats endpoint; returns None when the site has no plugin."""
        try:
            response = self._request("GET", f"/wp-json/bloggy/v1/stats/{post_id}")
        except WordPressError:
            return None
        body = self._json(response)
        return body if isinstance(body, dict) else None
