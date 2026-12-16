"""Fetch readable text from a web page, without a browser."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

USER_AGENT = "Bloggy/0.1 (+local research tool)"


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # type: ignore[no-untyped-def]
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif tag in ("p", "br", "div", "section", "article", "li", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = re.sub(r"[ \t\r\f\v]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n\n", raw)
        return raw.strip()


def _check_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RuntimeError(f"Refusing to fetch {url}: only http(s) URLs are allowed")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RuntimeError(f"Could not fetch {url}: {exc}") from exc
    for info in infos:
        address = str(info[4][0]).split("%")[0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if not ip.is_global:
            raise RuntimeError(
                f"Refusing to fetch private or internal address: {parts.hostname}"
            )


def fetch_text(
    url: str,
    *,
    timeout: float = 12.0,
    max_chars: int = 6000,
    max_bytes: int = 1_500_000,
) -> str:
    deadline = time.monotonic() + timeout
    current = url
    text = ""
    is_plain = False
    for _ in range(5):
        _check_public_url(current)
        try:
            with httpx.stream(
                "GET",
                current,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=False,
                timeout=timeout,
            ) as response:
                if 300 <= response.status_code < 400 and response.headers.get("location"):
                    current = urljoin(current, response.headers["location"])
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                is_plain = "text/plain" in content_type
                is_markup = "html" in content_type or "xml" in content_type
                if not is_plain and not is_markup:
                    return ""
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"Could not fetch {url}: deadline exceeded")
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= max_bytes:
                        break
                raw = b"".join(chunks)[:max_bytes]
                encoding = response.encoding or "utf-8"
                text = raw.decode(encoding, errors="replace")
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Could not fetch {url}: {exc}") from exc
        break
    else:
        raise RuntimeError(f"Could not fetch {url}: too many redirects")

    if is_plain:
        return text[:max_chars]
    parser = _TextExtractor()
    parser.feed(text)
    return parser.text()[:max_chars]
