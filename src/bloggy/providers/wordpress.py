"""Minimal WordPress REST client for publishing drafts/live posts and reading stats."""

from __future__ import annotations

import html
import re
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


def _not_logged_in(exc: WordPressError) -> bool:
    body = exc.body if isinstance(exc.body, dict) else {}
    return str(body.get("code") or "") in (
        "rest_not_logged_in",
        "incorrect_password",
        "invalid_username",
        "invalid_email",
    )


def _is_auth_refusal(exc: WordPressError) -> bool:
    """True only for HTTP 401/403 responses, not transport or server errors."""
    return str(exc).startswith(("WordPress 401", "WordPress 403"))


APP_NAME = "Bloggy"
# Stable UUID so WordPress groups every Bloggy password under one application.
APP_ID = "6f0f3c1e-5b7a-4c2e-9d61-3b8a2f4e7c90"


def authorize_application_url(site_url: str, *, timeout: float = 20.0) -> dict[str, str]:
    """Return the site's "Authorize Application" page for creating a Bloggy password.

    WordPress (5.6+, including WordPress.com) advertises this page in the REST index. The
    signed-in user approves Bloggy there and WordPress shows a new Application Password.
    """
    from urllib.parse import urlencode

    base = normalize_wordpress_url(site_url)
    if not base:
        raise WordPressError("WordPress site URL is empty.")
    endpoint = ""
    # `home` (where /wp-json is served) is the REST base; `url` (siteurl, where wp-admin
    # lives) only builds the fallback authorize endpoint.
    site = base
    admin_base = base
    try:
        response = httpx.get(f"{base}/wp-json/", timeout=timeout, follow_redirects=True)
        if response.status_code < 400:
            index = response.json()
            if isinstance(index, dict):
                site = normalize_wordpress_url(str(index.get("home") or "")) or base
                admin_base = normalize_wordpress_url(str(index.get("url") or "")) or site
                auth = index.get("authentication") or {}
                if isinstance(auth, dict):
                    endpoint = str(
                        ((auth.get("application-passwords") or {}).get("endpoints") or {}).get(
                            "authorization"
                        )
                        or ""
                    )
    except (httpx.HTTPError, ValueError):
        endpoint = ""
    if not endpoint:
        endpoint = f"{admin_base}/wp-admin/authorize-application.php"
    query = urlencode({"app_name": APP_NAME, "app_id": APP_ID})
    return {"site": site, "authorize_url": f"{endpoint}?{query}"}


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
    not_signed_in = status == 401 or code in (
        "rest_not_logged_in",
        "incorrect_password",
        "invalid_username",
        "invalid_email",
    )
    if not_signed_in:
        # WordPress answers 401 when the request is not signed in at all.
        return (
            f"WordPress {status}: {message} WordPress did not accept the sign-in. Sign in "
            "again in Connectors with “Approve Bloggy on WordPress”."
        )
    if status == 403 or code == "rest_cannot_create":
        # Signed in, but this user's role does not allow the action.
        return (
            f"WordPress {status}: {message} This WordPress user is not allowed to do that. "
            "Use a user who can publish posts (Author, Editor or Administrator)."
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

    def me(self, *, context: str | None = None) -> dict[str, Any]:
        params = {"context": context} if context else None
        return self._json(self._request("GET", "/wp-json/wp/v2/users/me", params=params))

    def identity(self) -> dict[str, Any]:
        """Who the credentials sign in as, and whether that user can publish.

        `context=edit` returns the login name, roles and capabilities for the signed-in user;
        some hosts refuse it, so fall back to the public profile when it is refused. The
        public profile only has `slug`, which is not a login and must never be saved as one.
        Transport and server errors are raised at once instead of retried.
        """
        try:
            info = self.me(context="edit")
        except WordPressError as exc:
            if not _is_auth_refusal(exc) or _not_logged_in(exc):
                raise
            info = self.me()
        caps = info.get("capabilities") if isinstance(info.get("capabilities"), dict) else None
        login = info.get("username")
        return {
            "id": info.get("id"),
            "username": str(login) if isinstance(login, str) and login else None,
            "slug": str(info.get("slug") or ""),
            "name": str(info.get("name") or ""),
            "roles": list(info.get("roles") or []),
            "can_publish": bool(caps.get("publish_posts")) if caps is not None else None,
            "can_edit": bool(caps.get("edit_posts")) if caps is not None else None,
        }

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
        featured_media: int | None = None,
        date_gmt: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "content": content, "status": status}
        if excerpt:
            payload["excerpt"] = excerpt
        if featured_media:
            payload["featured_media"] = int(featured_media)
        if date_gmt:
            # With status "future" WordPress publishes the post at this UTC time.
            payload["date_gmt"] = date_gmt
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
        featured_media: int | None = None,
        date_gmt: str | None = None,
    ) -> dict[str, Any]:
        payload = self._post_payload(
            title,
            content,
            status,
            excerpt=excerpt,
            tags=tags,
            category=category,
            seo=seo,
            featured_media=featured_media,
            date_gmt=date_gmt,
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
        featured_media: int | None = None,
        date_gmt: str | None = None,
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
        if featured_media:
            payload["featured_media"] = int(featured_media)
        if date_gmt:
            # With status "future" WordPress publishes the post at this UTC time.
            payload["date_gmt"] = date_gmt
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
        """Per-post views: the Bloggy stats plugin first, then Jetpack Stats if present.

        Returns None when the site offers neither, so the editor records metrics by hand.
        """
        try:
            response = self._request("GET", f"/wp-json/bloggy/v1/stats/{post_id}")
            body = self._json(response)
            if isinstance(body, dict):
                return body
        except WordPressError:
            pass
        return self._jetpack_stats(post_id)

    def _jetpack_stats(self, post_id: int) -> dict[str, Any] | None:
        """Jetpack Stats through the site's own REST proxy (works on WordPress.com sites).

        Jetpack exposes its stats dashboard API under /wp-json/jetpack/v4/stats-app with
        the site id in the route; `stats/post/{post_id}` returns that post's views.
        """
        try:
            index = self._json(self._request("GET", "/wp-json/jetpack/v4/stats-app"))
        except WordPressError:
            return None
        routes = index.get("routes") if isinstance(index, dict) else None
        if not isinstance(routes, dict):
            return None
        site_id = ""
        for route in routes:
            found = re.search(r"sites/(\d+)/stats/", str(route))
            if found:
                site_id = found.group(1)
                break
        if not site_id:
            return None
        try:
            body = self._json(
                self._request(
                    "GET",
                    f"/wp-json/jetpack/v4/stats-app/sites/{site_id}/stats/post/{post_id}",
                )
            )
        except WordPressError as exc:
            text = str(exc)
            if text.startswith("WordPress 404"):
                return None
            if _is_auth_refusal(exc) or "not allowed" in text.lower():
                raise WordPressError(
                    "Jetpack Stats on this site refused the saved sign-in. Sign in again in "
                    "Connectors, or install the Bloggy stats plugin.",
                    body=getattr(exc, "body", None),
                ) from exc
            raise
        return parse_jetpack_post_stats(body)


def _sum_numbers(node: Any) -> int:
    if isinstance(node, dict):
        return sum(_sum_numbers(value) for value in node.values())
    if isinstance(node, list):
        return sum(_sum_numbers(value) for value in node)
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return int(node)
    return 0


def parse_jetpack_post_stats(body: Any) -> dict[str, Any] | None:
    """Turn a Jetpack `stats/post/{id}` response into Bloggy's metrics shape.

    Jetpack reports views grouped by year/month (`years`) or by week/day (`weeks`); the
    post's views are their sum. Jetpack has no clicks or impressions, so those stay 0.
    """
    if not isinstance(body, dict):
        return None
    views = body.get("views")
    if not isinstance(views, (int, float)) or isinstance(views, bool):
        years = body.get("years")
        weeks = body.get("weeks")
        views = _sum_numbers(years) if years else _sum_numbers(weeks)
    discussion = body.get("discussion")
    comments = (
        int(discussion.get("comment_count") or 0) if isinstance(discussion, dict) else 0
    )
    return {
        "views": int(views or 0),
        "clicks": 0,
        "impressions": 0,
        "likes": int(body.get("like_count") or 0),
        "comments": comments,
        "source": "jetpack",
    }
