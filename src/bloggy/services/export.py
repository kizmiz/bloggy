"""Article document helpers: block markers, storyboard fence and frontmatter export."""

from __future__ import annotations

import json
import re
from typing import Any

STORYBOARD_FENCE = "bloggy-storyboard"

_BLOCK_MARKER = re.compile(r"<!--\s*/?bloggy:block(?:=[a-f0-9]+)?\s*-->\s*")
_STORYBOARD_FENCE = re.compile(
    r"\n*```" + STORYBOARD_FENCE + r"\s*\n.*?\n```\s*", re.DOTALL
)


MAX_FILE_STEM = 60
_TRAILING_WORDS = frozenset(
    "a an and as at by for from in into of on or the to vs with".split()
)


def file_stem(title: str | None, run_id: int) -> str:
    """A readable file name stem from the article title, e.g. "decision-trees-by-hand".

    Falls back to "bloggy-run-<id>" when the title has nothing usable in it.
    """
    import unicodedata

    plain = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", plain.lower())
    stem = ""
    for word in words:
        candidate = f"{stem}-{word}" if stem else word
        if len(candidate) > MAX_FILE_STEM:
            break
        stem = candidate
    if not stem and words:
        stem = words[0][:MAX_FILE_STEM]
    # A title cut short should not end on a joining word ("...-worked-by-hand-and").
    parts = stem.split("-")
    while len(parts) > 1 and parts[-1] in _TRAILING_WORDS:
        parts.pop()
    stem = "-".join(parts)
    return stem or f"bloggy-run-{run_id}"


def strip_block_markers(markdown: str) -> str:
    """Remove section markers used for block-level feedback."""
    return _BLOCK_MARKER.sub("", markdown).strip() + "\n"


def strip_storyboard_fence(markdown: str) -> str:
    """Remove the fenced storyboard block from display Markdown."""
    return _STORYBOARD_FENCE.sub("\n", markdown)


def storyboard_fence(storyboard: dict[str, Any] | None) -> str:
    """Render the storyboard as a fenced block; empty when there are no scenes."""
    if not storyboard or not storyboard.get("scenes"):
        return ""
    body = json.dumps(storyboard, indent=2, ensure_ascii=False)
    return f"```{STORYBOARD_FENCE}\n{body}\n```"


def embed_storyboard(markdown: str, storyboard: dict[str, Any] | None) -> str:
    """Return Markdown with exactly one storyboard fence at the end."""
    base = strip_storyboard_fence(markdown).rstrip()
    fence = storyboard_fence(storyboard)
    if not fence:
        return base + "\n"
    return f"{base}\n\n{fence}\n"


_CODE_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
# Closed <script> blocks only, and never one opened inside inline code: an article may
# legitimately mention `<script>` in prose, and an unclosed tag must not eat the article.
_SCRIPT_BLOCK = re.compile(r"(?<!`)<script\b[^>]*>.*?</script\s*>", re.DOTALL | re.IGNORECASE)
_JSON_LD_BLOCK = re.compile(
    r"(?<!`)<script\b[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script\s*>",
    re.DOTALL | re.IGNORECASE,
)


def _prose_segments(markdown: str) -> list[tuple[bool, str]]:
    """Split Markdown into (is_code_fence, text) runs so code samples are left alone."""
    segments: list[tuple[bool, str]] = []
    buffer: list[str] = []
    fence: str | None = None
    for line in (markdown or "").splitlines(keepends=True):
        match = _CODE_FENCE.match(line)
        if fence is None:
            if match:
                if buffer:
                    segments.append((False, "".join(buffer)))
                buffer = [line]
                fence = match.group(1)
            else:
                buffer.append(line)
            continue
        buffer.append(line)
        closes = (
            match is not None
            and match.group(1)[0] == fence[0]
            and len(match.group(1)) >= len(fence)
            and line.strip() == match.group(1)
        )
        if closes:
            segments.append((True, "".join(buffer)))
            buffer = []
            fence = None
    if buffer:
        segments.append((fence is not None, "".join(buffer)))
    return segments


def strip_script_blocks(markdown: str) -> str:
    """Remove raw <script> blocks, such as model-written JSON-LD, outside code samples.

    Markdown renderers and WordPress print such a block as visible text, so it must never
    reach readers, the narrator or a published post.
    """
    if "<script" not in (markdown or "").lower():
        return markdown or ""
    parts = [
        text if is_code else _SCRIPT_BLOCK.sub("", text)
        for is_code, text in _prose_segments(markdown)
    ]
    return re.sub(r"\n{3,}", "\n\n", "".join(parts))


def extract_structured_data(markdown: str) -> list[Any]:
    """Parse the JSON-LD blocks embedded in an article (invalid JSON is skipped)."""
    found: list[Any] = []
    if "<script" not in (markdown or "").lower():
        return found
    for is_code, text in _prose_segments(markdown):
        if is_code:
            continue
        for match in _JSON_LD_BLOCK.finditer(text):
            try:
                found.append(json.loads(match.group(1).strip()))
            except ValueError:
                continue
    return found


def display_markdown(markdown: str) -> str:
    """Markdown ready for readers: markers, storyboard fence and script blocks removed."""
    return strip_block_markers(strip_script_blocks(strip_storyboard_fence(markdown)))


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def render_frontmatter(article: dict[str, Any]) -> str:
    """Build a YAML frontmatter block from article fields."""
    reviews = (article.get("seo_review") or {}).get("reviews") or []
    score = next(
        (review.get("score") for review in reversed(reviews) if review.get("score") is not None),
        None,
    )
    lines = ["---", f"title: {_yaml_scalar(article.get('title', ''))}"]
    if article.get("summary"):
        lines.append(f"summary: {_yaml_scalar(article['summary'])}")
    lines.append(f"category: {_yaml_scalar(article.get('category') or '')}")
    tags = article.get("tags") or []
    lines.append(
        "tags: [" + ", ".join(_yaml_scalar(tag) for tag in tags) + "]"
    )
    if score is not None:
        lines.append(f"seo_score: {_yaml_scalar(score)}")
    lines.append("---")
    return "\n".join(lines)


def markdown_to_html(markdown: str) -> str:
    """Convert article Markdown to clean HTML for WordPress publishing."""
    from markdown_it import MarkdownIt

    renderer = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
    return renderer.render(markdown)


def render_article_document(article: dict[str, Any]) -> str:
    """Full export: YAML frontmatter plus Markdown with markers stripped."""
    body = display_markdown(article.get("markdown") or "")
    storyboard = article.get("storyboard") or {}
    fence = storyboard_fence(storyboard)
    if fence:
        body = f"{body.rstrip()}\n\n{fence}\n"
    return f"{render_frontmatter(article)}\n\n{body}"


FIGURE_REF = re.compile(r"!\[([^\]]*)\]\(figure:([A-Za-z0-9_-]+)\)")

FIGURE_MEDIA_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}


def figure_keys_in(markdown: str) -> list[str]:
    """Figure keys referenced in the markdown, in order of appearance."""
    seen: list[str] = []
    for match in FIGURE_REF.finditer(markdown or ""):
        if match.group(2) not in seen:
            seen.append(match.group(2))
    return seen


def resolve_figure_refs(markdown: str, urls: dict[str, str]) -> str:
    """Point figure refs at real image URLs; drop the ones with no image yet.

    Publishing and exports must never ship a ``figure:`` link a reader cannot open.
    """

    def _swap(match: re.Match[str]) -> str:
        url = urls.get(match.group(2))
        if not url:
            return ""
        return f"![{match.group(1)}]({url})"

    resolved = FIGURE_REF.sub(_swap, markdown or "")
    # A figure that sat on its own line leaves an empty paragraph behind; tidy it.
    return re.sub(r"\n{3,}", "\n\n", resolved)
