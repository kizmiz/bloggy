from __future__ import annotations

from bloggy.agents.schemas import (
    ArticleDraft,
    FigureRequest,
    KeyClaim,
    RefinementProposal,
    ResearchBrief,
    SeoIssue,
    SeoReview,
    Storyboard,
    StoryboardScene,
    SuggestedFeedback,
)
from bloggy.providers.search.base import SearchResult


class FakeSearch:
    name = "fake"

    def __init__(
        self,
        results: list[SearchResult] | None = None,
        error: Exception | None = None,
    ):
        self.results = (
            results
            if results is not None
            else [
                SearchResult(
                    url="https://example.com/caching",
                    title="Prompt caching",
                    snippet="Caching reduces cost.",
                ),
                SearchResult(
                    url="https://example.com/agents",
                    title="Agent design",
                    snippet="Small agents compose well.",
                ),
            ]
        )
        self.error = error
        self.queries: list[str] = []

    def search(
        self,
        query: str,
        *,
        max_results: int = 8,
        exclude: set[str] | None = None,
    ) -> list[SearchResult]:
        self.queries.append(query)
        if self.error:
            raise self.error
        from bloggy.providers.search.base import url_key

        excluded = {url_key(url) for url in (exclude or set())}
        kept = [result for result in self.results if url_key(result.url) not in excluded]
        return kept[:max_results]


def fake_researcher_factory(captured: dict | None = None):
    def researcher(*, topic, sources, references, profile, config, **kwargs):
        if captured is not None:
            captured.update(
                topic=topic,
                sources=sources,
                references=references,
                profile=profile,
            )
        return (
            ResearchBrief(
                angle="Why caching order is a design decision",
                thesis="Stable prefixes make agents cheaper and more predictable.",
                outline=["The problem", "How caching works", "A practical layout"],
                key_claims=[
                    KeyClaim(
                        claim="Stable prefixes are cacheable.",
                        source_urls=[sources[0].url],
                    )
                ],
                open_questions=["How do providers differ?"],
                uncertainties=["Pricing changes often."],
                suggested_feedback=[
                    SuggestedFeedback(
                        label="Sources are too generic",
                        target="research",
                        rationale="Both sources are overviews.",
                    )
                ],
            ),
            {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150, "cost_usd": 0.002},
        )

    return researcher


FIGURE_MARKDOWN = (
    "\n\n![A stack of prompt blocks with the stable ones glowing](figure:fig-1)\n\n"
    "![Cached versus fresh tokens per turn](figure:fig-2)"
)


def fake_figures() -> list[FigureRequest]:
    """One image-model figure and one Manim figure, as a real draft might ask for."""
    return [
        FigureRequest(
            id="fig-1",
            engine="image",
            alt="A stack of prompt blocks with the stable ones glowing",
            caption="Stable blocks first, volatile last.",
            prompt="A neat stack of translucent blocks, the lower ones glowing, no text.",
        ),
        FigureRequest(
            id="fig-2",
            engine="manim",
            alt="Cached versus fresh tokens per turn",
            caption="Toy numbers.",
            scene=StoryboardScene(
                heading="Cached versus fresh",
                narration="",
                visual="Two bars compare cached and fresh tokens.",
                kind="bars",
                items=["cached", "fresh"],
                values=[900, 100],
                source="toy data — illustrative",
            ),
        ),
    ]


def fake_drafter_factory(captured: dict | None = None, *, figures: bool = False):
    def drafter(*, topic, brief, sources, profile, config, **kwargs):
        if captured is not None:
            captured.update(topic=topic, brief=brief, sources=sources, **kwargs)
        return (
            ArticleDraft(
                title="Cache-safe prompt layouts",
                markdown=(
                    "# Cache-safe prompt layouts\n\n"
                    "Stable prefixes are the whole game. Put tools and system first, then "
                    "history, then per-turn context.\n\n"
                    "## Why order matters\n\n"
                    "A cache matches an exact prefix, so one early volatile token costs you "
                    "the whole prefix."
                    + (FIGURE_MARKDOWN if figures else "")
                ),
                figures=fake_figures() if figures else [],
                summary="A practical layout for cacheable agent prompts.",
                category="Agents",
                tags=["prompt caching", "cost"],
                storyboard=Storyboard(
                    title="Cache-safe prompt layouts",
                    scenes=[
                        StoryboardScene(
                            heading="Why order matters",
                            narration="A cache matches an exact prefix.",
                            visual="Blocks stack; one volatile block turns red.",
                            equations=["cost = cached + fresh"],
                        )
                    ],
                ),
            ),
            {"input_tokens": 500, "output_tokens": 250, "total_tokens": 750, "cost_usd": 0.005},
        )

    return drafter


def fake_seo_factory(issues: list[SeoIssue] | None = None):
    def seo(*, topic, article, brief, sources, profile, config, **kwargs):
        return (
            SeoReview(
                # Like the real specialist: problems worth a redraft send the draft back.
                verdict=(
                    "send_back"
                    if any(issue.severity in ("high", "medium") for issue in issues or [])
                    else "pass"
                ),
                redraft_note="Answer the query in the lede." if issues else "",
                summary="Readable and well structured.",
                score=8,
                issues=issues or [],
                suggested_feedback=[
                    SuggestedFeedback(
                        label="Answer engines need a clearer lede",
                        target="article",
                        rationale="The first paragraph takes a while to answer the query.",
                    )
                ],
            ),
            {"input_tokens": 80, "output_tokens": 40, "total_tokens": 120, "cost_usd": 0.001},
        )

    return seo


def fake_refiner_factory(operations: list | None = None):
    def refiner(*, feedback, fragments, profile, config, **kwargs):
        return (
            RefinementProposal(
                message="Learn from recent decisions",
                operations=operations or [],
            ),
            {"input_tokens": 60, "output_tokens": 30, "total_tokens": 90, "cost_usd": 0.0005},
        )

    return refiner
