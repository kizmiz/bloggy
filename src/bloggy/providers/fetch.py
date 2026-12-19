"""Fetch readable text from a web page, without a browser."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpcore
import httpx

USER_AGENT = "Bloggy/0.1 (+local research tool)"


_NEVER_TEXT = frozenset({"script", "style", "noscript", "svg", "template"})
# Page furniture: menus, headers, footers and sidebars are not evidence about the topic.
_CHROME_TAGS = frozenset(
    {"head", "nav", "header", "footer", "aside", "form", "button", "select", "iframe", "dialog"}
)
_CHROME_ROLES = frozenset(
    {"navigation", "banner", "contentinfo", "complementary", "search", "menu", "menubar"}
)
_CHROME_NAME_HINTS = ("sidebar", "navbar", "breadcrumb")
_PRIMARY_TAGS = frozenset({"main", "article"})
_PRIMARY_IDS = frozenset({"content", "main-content", "bodycontent"})
_PRIMARY_CLASSES = frozenset({"entry-content", "post-content", "article-body", "markdown-body"})
_BLOCK_TAGS = frozenset(
    {
        "p", "br", "div", "section", "article", "main", "li", "tr", "pre", "blockquote",
        "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd",
    }
)  # fmt: skip
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
# A main-content region is trusted only when it holds a real passage, and the chrome-free
# text only when something is left: otherwise fall back so a page is never lost.
_MIN_PRIMARY_CHARS = 400
_MIN_CONTENT_CHARS = 200


class _TextExtractor(HTMLParser):
    """Collect page text three ways and keep the most specific one that has substance.

    `primary` is the main-content region (<main>, <article>, role="main"); `content` is the
    page without navigation, headers, footers and sidebars; `everything` is all visible
    text. Unclosed tags in sloppy HTML can swallow a region, hence the fallbacks.
    """

    def __init__(self) -> None:
        super().__init__()
        self.everything: list[str] = []
        self.content: list[str] = []
        self.primary: list[str] = []
        self._never = 0
        self._chrome: tuple[str, int] | None = None
        self._primary: tuple[str, int] | None = None

    @staticmethod
    def _is_chrome(tag: str, attrs: dict[str, str]) -> bool:
        if tag in ("html", "body"):
            # Themes put layout classes such as "has-sidebar" on the page itself.
            return False
        if tag in _CHROME_TAGS or attrs.get("role", "").lower() in _CHROME_ROLES:
            return True
        names = f"{attrs.get('id', '')} {attrs.get('class', '')}".lower()
        return any(hint in names for hint in _CHROME_NAME_HINTS)

    @staticmethod
    def _is_primary(tag: str, attrs: dict[str, str]) -> bool:
        if tag in _PRIMARY_TAGS or attrs.get("role", "").lower() == "main":
            return True
        if attrs.get("id", "").lower() in _PRIMARY_IDS:
            return True
        return bool(_PRIMARY_CLASSES & set(attrs.get("class", "").lower().split()))

    def handle_starttag(self, tag: str, attrs) -> None:  # type: ignore[no-untyped-def]
        if tag in _NEVER_TEXT:
            self._never += 1
            return
        if tag in _VOID_TAGS:
            if tag == "br":
                self._mark_break()
            return
        attributes = {name: (value or "") for name, value in attrs}
        if self._chrome is not None:
            if tag == self._chrome[0]:
                self._chrome = (tag, self._chrome[1] + 1)
        elif self._is_chrome(tag, attributes):
            self._chrome = (tag, 1)
        if self._primary is not None:
            if tag == self._primary[0]:
                self._primary = (tag, self._primary[1] + 1)
        elif self._is_primary(tag, attributes):
            self._primary = (tag, 1)
        if tag in _BLOCK_TAGS:
            self._mark_break()

    def handle_endtag(self, tag: str) -> None:
        if tag in _NEVER_TEXT:
            if self._never:
                self._never -= 1
            return
        if self._chrome is not None and tag == self._chrome[0]:
            depth = self._chrome[1] - 1
            self._chrome = (tag, depth) if depth else None
        if self._primary is not None and tag == self._primary[0]:
            depth = self._primary[1] - 1
            self._primary = (tag, depth) if depth else None

    def _mark_break(self) -> None:
        self._emit("\n")

    def _emit(self, data: str) -> None:
        self.everything.append(data)
        if self._chrome is None:
            self.content.append(data)
            if self._primary is not None:
                self.primary.append(data)

    def handle_data(self, data: str) -> None:
        if not self._never:
            self._emit(data)

    @staticmethod
    def _clean(parts: list[str]) -> str:
        raw = "".join(parts).replace("\u00b6", "")  # heading permalink marks in docs
        raw = re.sub(r"[ \t\r\f\v]+", " ", raw)
        raw = re.sub(r"\n\s*\n+", "\n\n", raw)
        return raw.strip()

    def text(self) -> str:
        primary = self._clean(self.primary)
        if len(primary) >= _MIN_PRIMARY_CHARS:
            return primary
        content = self._clean(self.content)
        if len(content) >= _MIN_CONTENT_CHARS:
            return content
        return self._clean(self.everything)


def _is_public_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return False
    return bool(ip.is_global)


class _GuardedBackend(httpcore.SyncBackend):
    """Check the connected peer address before any HTTP request bytes are written."""

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.NetworkStream:
        stream = super().connect_tcp(
            host,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )
        try:
            peer = stream.get_extra_info("server_addr")
            peer_host = peer[0] if isinstance(peer, (tuple, list)) else peer
            if not _is_public_ip(str(peer_host)):
                raise RuntimeError(
                    f"Refusing to fetch private or internal address: {host}"
                )
        except BaseException:
            stream.close()
            raise
        return stream


def _guarded_transport() -> httpx.HTTPTransport:
    transport = httpx.HTTPTransport(trust_env=False)
    transport._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(),
        network_backend=_GuardedBackend(),
        http1=True,
        http2=False,
    )
    return transport


@contextmanager
def _guarded_stream(
    url: str, *, headers: dict[str, str], timeout: float
) -> Iterator[httpx.Response]:
    transport = _guarded_transport()
    with httpx.Client(
        transport=transport, trust_env=False, follow_redirects=False
    ) as client:
        with client.stream("GET", url, headers=headers, timeout=timeout) as response:
            yield response


def _resolve_public(host: str, port: int, remaining: float, url: str) -> None:
    if remaining <= 0:
        raise RuntimeError(f"Could not fetch {url}: deadline exceeded")
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    try:
        infos = future.result(timeout=remaining)
    except FutureTimeout as exc:
        raise RuntimeError(f"Could not fetch {url}: DNS lookup timed out") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not fetch {url}: {exc}") from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    for info in infos:
        if not _is_public_ip(str(info[4][0])):
            raise RuntimeError(
                f"Refusing to fetch private or internal address: {host}"
            )


def _check_public_url(url: str, deadline: float | None = None) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RuntimeError(f"Refusing to fetch {url}: only http(s) URLs are allowed")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise RuntimeError(f"Refusing to fetch {url}: invalid port") from exc
    remaining = (deadline - time.monotonic()) if deadline is not None else 30.0
    _resolve_public(parts.hostname, port, remaining, url)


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
        _check_public_url(current, deadline)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Could not fetch {url}: deadline exceeded")
        try:
            with _guarded_stream(
                current, headers={"User-Agent": USER_AGENT}, timeout=remaining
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
