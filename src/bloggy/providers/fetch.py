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


def _is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return True
    return bool(ip.is_global)


def _check_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RuntimeError(f"Refusing to fetch {url}: only http(s) URLs are allowed")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise RuntimeError(f"Refusing to fetch {url}: invalid port") from exc
    try:
        infos = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise RuntimeError(f"Could not fetch {url}: {exc}") from exc
    for info in infos:
        if not _is_public_ip(str(info[4][0])):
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
    for _ in range(10):
        _check_public_url(current)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Could not fetch {url}: deadline exceeded")
        try:
            with httpx.stream(
                "GET",
                current,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=False,
                trust_env=False,
                timeout=remaining,
            ) as response:
                extensions = getattr(response, "extensions", {}) or {}
                network_stream = extensions.get("network_stream")
                if network_stream is not None:
                    try:
                        peer = network_stream.get_extra_info("server_addr")
                    except Exception:  # noqa: BLE001
                        peer = None
                    if peer:
                        peer_host = peer[0] if isinstance(peer, (tuple, list)) else peer
                        if not _is_public_ip(str(peer_host)):
                            raise RuntimeError(
                                "Refusing to fetch private or internal address: "
                                f"{urlsplit(current).hostname}"
                            )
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
