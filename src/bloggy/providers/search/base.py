"""Search provider interface. Claude is the default; others plug in later."""

from __future__ import annotations

from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit

from pydantic import BaseModel

_TRACKING_PARAMS = {"ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid"}


def url_key(url: str) -> str:
    """Normalise a URL so the same page compares equal across trivial variants."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw if "://" in raw else f"https://{raw}")
        host = parts.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if host.endswith(":80") or host.endswith(":443"):
            host = host.rsplit(":", 1)[0]
        path = parts.path.rstrip("/") or ""
        query = urlencode(
            sorted(
                (key, value)
                for key, value in parse_qsl(parts.query, keep_blank_values=True)
                if not key.lower().startswith("utm_")
                and key.lower() not in _TRACKING_PARAMS
            )
        )
        return f"{host}{path}" + (f"?{query}" if query else "")
    except ValueError:
        return raw.lower()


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
