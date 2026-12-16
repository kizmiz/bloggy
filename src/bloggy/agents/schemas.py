"""Typed outputs shared by the agents."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class SuggestedFeedback(BaseModel):
    label: str = Field(description="Short button text, e.g. 'Sources are too old'")
    target: str = Field(description='"research", "article", "section" or "source"')
    rationale: str = ""


class KeyClaim(BaseModel):
    claim: str
    source_urls: list[str] = Field(default_factory=list)


class ResearchBrief(BaseModel):
    angle: str = Field(description="The specific angle this article should take")
    thesis: str = Field(description="One-sentence argument the article will defend")
    outline: list[str] = Field(default_factory=list)
    key_claims: list[KeyClaim] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    suggested_feedback: list[SuggestedFeedback] = Field(default_factory=list)
    category: str = Field(
        default="", description="Proposed main category; reuse a known category when it fits"
    )
    tags: list[str] = Field(
        default_factory=list, description="3-6 proposed tags; reuse known tags when they fit"
    )


class StoryboardScene(BaseModel):
    heading: str = Field(description="Section heading this scene illustrates")
    narration: str = Field(description="What the voice-over says")
    visual: str = Field(description="What moves on screen")
    id: str = Field(default="", description="Leave blank; Bloggy assigns a stable id")
    equations: list[str] = Field(default_factory=list)
    duration: float = Field(
        default=0, ge=0, le=180, description="Estimated seconds; 0 lets Bloggy estimate"
    )
    kind: Literal["statement", "equation", "steps", "compare", "bars"] = Field(
        default="statement",
        description=(
            "Scene template: statement (one big idea), equation (LaTeX maths, up to 4 steps), "
            "steps (3-5 short points), compare (two columns), bars (labelled values)."
        ),
    )
    items: list[str] = Field(
        default_factory=list,
        description="Steps, compare-left points, bar labels, or annotations.",
    )
    items_right: list[str] = Field(
        default_factory=list, description="Right-column points for compare scenes."
    )
    values: list[float] = Field(
        default_factory=list, description="Numbers for bars, same order as items."
    )
    left_label: str = Field(default="", description="Left column label for compare scenes.")
    right_label: str = Field(default="", description="Right column label for compare scenes.")
    takeaway: str = Field(
        default="", description="One short sentence shown in the accent colour at the end."
    )
    accent: Literal["cyan", "amber", "green", "red", "white"] = Field(
        default="cyan",
        description=(
            "Colour with meaning: cyan observed/default, amber expected/caveat, "
            "green the answer, red misleading, white neutral."
        ),
    )


class Storyboard(BaseModel):
    scenes: list[StoryboardScene] = Field(default_factory=list)
    title: str = ""


class ArticleDraft(BaseModel):
    title: str = Field(description="Article title, specific and plain")
    markdown: str = Field(description="Full article in Markdown, with a short lede and sections")
    storyboard: Storyboard = Field(default_factory=Storyboard)
    summary: str = Field(default="", description="Two-sentence summary of the article")
    category: str = Field(default="", description="One main category")
    tags: list[str] = Field(default_factory=list, description="3-6 topic tags")


class SeoIssue(BaseModel):
    issue: str
    suggestion: str
    section: str = ""
    severity: str = Field(default="medium", description="low, medium or high")


class SeoReview(BaseModel):
    summary: str = ""
    score: int = Field(default=5, ge=1, le=10)
    issues: list[SeoIssue] = Field(default_factory=list)
    suggested_feedback: list[SuggestedFeedback] = Field(default_factory=list)


class FragmentOperation(BaseModel):
    op: str = Field(description="add, revise or retire")
    fragment_id: int | None = None
    scope_type: str = Field(default="global", description="global, category or tag")
    scope_value: str = ""
    agent_role: str = Field(default="drafter", description="researcher, drafter or seo")
    text: str = ""
    rationale: str = ""


class RefinementProposal(BaseModel):
    message: str = Field(description="One-line commit message")
    operations: list[FragmentOperation] = Field(default_factory=list)


class NarrationScript(BaseModel):
    script: str = Field(description="Spoken-word narration script, plain text, no markdown")


class EditProposalItem(BaseModel):
    headline: str = Field(description="Short name for the edit")
    rationale: str = Field(description="Why this edit should help")
    evidence: str = Field(description="Metric or observation that supports it")
    proposed_markdown: str = Field(description="Full revised article in Markdown")


class EditProposalBatch(BaseModel):
    summary: str = Field(default="", description="One-paragraph performance read")
    proposals: list[EditProposalItem] = Field(default_factory=list)
