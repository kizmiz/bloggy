"""WP-CLI adapter for WordPress publishing.

Uses the official WP-CLI (`wp post create`, `wp post update`, `wp option get`) so
Bloggy can publish to a local or SSH-accessible WordPress install without an
application password. Commands follow https://developer.wordpress.org/cli/commands/.
"""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from bloggy.providers.wordpress import WordPressError


class WordPressCliClient:
    def __init__(
        self,
        *,
        path: str | None = None,
        ssh: str | None = None,
        wp_bin: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        self.path = path or None
        self.ssh = ssh or None
        self.wp_bin = wp_bin or shutil.which("wp") or "wp"
        self.timeout = timeout

    def _global_args(self) -> list[str]:
        args: list[str] = []
        if self.path:
            args.append(f"--path={self.path}")
        if self.ssh:
            args.append(f"--ssh={self.ssh}")
        return args

    def _run(self, *args: str, input_text: str | None = None) -> str:
        command = [self.wp_bin, *args, *self._global_args()]
        try:
            result = subprocess.run(
                command,
                input=input_text,
                capture_output=True,
                text=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise WordPressError(
                "WP-CLI (`wp`) is not installed. Install it or use REST mode."
            ) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise WordPressError(f"WP-CLI failed: {exc}") from exc
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()[:500]
            if "Invalid post ID" in detail or "Could not find" in detail:
                raise WordPressError(f"WordPress 404: {detail}")
            raise WordPressError(f"WP-CLI exited {result.returncode}: {detail}")
        return result.stdout.strip()

    def site_url(self) -> str:
        return self._run("option", "get", "siteurl")

    def me(self) -> dict[str, Any]:
        """Validate the install is reachable and return basic site info."""
        version = self._run("cli", "version")
        url = self.site_url()
        return {"url": url, "version": version}

    def _post_url(self, post_id: int) -> str | None:
        try:
            url = self._run("post", "get", str(post_id), "--field=url")
            if url:
                return url
        except WordPressError:
            pass
        try:
            raw = self._run("post", "get", str(post_id), "--format=json")
            body = json.loads(raw)
            return body.get("url") or body.get("link")
        except (WordPressError, ValueError):
            return None

    def _resolve_category_id(self, name: str) -> int | None:
        name = name.strip()
        if not name:
            return None
        try:
            raw = self._run(
                "term", "list", "category", f"--search={name}", "--format=json"
            )
            rows = json.loads(raw) if raw else []
            if isinstance(rows, list):
                for row in rows:
                    row_name = html.unescape(str(row.get("name", ""))).lower()
                    if row_name == name.lower() or str(row.get("slug", "")).lower() == name.lower():
                        term_id = row.get("term_id") or row.get("id")
                        if term_id is not None:
                            return int(term_id)
            created = self._run("term", "create", "category", name, "--porcelain")
            return int(created.splitlines()[-1].strip())
        except (WordPressError, ValueError, KeyError, TypeError, IndexError):
            return None

    def _meta_args(
        self,
        excerpt: str | None,
        tags: list[str] | None,
        category: str | None,
        seo: dict[str, Any] | None,
    ) -> list[str]:
        args: list[str] = []
        if excerpt:
            args.append(f"--post_excerpt={excerpt}")
        if tags:
            args.append(f"--tags_input={','.join(tags)}")
        if category:
            category_id = self._resolve_category_id(category)
            if category_id is not None:
                args.append(f"--post_category={category_id}")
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
            args.append(f"--meta_input={json.dumps(meta)}")
        return args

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
        # WP-CLI reads post content from STDIN when the file argument is "-".
        post_id_raw = self._run(
            "post",
            "create",
            "-",
            f"--post_title={title}",
            f"--post_status={status}",
            *self._meta_args(excerpt, tags, category, seo),
            *self._featured_args(featured_media),
            *([f"--post_date_gmt={date_gmt.replace('T', ' ')}"] if date_gmt else []),
            "--porcelain",
            input_text=content,
        )
        try:
            post_id = int(post_id_raw.splitlines()[-1].strip())
        except (ValueError, IndexError) as exc:
            raise WordPressError(f"WP-CLI returned an unexpected post id: {post_id_raw!r}") from exc
        return {"id": post_id, "link": self._post_url(post_id), "status": status}

    @staticmethod
    def _featured_args(featured_media: int | None) -> list[str]:
        # wp_insert_post sets the featured image from ``_thumbnail_id``.
        return [f"--_thumbnail_id={int(featured_media)}"] if featured_media else []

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
        args = ["post", "update", str(post_id)]
        if content is not None:
            args.append("-")
        if title is not None:
            args.append(f"--post_title={title}")
        if status is not None:
            args.append(f"--post_status={status}")
        args.extend(self._meta_args(excerpt, tags, category, seo))
        args.extend(self._featured_args(featured_media))
        if date_gmt:
            args.append(f"--post_date_gmt={date_gmt.replace('T', ' ')}")
        self._run(*args, input_text=content if content is not None else None)
        return {
            "id": post_id,
            "link": self._post_url(post_id),
            "status": status or "draft",
        }

    def upload_media(
        self,
        filename: str,
        data: bytes,
        mime_type: str,
        *,
        title: str | None = None,
    ) -> dict[str, Any]:
        """Import an audio file into the local WordPress Media Library via WP-CLI."""
        if self.ssh:
            raise WordPressError(
                "WP-CLI audio upload over SSH is not supported; use WordPress REST mode "
                "to attach audio."
            )
        safe_name = "".join(
            ch if (ch.isalnum() or ch in "._-") else "-" for ch in (filename or "audio.mp3")
        ).strip(".-") or "audio.mp3"
        with tempfile.TemporaryDirectory(prefix="bloggy-wp-media-") as tmpdir:
            file_path = Path(tmpdir) / safe_name
            file_path.write_bytes(data)
            args = ["media", "import", str(file_path), "--porcelain"]
            if title:
                args.append(f"--title={title}")
            raw_id = self._run(*args)
        try:
            media_id = int(raw_id.splitlines()[-1].strip())
        except (ValueError, IndexError) as exc:
            raise WordPressError(
                f"WP-CLI media import returned an unexpected id: {raw_id!r}"
            ) from exc
        source_url = ""
        try:
            source_url = self._run("post", "get", str(media_id), "--field=guid")
        except WordPressError:
            source_url = self._post_url(media_id) or ""
        return {"id": media_id, "source_url": source_url}

    def fetch_metrics(self, post_id: int) -> dict[str, Any] | None:
        """Read post view counts via WP-CLI when a views meta key is present."""
        for key in ("post_views_count", "views", "_post_views_count"):
            try:
                raw = self._run("post", "meta", "get", str(post_id), key)
            except WordPressError:
                continue
            cleaned = (raw or "").strip()
            if cleaned.isdigit():
                return {
                    "post_id": post_id,
                    "views": int(cleaned),
                    "clicks": 0,
                    "impressions": 0,
                    "source": f"wp-cli:{key}",
                }
        return None
